"""File readers. CSV cells are read as strings (normalisation happens in normalize.py)."""
from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Any


class ParseError(ValueError):
    pass


def read_csv_text(text: str) -> list[dict[str, Any]]:
    reader = csv.DictReader(io.StringIO(text, newline=""))
    if not reader.fieldnames:
        raise ParseError("CSV has no header row")
    return [dict(row) for row in reader]


def read_csv(path: Path) -> list[dict[str, Any]]:
    return read_csv_text(path.read_text(encoding="utf-8-sig"))


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def parse_upload(filename: str | None, content: bytes) -> tuple[str, Any]:
    """Return ("csv", rows) or ("json", document) for an uploaded file."""
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ParseError("file is not UTF-8 text") from exc
    name = (filename or "").lower()
    stripped = text.lstrip()
    if name.endswith(".json") or stripped.startswith(("{", "[")):
        try:
            return "json", json.loads(text)
        except json.JSONDecodeError as exc:
            raise ParseError(f"invalid JSON: {exc.msg} (line {exc.lineno})") from exc
    return "csv", read_csv_text(text)
