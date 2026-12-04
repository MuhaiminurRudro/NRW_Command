"""Schema validation against the provided Data_Pack JSON schemas (plan Step 2.2).

- Draft 2020-12 with FormatChecker, so `format: date-time` is enforced (trap T12;
  needs the rfc3339-validator package).
- Referential checks (e.g. dma_id must exist in dma_master; trap T13) live in the ingest service.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

REASON_CODES = {
    "type": "invalid_type",
    "required": "missing_required",
    "enum": "invalid_enum",
    "minimum": "below_minimum",
    "maximum": "above_maximum",
    "format": "invalid_format",
    "pattern": "invalid_pattern",
    "maxLength": "too_long",
}
_REQUIRED_FIELD = re.compile(r"'([^']+)' is a required property")


@dataclass(frozen=True)
class RowError:
    field: str | None
    code: str
    message: str


@lru_cache(maxsize=32)
def _load(schema_path: str) -> tuple[dict, Draft202012Validator]:
    schema = json.loads(Path(schema_path).read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return schema, Draft202012Validator(schema, format_checker=FormatChecker())


def load_schema(schemas_dir: Path, name: str) -> tuple[dict, Draft202012Validator]:
    return _load(str((schemas_dir / f"{name}.schema.json").resolve()))


def schema_errors(validator: Draft202012Validator, row: dict) -> list[RowError]:
    errors: list[RowError] = []
    for err in sorted(validator.iter_errors(row), key=lambda e: [str(p) for p in e.absolute_path]):
        if err.validator == "required":
            match = _REQUIRED_FIELD.search(err.message)
            field = match.group(1) if match else None
        else:
            field = str(err.absolute_path[0]) if err.absolute_path else None
        errors.append(RowError(field, REASON_CODES.get(str(err.validator), "schema_other"), err.message))
    return errors
