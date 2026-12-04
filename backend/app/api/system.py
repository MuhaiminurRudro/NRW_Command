"""System status for the UI system bar."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app import dbguard, resilience
from app.clock import get_as_of
from app.config import get_settings
from app.db import get_session
from app.faults import describe as describe_faults
from app.ingest.scenarios import applied_scenarios
from app.snapshots import latest_snapshot, latest_snapshot_info
from app.state import GLOBAL_INGEST_STATUS, get_value
from app.timeutil import dhaka_str, iso_z
from app.versions import APP_VERSION, POLICY_VERSION

router = APIRouter(prefix="/api/system", tags=["system"])

ROLES = ("temporal", "hydraulic", "reports", "impact")


@router.get("/status")
def system_status(session: Session = Depends(get_session)) -> dict:
    settings = get_settings()
    as_of = get_as_of(session)
    snap = latest_snapshot(session)
    faults = describe_faults(session)
    if snap is not None:
        roles = snap.payload.get("role_status", {}) if isinstance(snap.payload, dict) else {}
        ranker = snap.ranker
    else:
        roles, ranker = {}, "none"
    return {
        "as_of": iso_z(as_of),
        "as_of_dhaka": dhaka_str(as_of),
        "global_ingest_status": get_value(session, GLOBAL_INGEST_STATUS, "unknown"),
        "roles": {role: roles.get(role, "not_loaded") for role in ROLES},
        "ranker": ranker,
        "policy_version": POLICY_VERSION,
        "app_version": APP_VERSION,
        "faults": faults["active"],
        "faults_detail": faults,
        "admin_protected": settings.admin_enabled,
        "scenarios_applied": applied_scenarios(session),
        "snapshot": latest_snapshot_info(),
        "breakers": resilience.describe_all(),
        "db": dbguard.describe(),
    }
