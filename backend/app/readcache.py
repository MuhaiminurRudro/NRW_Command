"""Response cache for the hot read endpoints (queue, DMA detail), invalidated by any database write.

The operator screens poll these endpoints every few seconds, but the data behind them only changes when something
is written (ingest, recompute, case transition, reset, clock or fault change). Recomputing every response turned
out to be the bottleneck under load (Phase 8): request threads fetch rows while holding Python's GIL, and with
many threads the per-row GIL hand-offs queue behind each other, so latency grew to seconds.

Invalidation is wired into the engine, not into each write path, so a new writer cannot forget it:
  * `after_cursor_execute` marks a connection that ran INSERT / UPDATE / DELETE / REPLACE;
  * when that connection's transaction commits, the hook first writes a fresh random **data token** into
    `app_state` inside the same transaction, and bumps this process's generation (a rollback just clears the mark).
Every process that writes through `app.db.init_engine` has these hooks, including the CLI
(`docker compose exec api python -m app.cli scenario b`), whose writes this process's own hooks never see.
So every request reads the token (one indexed row from a real table, which also keeps a broken database visible,
see `get_or_build`), and a cached body is served only while both the token and the generation match what it was
built under. Writes made outside the app (for example by hand with the sqlite3 shell) are not detected.

A write that commits while a body is being built makes that body stale at once, never wrong for long.
One build lock per endpoint means only one thread rebuilds after a change; the others wait, then get the cached
bytes. Requests that raise (for example a 404 for an unknown DMA) are never cached.
"""
from __future__ import annotations

import sqlite3
import threading
from typing import Callable

from sqlalchemy import event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.obs.metrics import READ_CACHE

TOKEN_KEY = "data_token"
_WRITE_PREFIXES = ("insert", "update", "delete", "replace")
_NEW_TOKEN_SQL = (
    "INSERT INTO app_state (key, value) VALUES (?, lower(hex(randomblob(8)))) "
    "ON CONFLICT(key) DO UPDATE SET value = excluded.value"
)
_gen = 0
_gen_lock = threading.Lock()
_cache: dict[str, tuple[int, str | None, bytes]] = {}
_build_locks: dict[str, threading.Lock] = {}  # one per endpoint (bounded), not per key
_build_locks_lock = threading.Lock()


def generation() -> int:
    return _gen


def bump() -> None:
    global _gen
    with _gen_lock:
        _gen += 1


def clear() -> None:
    bump()
    _cache.clear()


def install(engine: Engine) -> None:
    """Hook a (new) engine; a new engine also means new data, so start from a fresh generation."""
    clear()

    @event.listens_for(engine, "after_cursor_execute")
    def _mark_write(conn, _cursor, statement, _params, _context, _executemany):  # noqa: ANN001
        if statement.lstrip()[:7].lower().startswith(_WRITE_PREFIXES):
            conn.info["nrw_wrote"] = True

    @event.listens_for(engine, "commit")
    def _bump_on_commit(conn):  # noqa: ANN001
        # Runs just before the DBAPI commit, so the new token is committed together with the write.
        if conn.info.pop("nrw_wrote", False):
            try:
                cur = conn.connection.cursor()  # raw DBAPI cursor: not seen by the hooks above
                cur.execute(_NEW_TOKEN_SQL, (TOKEN_KEY,))
                cur.close()
            except sqlite3.OperationalError:
                pass  # app_state not created yet (first start); the generation bump below still covers this process
            bump()

    @event.listens_for(engine, "rollback")
    def _forget_on_rollback(conn):  # noqa: ANN001
        conn.info.pop("nrw_wrote", None)


def _lock_for(endpoint: str) -> threading.Lock:
    with _build_locks_lock:
        lock = _build_locks.get(endpoint)
        if lock is None:
            lock = _build_locks[endpoint] = threading.Lock()
        return lock


def get_or_build(key: str, build: Callable[[], bytes], endpoint: str, session: Session) -> bytes:
    """Cached JSON bytes for `key` if still current, else build them once (other threads wait and reuse).

    Every call first reads the data token from a real table. That catches writes by other processes, and it means
    a broken database still fails the request, so the DB guard switches to read-only mode (plan 7.6) instead of the
    cache hiding the failure. `SELECT 1` would not do: SQLite answers it without touching the file.
    """
    token = session.execute(text("SELECT value FROM app_state WHERE key = :k"), {"k": TOKEN_KEY}).scalar()
    hit = _cache.get(key)
    if hit is not None and hit[0] == _gen and hit[1] == token:
        READ_CACHE.labels(endpoint, "hit").inc()
        return hit[2]
    with _lock_for(endpoint):
        hit = _cache.get(key)
        if hit is not None and hit[0] == _gen and hit[1] == token:
            READ_CACHE.labels(endpoint, "hit").inc()
            return hit[2]
        gen = _gen  # read before building: a write during the build leaves this entry already stale
        body = build()
        _cache[key] = (gen, token, body)
        READ_CACHE.labels(endpoint, "miss").inc()
        return body
