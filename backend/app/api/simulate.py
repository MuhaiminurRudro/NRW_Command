"""What-if simulator API: read-only, runs the real engine on a copy of the live data (app/simulate.py)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app import simulate as sim
from app.db import get_session

router = APIRouter(prefix="/api/simulate", tags=["simulator"])


@router.get("/inputs")
def simulation_inputs(session: Session = Depends(get_session)) -> dict:
    """Live value behind every slider for each area, plus the live (baseline) ranking it starts from."""
    try:
        return sim.inputs(session)
    except sim.SimulationUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc


@router.post("")
def run_simulation(req: sim.SimulationRequest, session: Session = Depends(get_session)) -> dict:
    """Apply the changes to a copy of the data and run roles, fusion, ranker and explanations. Nothing is saved."""
    try:
        return sim.simulate(session, req)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except sim.SimulationUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
