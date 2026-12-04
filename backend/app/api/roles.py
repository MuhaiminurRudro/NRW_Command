"""Read-only view of the intelligence roles (plan Phase 3; for debugging, validation and the demo)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.db import get_session
from app.ranking.crew_optimizer import crew_board
from app.roles.pipeline import run_roles

router = APIRouter(prefix="/api", tags=["roles"])


@router.get("/roles")
def get_roles(dma_id: str | None = Query(default=None), session: Session = Depends(get_session)) -> dict:
    """Run R1–R4 at the simulated clock and return every role output (nothing is persisted)."""
    result = run_roles(session)
    bundle = result.pop("bundle")
    result["crews"] = crew_board(bundle)
    if dma_id is not None:
        if dma_id not in result["outputs"]:
            raise HTTPException(status_code=404, detail=f"unknown dma_id {dma_id}")
        result["outputs"] = {dma_id: result["outputs"][dma_id]}
        result["reports"] = [r for r in result["reports"] if r["resolved_dma_id"] == dma_id]
    return result
