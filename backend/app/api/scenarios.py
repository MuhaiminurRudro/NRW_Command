"""Scenario replay and admin controls (plan Step 2.5)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import require_admin
from app.clock import get_as_of, set_as_of
from app.config import get_settings
from app import citizen, dbguard, faults, resilience
from app.db import get_session
from app.ingest.scenarios import SCENARIOS, applied_scenarios, replay
from app.fusion.recompute import cancel_breaker_trial, trigger_recompute
from app.ingest.seed import reset_and_seed
from app.timeutil import iso_z, parse_utc

router = APIRouter(tags=["scenarios"])


@router.get("/api/scenarios")
def list_scenarios(session: Session = Depends(get_session)) -> list[dict]:
    applied = set(applied_scenarios(session))
    return [{"id": s.id, "title": s.title, "expected": s.expected, "clock": s.clock,
             "files": [f for _, f in s.files], "applied": s.id in applied} for s in SCENARIOS.values()]


@router.post("/api/scenarios/{scenario_id}/replay")
def replay_scenario(scenario_id: str, session: Session = Depends(get_session)) -> dict:
    if scenario_id.lower() not in SCENARIOS:
        raise HTTPException(404, f"unknown scenario '{scenario_id}'; choose from {sorted(SCENARIOS)}")
    result = replay(session, scenario_id, get_settings().data_dir)
    result["recompute"] = trigger_recompute(f"scenario:{scenario_id.lower()}")
    return result


@router.post("/api/admin/reset", dependencies=[Depends(require_admin)])
def reset() -> dict:
    seed = reset_and_seed(get_settings().data_dir)
    cancel_breaker_trial()
    resilience.reset_all()  # a reset returns to a healthy baseline: no breaker carries over
    dbguard.clear_cache()
    citizen.LIMITER.clear()  # a fresh demo starts with no device over its report limit
    return {"reset": True, "seed": seed, "recompute": trigger_recompute("reset")}


class DbFaultBody(BaseModel):
    enabled: bool


@router.get("/api/admin/db-fault")
def get_db_fault() -> dict:
    return dbguard.describe()


@router.post("/api/admin/db-fault", dependencies=[Depends(require_admin)])
def set_db_fault(body: DbFaultBody) -> dict:
    """Plan 7.6: make every database statement fail (in memory only; no database access here)."""
    dbguard.set_injected(body.enabled)
    return dbguard.describe()


class FaultsBody(BaseModel):
    faults: list[str]


@router.get("/api/admin/faults")
def get_faults(session: Session = Depends(get_session)) -> dict:
    return faults.describe(session)


@router.post("/api/admin/faults", dependencies=[Depends(require_admin)])
def set_faults(body: FaultsBody, session: Session = Depends(get_session)) -> dict:
    """Replace the runtime fault set (plan 7.1); the queue is recomputed at once so the UI shows the gap."""
    try:
        faults.set_runtime_faults(session, {f.strip().lower() for f in body.faults if f.strip()})
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {**faults.describe(session), "recompute": trigger_recompute("faults")}


class ClockBody(BaseModel):
    as_of: str
    allow_backward: bool = False


@router.post("/api/admin/clock", dependencies=[Depends(require_admin)])
def set_clock(body: ClockBody, session: Session = Depends(get_session)) -> dict:
    try:
        target = parse_utc(body.as_of)
    except ValueError as exc:
        raise HTTPException(422, f"invalid as_of: {exc}") from exc
    before = get_as_of(session)
    after = set_as_of(session, target, allow_backward=body.allow_backward)
    result = {"before": iso_z(before), "after": iso_z(after), "moved": after != before}
    if result["moved"]:
        result["recompute"] = trigger_recompute("clock")
    return result
