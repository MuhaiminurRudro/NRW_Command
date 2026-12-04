"""Public citizen complaint form API (app/citizen.py). Anonymous: no actor headers, no admin token."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app import citizen
from app.db import get_session
from app.fusion.recompute import trigger_recompute
from app.obs.logging import get_logger

router = APIRouter(prefix="/api/citizen", tags=["citizen"])
log = get_logger("citizen")


def _client(request: Request) -> str:
    # Behind the bundled nginx the last X-Forwarded-For entry is the address nginx saw. Used only for the rate limit.
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[-1].strip()
    return request.client.host if request.client else "unknown"


@router.get("/areas")
def list_areas(session: Session = Depends(get_session)) -> dict:
    """Areas a citizen can pick, with English and Bangla names."""
    return {"areas": citizen.areas(session), "details_max": citizen.DETAILS_MAX, "landmark_max": citizen.LANDMARK_MAX}


@router.post("/reports", status_code=201)
def submit_report(body: citizen.ComplaintIn, request: Request, session: Session = Depends(get_session)):
    """Store an anonymous complaint as a citizen report and recompute the queue. Returns a reference number."""
    client = _client(request)
    wait = citizen.LIMITER.check(client)
    if wait is not None:
        log.warning("citizen_rate_limited", retry_in_s=round(wait))
        return JSONResponse(
            {"detail": {"code": "rate_limited", "message": "Too many reports from this device. Please try again later.",
                        "retry_in_s": round(wait)}},
            status_code=429, headers={"Retry-After": str(int(wait))})
    try:
        ref = citizen.submit(session, body)
    except ValueError as exc:  # includes UnknownArea
        citizen.LIMITER.release(client)
        raise HTTPException(422, str(exc)) from exc
    except Exception:  # e.g. the database is down (the guard answers 503 read-only)
        citizen.LIMITER.release(client)
        raise
    log.info("citizen_report", reference=ref, problem=body.problem, area=body.area or "unsure", lang=body.lang,
             has_details=body.details is not None, has_landmark=body.landmark is not None)
    trigger_recompute("citizen_report")
    session.expire_all()  # read the annotations the recompute just wrote
    return citizen.status(session, ref)


@router.get("/reports/{reference}")
def report_status(reference: str, session: Session = Depends(get_session)) -> dict:
    """What has happened since: the area it was placed in and whether the area is under investigation."""
    found = citizen.status(session, reference)
    if found is None:
        raise HTTPException(404, "No report with this reference number.")
    return found
