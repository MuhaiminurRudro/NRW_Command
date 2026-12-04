"""Read access to queue snapshots (the fusion pipeline writes them from Phase 4)."""
from __future__ import annotations

from sqlalchemy import select

from app import db
from app.models import Snapshot
from app.timeutil import iso_z, utcnow


def latest_snapshot(session) -> Snapshot | None:
    return session.scalars(select(Snapshot).order_by(Snapshot.id.desc()).limit(1)).first()


def latest_snapshot_info() -> dict | None:
    """Small summary for health/status endpoints. Never raises."""
    try:
        with db.new_session() as session:
            snap = latest_snapshot(session)
            if snap is None:
                return {"id": None, "created_at": None, "age_seconds": None}
            return {
                "id": snap.id,
                "created_at": iso_z(snap.created_at),
                "age_seconds": round((utcnow() - snap.created_at).total_seconds(), 1),
            }
    except Exception:  # noqa: BLE001
        return None
