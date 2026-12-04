"""Ranked queue. Served from the latest snapshot only, so it stays fast under load (plan §4)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.cases.service import case_refs
from app.clock import get_as_of
from app.contracts import QueueResponse
from app.db import get_session
from app.readcache import get_or_build
from app.snapshots import latest_snapshot
from app.state import GLOBAL_INGEST_STATUS, get_value
from app.timeutil import iso_z
from app.versions import POLICY_VERSION

router = APIRouter(prefix="/api", tags=["queue"])


@router.get("/queue", response_model=QueueResponse)
def get_queue(session: Session = Depends(get_session)) -> Response:
    """Built once per data change (any committed write invalidates it), then served as cached bytes."""
    body = get_or_build("queue", lambda: _build_queue(session).model_dump_json().encode(), "queue", session)
    return Response(content=body, media_type="application/json")


def _build_queue(session: Session) -> QueueResponse:
    snap = latest_snapshot(session)
    if snap is None:
        return QueueResponse(
            snapshot_id=None,
            generated_at=None,
            as_of=iso_z(get_as_of(session)),
            policy_version=POLICY_VERSION,
            ranker="none",
            global_ingest_status=get_value(session, GLOBAL_INGEST_STATUS, "unknown"),
            items=[],
        )
    payload = {k: v for k, v in snap.payload.items() if k in QueueResponse.model_fields}
    payload["snapshot_id"] = snap.id
    # Cases change between fusion runs (human transitions), so their references are read live.
    refs = case_refs(session)
    payload["items"] = [{**it, "case": refs.get(it["dma_id"])} for it in payload["items"]]
    return QueueResponse.model_validate(payload)
