"""Liveness, readiness and Prometheus metrics."""
from __future__ import annotations

from fastapi import APIRouter, Response
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from app import db
from app.config import get_settings
from app.obs.metrics import REGISTRY, SNAPSHOT_AGE
from app.snapshots import latest_snapshot_info
from app.versions import APP_VERSION, POLICY_VERSION

router = APIRouter(tags=["health"])


@router.get("/healthz")
def healthz() -> dict:
    """Liveness: the process is up and serving."""
    return {"status": "ok", "version": APP_VERSION}


@router.get("/readyz")
def readyz() -> JSONResponse:
    """Readiness: database reachable and Data_Pack mounted."""
    settings = get_settings()
    db_ok = db.ping()
    schemas_dir = settings.data_dir / "schemas"
    data_ok = schemas_dir.is_dir() and any(schemas_dir.glob("*.schema.json"))
    snapshot = latest_snapshot_info() if db_ok else None
    ready = db_ok and data_ok
    body = {
        "status": "ready" if ready else "not_ready",
        "checks": {"database": "ok" if db_ok else "fail", "data_pack": "ok" if data_ok else "missing"},
        "snapshot": snapshot,
        "policy_version": POLICY_VERSION,
    }
    return JSONResponse(body, status_code=200 if ready else 503)


@router.get("/metrics")
def metrics() -> Response:
    info = latest_snapshot_info()
    if info and info.get("age_seconds") is not None:
        SNAPSHOT_AGE.set(info["age_seconds"])
    return Response(generate_latest(REGISTRY), media_type=CONTENT_TYPE_LATEST)
