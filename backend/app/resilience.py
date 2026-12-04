"""Circuit breakers for the roles, the learned ranker and the database (plan 7.1, 7.6).

A breaker counts consecutive failures. At the threshold it opens: calls are skipped (the role is reported
down, the ranker falls back, the API serves its read-only cache) until a cooldown passes. Then one trial
call is let through (half-open): success closes the breaker, failure opens it again with a longer cooldown
(exponential backoff, capped). Breakers use real (monotonic) time, not the simulated AS_OF clock.
"""
from __future__ import annotations

import threading
import time

from app.obs.logging import get_logger
from app.obs.metrics import CIRCUIT_OPEN

log = get_logger("resilience")

CLOSED, OPEN, HALF_OPEN = "closed", "open", "half_open"


class CircuitBreaker:
    def __init__(self, name: str, threshold: int = 3, cooldown_s: float = 30.0, max_cooldown_s: float = 120.0):
        self.name = name
        self.threshold = threshold
        self.base_cooldown_s = cooldown_s
        self.max_cooldown_s = max_cooldown_s
        self._lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        self.state = CLOSED
        self.failures = 0
        self.trips = 0
        self.cooldown_s = self.base_cooldown_s
        self.open_until = 0.0
        self.last_error: str | None = None
        CIRCUIT_OPEN.labels(self.name).set(0)

    def allow(self) -> bool:
        """True if a call may go ahead (closed, or the cooldown has passed: one half-open trial)."""
        with self._lock:
            if self.state == OPEN and time.monotonic() >= self.open_until:
                self.state = HALF_OPEN
                log.info("circuit_half_open", breaker=self.name)
            return self.state != OPEN

    def success(self) -> None:
        with self._lock:
            if self.state != CLOSED:
                log.info("circuit_closed", breaker=self.name, after_trips=self.trips)
            self.state, self.failures, self.trips = CLOSED, 0, 0
            self.cooldown_s = self.base_cooldown_s
            CIRCUIT_OPEN.labels(self.name).set(0)

    def failure(self, error: str) -> None:
        with self._lock:
            self.failures += 1
            self.last_error = error
            if self.state == HALF_OPEN or self.failures >= self.threshold:
                if self.state == HALF_OPEN:  # the trial failed: back off further
                    self.cooldown_s = min(self.cooldown_s * 2, self.max_cooldown_s)
                self.state = OPEN
                self.trips += 1
                self.open_until = time.monotonic() + self.cooldown_s
                CIRCUIT_OPEN.labels(self.name).set(1)
                log.warning("circuit_open", breaker=self.name, failures=self.failures, cooldown_s=self.cooldown_s,
                            error=error)

    def retry_in_s(self) -> float | None:
        if self.state != OPEN:
            return None
        return round(max(0.0, self.open_until - time.monotonic()), 1)

    def describe(self) -> dict:
        return {"state": self.state, "failures": self.failures, "threshold": self.threshold,
                "retry_in_s": self.retry_in_s(), "cooldown_s": self.cooldown_s, "last_error": self.last_error}


ROLE_NAMES = ("temporal", "hydraulic", "reports", "impact")
BREAKERS: dict[str, CircuitBreaker] = {}


def configure(threshold: int, cooldown_s: float) -> None:
    """(Re)create the role and ranker breakers. Called at startup and by tests."""
    BREAKERS.clear()
    for name in (*ROLE_NAMES, "ranker"):
        BREAKERS[name] = CircuitBreaker(name, threshold=threshold, cooldown_s=cooldown_s)


def breaker(name: str) -> CircuitBreaker:
    if name not in BREAKERS:
        BREAKERS[name] = CircuitBreaker(name)
    return BREAKERS[name]


def reset_all() -> None:
    for b in BREAKERS.values():
        b.reset()


def describe_all() -> dict:
    return {name: b.describe() for name, b in BREAKERS.items()}


def next_retry_s() -> float | None:
    """Seconds until the earliest open role/ranker breaker allows a trial call (None if none is open)."""
    waits = [b.retry_in_s() for b in BREAKERS.values() if b.state == OPEN]
    return min(waits) if waits else None


configure(3, 30.0)
