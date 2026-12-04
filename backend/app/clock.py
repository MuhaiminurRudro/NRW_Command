"""Simulated clock (AS_OF). All risk ages use this, never the wall clock (plan §2.4)."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import AppState
from app.timeutil import iso_z, parse_utc

_KEY = "as_of"


def get_as_of(session: Session) -> datetime:
    row = session.get(AppState, _KEY)
    return parse_utc(row.value) if row else parse_utc(get_settings().as_of)


def set_as_of(session: Session, value: datetime, *, allow_backward: bool = False) -> datetime:
    """Move the clock. Replays only move it forward; reset/admin may move it back explicitly."""
    current = get_as_of(session)
    if value < current and not allow_backward:
        return current
    row = session.get(AppState, _KEY)
    if row is None:
        session.add(AppState(key=_KEY, value=iso_z(value)))
    else:
        row.value = iso_z(value)
    session.commit()
    return value


def reset_as_of(session: Session) -> datetime:
    return set_as_of(session, parse_utc(get_settings().as_of), allow_backward=True)
