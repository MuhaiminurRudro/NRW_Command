"""Read/write helpers for small pieces of application state kept in app_state."""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.models import AppState

GLOBAL_INGEST_STATUS = "global_ingest_status"  # ok | degraded | down | unknown


def get_value(session: Session, key: str, default: str | None = None) -> str | None:
    row = session.get(AppState, key)
    return row.value if row else default


def set_value(session: Session, key: str, value: str, *, commit: bool = True) -> None:
    row = session.get(AppState, key)
    if row is None:
        session.add(AppState(key=key, value=value))
    else:
        row.value = value
    if commit:
        session.commit()
