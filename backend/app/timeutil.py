"""Time helpers. Convention: store naive datetimes that are always UTC; show Dhaka time (UTC+6) in the UI."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

DHAKA = timezone(timedelta(hours=6), "Asia/Dhaka")


def parse_utc(value: str) -> datetime:
    """Parse an ISO-8601 timestamp ('Z' or offset) into a naive UTC datetime. Naive input is taken as UTC."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("timestamp is empty")
    dt = datetime.fromisoformat(value.strip())
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def iso_z(dt: datetime | None) -> str | None:
    """Format a naive-UTC (or aware) datetime as 'YYYY-MM-DDTHH:MM:SSZ'."""
    if dt is None:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt.isoformat(timespec="seconds") + "Z"


def dhaka_str(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    aware = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt
    return aware.astimezone(DHAKA).strftime("%Y-%m-%d %H:%M")


def utcnow() -> datetime:
    """Wall-clock time (only for bookkeeping such as created_at, never for risk ages)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)
