"""Turn raw CSV cells (all strings) into schema-typed values (plan Step 2.1).

Handles the Data_Pack traps:
- T1  data_quality_flags is a string in CSV, an array in the schema -> split on "|".
- T2  "null" written as a literal string -> None.
- Bangla digits in numeric cells -> ASCII digits.
Values that cannot be converted are left as strings so the JSON schema reports a precise type error.
"""
from __future__ import annotations

import math
from typing import Any

BN_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
NULL_TOKENS = {"", "null"}


def clean_cell(value: Any) -> Any:
    if isinstance(value, str):
        stripped = value.strip()
        return None if stripped.lower() in NULL_TOKENS else stripped
    return value


def split_pipe(value: str) -> list[str]:
    return [part.strip() for part in value.split("|") if part.strip()]


def bn_to_ascii_digits(value: str) -> str:
    return value.translate(BN_DIGITS)


def _types(spec: dict) -> list[str]:
    t = spec.get("type")
    if t is None:
        return []
    return [t] if isinstance(t, str) else list(t)


def _to_number(value: str, integer_only: bool) -> Any:
    try:
        num = float(bn_to_ascii_digits(value))
    except ValueError:
        return value
    if not math.isfinite(num):
        return value
    if integer_only:
        return int(num) if num.is_integer() else num  # non-integral stays float -> schema type error
    return num


def coerce_row(raw: dict[str, Any], schema: dict) -> dict[str, Any]:
    """Coerce one CSV row using the property types in its JSON schema.

    Empty and "null" cells are dropped, so a missing required field is reported as 'required'.
    Columns not in the schema are kept as cleaned strings (the schemas allow extra properties).
    """
    props: dict = schema.get("properties", {})
    out: dict[str, Any] = {}
    for key, value in raw.items():
        if key is None:  # surplus cells without a header
            continue
        name = key.strip()
        cleaned = clean_cell(value)
        if cleaned is None:
            continue
        types = _types(props.get(name, {}))
        if isinstance(cleaned, str) and "array" in types:
            out[name] = split_pipe(cleaned)
        elif isinstance(cleaned, str) and ("number" in types or "integer" in types):
            out[name] = _to_number(cleaned, integer_only="integer" in types and "number" not in types)
        else:
            out[name] = cleaned
    return out
