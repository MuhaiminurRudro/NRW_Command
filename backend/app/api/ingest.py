"""Ingest over HTTP (plan Step 2.3)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.fusion.recompute import trigger_recompute
from app.ingest.loaders import ParseError, parse_upload
from app.ingest.service import ALL_KINDS, DOCUMENT_KINDS, ingest_payload
from app.models import IngestBatch, IngestRejection
from app.timeutil import iso_z

router = APIRouter(prefix="/api/ingest", tags=["ingest"])
MAX_UPLOAD_BYTES = 5 * 1024 * 1024


@router.get("/kinds")
def kinds() -> dict:
    return {"tabular": sorted(ALL_KINDS - DOCUMENT_KINDS), "document": sorted(DOCUMENT_KINDS)}


@router.post("/{kind}")
async def upload(kind: str, file: UploadFile = File(...), session: Session = Depends(get_session)) -> dict:
    if kind not in ALL_KINDS:
        raise HTTPException(404, f"unknown kind '{kind}'; choose from {sorted(ALL_KINDS)}")
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "file larger than 5 MB")
    try:
        fmt, payload = parse_upload(file.filename, content)
    except ParseError as exc:
        raise HTTPException(400, str(exc)) from exc
    if kind in DOCUMENT_KINDS and fmt != "json":
        raise HTTPException(400, f"{kind} must be a JSON document")
    result = ingest_payload(session, kind, payload, source="upload", filename=file.filename).to_dict()
    if result.get("accepted", 0) or kind in DOCUMENT_KINDS:
        result["recompute"] = await run_in_threadpool(trigger_recompute, f"ingest:{kind}")
    return result


@router.get("/batches")
def batches(limit: int = Query(50, ge=1, le=500), session: Session = Depends(get_session)) -> list[dict]:
    rows = session.scalars(select(IngestBatch).order_by(IngestBatch.id.desc()).limit(limit))
    return [{
        "id": b.id, "kind": b.kind, "source": b.source, "filename": b.filename, "status": b.status,
        "rows_total": b.rows_total, "accepted": b.rows_accepted, "rejected": b.rows_rejected,
        "started_at": iso_z(b.started_at), "finished_at": iso_z(b.finished_at),
    } for b in rows]


@router.get("/rejections")
def rejections(batch_id: int | None = None, limit: int = Query(100, ge=1, le=1000),
               session: Session = Depends(get_session)) -> list[dict]:
    stmt = select(IngestRejection, IngestBatch).join(IngestBatch, IngestRejection.batch_id == IngestBatch.id)
    if batch_id is not None:
        stmt = stmt.where(IngestRejection.batch_id == batch_id)
    stmt = stmt.order_by(IngestRejection.id.desc()).limit(limit)
    return [{
        "id": r.id, "batch_id": r.batch_id, "kind": b.kind, "source": b.source, "filename": b.filename,
        "row": r.row_number, "field": r.field, "reason": r.reason, "raw": r.raw, "at": iso_z(r.created_at),
    } for r, b in session.execute(stmt)]
