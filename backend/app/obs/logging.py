"""Structured JSON logging to stdout (container-friendly)."""
from __future__ import annotations

import json
import logging
import sys

import structlog

from app.obs.redact import redact_log_event


class _LazyStream:
    """Resolves sys.stdout / sys.stderr at write time (survives stream swaps, e.g. test capture)."""

    def __init__(self, name: str):
        self._name = name

    def write(self, data: str) -> int:
        return getattr(sys, self._name).write(data)

    def flush(self) -> None:
        getattr(sys, self._name).flush()


def configure_logging(level: str = "INFO", stream: str = "stdout") -> None:
    """JSON logs. The API logs to stdout; the CLI uses stderr so stdout carries only its result."""
    numeric = logging.getLevelName(level.upper())
    if not isinstance(numeric, int):
        numeric = logging.INFO
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True, key="ts"),
            structlog.processors.format_exc_info,
            redact_log_event,  # last before rendering, so tracebacks and bound context are scrubbed too
            structlog.processors.JSONRenderer(serializer=json.dumps, ensure_ascii=False),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(numeric),
        logger_factory=structlog.PrintLoggerFactory(file=_LazyStream(stream)),
        cache_logger_on_first_use=False,
    )


def get_logger(component: str):
    # Lazy proxy: binds on first use, so module-level loggers pick up configure_logging() output format.
    return structlog.get_logger(component=component)
