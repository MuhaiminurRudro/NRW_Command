"""PII redaction for logs and stored rejection rows (hygiene, PDF §11)."""
from __future__ import annotations

import re
from typing import Any

_PHONE = re.compile(r"(?:\+?880[\s-]?|0)1[3-9]\d{2}[\s-]?\d{6}")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_TEXT_FIELDS = {"text", "notes"}
_COORD_FIELDS = {"lat", "lon"}
TEXT_KEEP = 40


def redact_text(value: str, keep: int = TEXT_KEEP) -> str:
    masked = _EMAIL.sub("[email]", _PHONE.sub("[phone]", value))
    return masked if len(masked) <= keep else masked[:keep] + "…"


def redact_row(row: dict[str, Any]) -> dict[str, Any]:
    """Copy of a row that is safe to log or store as rejection evidence."""
    out: dict[str, Any] = {}
    for key, value in row.items():
        if value is None:
            out[key] = None
        elif key in _TEXT_FIELDS and isinstance(value, str):
            out[key] = redact_text(value)
        elif key in _COORD_FIELDS:
            try:
                out[key] = round(float(value), 3)
            except (TypeError, ValueError):
                out[key] = value
        elif isinstance(value, str):
            out[key] = _EMAIL.sub("[email]", _PHONE.sub("[phone]", value))
        else:
            out[key] = value
    return out


# Keys whose string value is free text from citizens or operators: logged as a length only.
_FREE_TEXT_KEYS = {"text", "notes", "note", "body_text", "report_text"}


def _scrub(value: Any, key: str | None = None, depth: int = 0) -> Any:
    if depth > 4:
        return value
    if key in _COORD_FIELDS and isinstance(value, (int, float)) and not isinstance(value, bool):
        return round(float(value), 3)
    if isinstance(value, str):
        if key in _FREE_TEXT_KEYS:
            return f"[redacted {len(value)} chars]"
        return _EMAIL.sub("[email]", _PHONE.sub("[phone]", value))
    if isinstance(value, dict):
        return {k: _scrub(v, k, depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_scrub(v, None, depth + 1) for v in value]
    return value


def redact_log_event(_logger: Any, _method: str, event_dict: dict) -> dict:
    """structlog processor (plan 7.3): every log line, whoever wrote it. Free-text fields become a length,
    phone numbers and e-mail addresses are masked anywhere (also inside error messages), lat/lon -> 3 dp."""
    return {k: (v if k in ("ts", "level") else _scrub(v, k)) for k, v in event_dict.items()}
