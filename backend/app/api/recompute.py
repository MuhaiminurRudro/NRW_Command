"""Recompute trigger and explanation / decision views served from the latest snapshot (plan 4.3, 4.4)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import require_admin
from app.db import get_session
from app.fusion.recompute import trigger_recompute
from app.snapshots import latest_snapshot

router = APIRouter(prefix="/api", tags=["fusion"])


@router.post("/recompute", dependencies=[Depends(require_admin)])
def force_recompute() -> dict:
    return trigger_recompute("manual")


def _snapshot_or_404(session: Session):
    snap = latest_snapshot(session)
    if snap is None:
        raise HTTPException(404, "no snapshot yet")
    return snap


@router.get("/queue/{dma_id}/explanation")
def explanation(dma_id: str, session: Session = Depends(get_session)) -> dict:
    """English card, Bangla and Banglish alerts, and the fusion decision record for one DMA."""
    snap = _snapshot_or_404(session)
    exp = snap.payload.get("explanations", {}).get(dma_id)
    if exp is None:
        raise HTTPException(404, f"unknown dma_id {dma_id}")
    return {"snapshot_id": snap.id, "as_of": snap.payload.get("as_of"), "dma_id": dma_id, **exp,
            "fusion": snap.payload.get("fusion", {}).get(dma_id)}


@router.get("/reports/unresolved")
def unresolved_reports(session: Session = Depends(get_session)) -> dict:
    """F9: reports whose DMA could not be resolved. They count toward no DMA and need review."""
    snap = _snapshot_or_404(session)
    rows = snap.payload.get("unresolved_reports", [])
    return {"snapshot_id": snap.id, "count": len(rows), "rule": "F9", "reports": rows}
