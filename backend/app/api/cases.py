"""Case workflow API (plan steps 5.3, 5.5, 5.6).

The actor comes from the `X-Actor` and `X-Actor-Role` headers set by the UI's role switcher. This is a
documented demo simplification with no real authentication; the role checks themselves are enforced.
"""
from __future__ import annotations

import json
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cases import service
from app.cases import state_machine as sm
from app.clock import get_as_of
from app.contracts import NextAction
from app.db import get_session
from app.fusion.recompute import trigger_recompute
from app.models import Case
from app.timeutil import iso_z

router = APIRouter(prefix="/api", tags=["cases"])


class Actor(BaseModel):
    name: str
    role: str


def actor(x_actor: str | None = Header(default=None), x_actor_role: str | None = Header(default=None)) -> Actor:
    name = (x_actor or "").strip()
    if not name or not x_actor_role:
        raise HTTPException(400, "X-Actor and X-Actor-Role headers are required (set by the UI role switcher)")
    if x_actor_role not in sm.HUMAN_ROLES or len(name) > 64:
        raise HTTPException(403, f"X-Actor-Role must be one of {list(sm.HUMAN_ROLES)}")
    return Actor(name=name, role=x_actor_role)


class TransitionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["assign", "acknowledge", "start", "resolve", "close", "false_positive", "escalate"]
    note: str | None = Field(default=None, max_length=1000)
    assignee: str | None = Field(default=None, max_length=16)
    next_step: NextAction | None = None
    override_reason: str | None = Field(default=None, max_length=500)
    resolution_code: str | None = Field(default=None, max_length=48)
    reason_code: str | None = Field(default=None, max_length=32)


class OpenIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dma_id: str = Field(pattern=r"^DMA-[A-Z]{3}-[0-9]{3}$")
    note: str | None = Field(default=None, max_length=1000)


def _refused(err: sm.TransitionError) -> HTTPException:
    return HTTPException(err.status, {"code": err.code, "message": err.message})


@router.get("/cases")
def list_cases(status: str | None = None, dma_id: str | None = None, session: Session = Depends(get_session)) -> dict:
    q = select(Case).order_by(Case.opened_at.desc(), Case.case_id.desc())
    if status:
        q = q.where(Case.status == status)
    if dma_id:
        q = q.where(Case.dma_id == dma_id)
    rows = [service.case_summary(c) for c in session.scalars(q)]
    return {"as_of": iso_z(get_as_of(session)), "count": len(rows), "cases": rows}


@router.get("/cases/stats")
def case_stats(session: Session = Depends(get_session)) -> dict:
    """Counts by status and the analyst false-positive feedback by reason code (step 5.5)."""
    return service.stats(session)


@router.post("/cases", status_code=201)
def open_case(body: OpenIn, who: Actor = Depends(actor), session: Session = Depends(get_session)) -> dict:
    try:
        case = service.manual_open(session, body.dma_id, actor=who.name, role=who.role, note=body.note)
    except sm.TransitionError as err:
        raise _refused(err) from None
    return service.case_detail(session, case, who.role)


@router.get("/cases/{case_id}")
def get_case(case_id: str, x_actor_role: str | None = Header(default=None),
             session: Session = Depends(get_session)) -> dict:
    case = session.get(Case, case_id)
    if case is None:
        raise HTTPException(404, f"case '{case_id}' not found")
    return service.case_detail(session, case, x_actor_role)


@router.post("/cases/{case_id}/transition")
def transition(case_id: str, body: TransitionIn, who: Actor = Depends(actor),
               session: Session = Depends(get_session)) -> dict:
    try:
        case, warnings = service.transition(session, case_id, actor=who.name, role=who.role,
                                            body=body.model_dump())
    except sm.TransitionError as err:
        session.rollback()
        raise _refused(err) from None
    # Crew commitments changed: refresh the queue's crew recommendations (coalesced, never raises).
    recompute = trigger_recompute(f"case:{body.action}")
    return {**service.case_detail(session, case, who.role), "warnings": warnings,
            "recompute": {k: recompute.get(k) for k in ("snapshot_id", "coalesced", "error") if k in recompute}}


@router.get("/audit/export")
def audit_export(format: Literal["csv", "json"] = Query("csv"), case_id: str | None = None,
                 session: Session = Depends(get_session)) -> Response:
    rows = service.audit_rows(session, case_id)
    stamp = iso_z(get_as_of(session)).replace(":", "").replace("-", "")
    if format == "json":
        body = json.dumps({"as_of": iso_z(get_as_of(session)), "count": len(rows), "audit": rows},
                          ensure_ascii=False, indent=2)
        return Response(body, media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="nrw_case_audit_{stamp}.json"'})
    return Response(service.audit_csv(rows), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="nrw_case_audit_{stamp}.csv"'})
