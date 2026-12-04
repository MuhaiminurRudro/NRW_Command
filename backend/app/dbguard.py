"""Database fault and read-only mode (plan 7.6, stretch; §6.5 "Database or cache issue").

When the database fails (a real sqlite OperationalError, or the injected "db" fault), the API:
  * serves GET requests from a cache of the last good responses, marked `read_only: {cached_at, reason}`;
  * if a GET was never cached, serves /api/queue from the last snapshot kept in memory and in a JSON file
    next to the database (so it survives an API restart), and /api/system/status from that snapshot too;
  * refuses every change (POST) with 503 `{"code": "read_only"}`, so no case action can be half-written;
  * retries the database with backoff through a circuit breaker (1 s, doubling, capped at 30 s).

The injected fault lives in memory only: a switch stored in the database could not be read while it is down.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError

from app.obs.logging import get_logger
from app.obs.metrics import CACHE_SERVED, DB_READ_ONLY
from app.obs.routes import route_template
from app.resilience import CircuitBreaker
from app.timeutil import dhaka_str, iso_z

log = get_logger("dbguard")

BREAKER = CircuitBreaker("db", threshold=1, cooldown_s=1.0, max_cooldown_s=30.0)
_BYPASS = {"/api/admin/db-fault"}
_NO_CACHE_PREFIXES = ("/api/audit/export",)  # downloads are never served stale
_MAX_ENTRIES = 300
READ_ONLY_MESSAGE = ("Database unavailable: the platform is read-only. Cached data is shown where available; "
                     "changes (case actions, uploads, replays) are disabled until it recovers.")

_lock = threading.Lock()
_cache: "OrderedDict[str, tuple[bytes, str]]" = OrderedDict()  # key -> (json body, stored_at ISO UTC)
_injected = False
_snapshot_file: Path | None = None
_last_snapshot: dict | None = None  # {"queue": QueueResponse dict, "status": partial status, "stored_at": iso}


# --------------------------------------------------------------------------- fault switch


def install(engine: Engine, snapshot_file: Path) -> None:
    """Hook the engine so the injected fault fails every statement like a broken database file would."""
    global _snapshot_file, _last_snapshot, _injected
    _snapshot_file = snapshot_file
    # Start clean for this process (and for each test app): no stale cache, no fault, breaker closed.
    with _lock:
        _cache.clear()
    _last_snapshot = None
    _injected = False
    BREAKER.reset()
    DB_READ_ONLY.set(0)

    @event.listens_for(engine, "before_cursor_execute")
    def _fail_when_injected(*_args, **_kwargs):  # noqa: ANN002, ANN003
        if _injected:
            raise sqlite3.OperationalError(_INJECTED_ERROR)

    if snapshot_file.exists():
        try:
            _last_snapshot = json.loads(snapshot_file.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            log.warning("snapshot_file_unreadable", error=repr(exc))


_INJECTED_ERROR = "database unavailable (fault injected)"


def set_injected(enabled: bool) -> None:
    global _injected
    was = _injected
    _injected = enabled
    BREAKER.reset()
    log.warning("db_fault", injected=enabled)
    if not enabled:
        DB_READ_ONLY.set(0)
        if was:  # switching the fault off is the recovery; the guard may never see an open breaker to close
            log.info("db_recovered", reason="fault switched off")


def injected() -> bool:
    return _injected


def describe() -> dict:
    state = "read_only" if BREAKER.state != "closed" or _injected else "ok"
    return {"state": state, "injected": _injected, "breaker": BREAKER.describe(),
            "cached_responses": len(_cache), "snapshot_cached_at": (_last_snapshot or {}).get("stored_at")}


def clear_cache() -> None:
    global _last_snapshot
    with _lock:
        _cache.clear()
    _last_snapshot = None


# --------------------------------------------------------------------------- last snapshot (memory + file)


def remember_snapshot(queue: dict, status: dict) -> None:
    """Called after every successful fusion run with the queue response and the status fields it implies."""
    global _last_snapshot
    _last_snapshot = {"queue": queue, "status": status, "stored_at": _now()}
    if _snapshot_file is not None:
        try:
            tmp = _snapshot_file.with_suffix(".tmp")
            tmp.write_text(json.dumps(_last_snapshot, ensure_ascii=False), encoding="utf-8")
            tmp.replace(_snapshot_file)
        except OSError as exc:
            log.warning("snapshot_file_write_failed", error=repr(exc))


# --------------------------------------------------------------------------- middleware


def _now() -> str:
    return iso_z(datetime.now(timezone.utc))


def _key(request: Request) -> str:
    q = request.url.query
    role = request.headers.get("x-actor-role", "") if request.url.path.startswith("/api/cases/") else ""
    return f"{request.url.path}?{q}|{role}"


def _store(key: str, body: bytes) -> None:
    with _lock:
        _cache[key] = (body, _now())
        _cache.move_to_end(key)
        while len(_cache) > _MAX_ENTRIES:
            _cache.popitem(last=False)


def _fallback_body(request: Request) -> tuple[object, str] | None:
    """(body, cached_at) for a GET while the database is down, or None if nothing can be served."""
    with _lock:
        hit = _cache.get(_key(request))
    if hit is not None:
        return json.loads(hit[0]), hit[1]
    snap = _last_snapshot
    if snap is None:
        return None
    if request.url.path == "/api/queue":
        return dict(snap["queue"]), snap["stored_at"]
    if request.url.path == "/api/system/status":
        return dict(snap["status"]), snap["stored_at"]
    return None


def _read_only_response(request: Request, reason: str) -> Response:
    DB_READ_ONLY.set(1)
    if request.method == "GET":
        found = _fallback_body(request)
        if found is not None:
            body, cached_at = found
            if isinstance(body, dict):
                body["read_only"] = {"cached_at": cached_at, "cached_at_dhaka": dhaka_str(_parse(cached_at)),
                                     "reason": reason, "retry_in_s": BREAKER.retry_in_s()}
                if "allowed_actions" in body:
                    body["allowed_actions"] = []
            CACHE_SERVED.labels(route_template(request)).inc()
            return JSONResponse(body, headers={"X-NRW-Read-Only": cached_at})
    return JSONResponse({"detail": {"code": "read_only", "message": READ_ONLY_MESSAGE, "reason": reason}},
                        status_code=503, headers={"Retry-After": str(int(BREAKER.retry_in_s() or 1))})


def _parse(iso: str) -> datetime:
    return datetime.fromisoformat(iso.replace("Z", "+00:00"))


async def guard(request: Request, call_next) -> Response:  # noqa: ANN001
    path = request.url.path
    if not path.startswith("/api/") or path in _BYPASS:
        return await call_next(request)
    if not BREAKER.allow():  # still inside the backoff window: do not touch the database
        return _read_only_response(request, "database unavailable; retrying with backoff")
    try:
        response = await call_next(request)
    except (OperationalError, sqlite3.OperationalError) as exc:  # SQLAlchemy-wrapped, or raw from an event hook
        error = str(getattr(exc, "orig", None) or exc)
        if error == _INJECTED_ERROR and not _injected:
            # Started before the fault was switched off: stale, so do not reopen the breaker for it.
            return _read_only_response(request, "database unavailable")
        BREAKER.failure(error)
        log.error("db_unavailable", path=path, error=error, retry_in_s=BREAKER.retry_in_s())
        return _read_only_response(request, "database unavailable")
    if response.status_code < 500:
        if BREAKER.state != "closed":
            log.info("db_recovered", path=path)
        BREAKER.success()
        DB_READ_ONLY.set(0)
    cacheable = request.method == "GET" and response.status_code == 200 and not path.startswith(_NO_CACHE_PREFIXES) \
        and response.headers.get("content-type", "").startswith("application/json")
    if not cacheable:
        return response
    body = b"".join([chunk async for chunk in response.body_iterator])
    _store(_key(request), body)
    headers = {k: v for k, v in response.headers.items() if k.lower() != "content-length"}
    return Response(content=body, status_code=response.status_code, headers=headers, media_type=response.media_type)
