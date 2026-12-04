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
