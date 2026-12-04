"""Common role output contract and the fault-tolerant runner (plan Phase 3 interface)."""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import asdict, dataclass, field
from typing import Any, Callable

from app.config import get_settings
from app.obs.logging import get_logger
from app.obs.metrics import ROLE_ERRORS, ROLE_UP
from app.resilience import breaker

log = get_logger("roles")


@dataclass
class RoleOutput:
    role: str  # temporal | hydraulic | reports | impact
    dma_id: str
    score: float | None  # 0..1 risk contribution (None when the role is down for this DMA)
    confidence: float  # 0..1, the role's own confidence
    status: str  # ok | degraded | down
    version: str
    patterns: list[str] = field(default_factory=list)
    hypotheses: dict[str, float] = field(default_factory=dict)
    evidence: list[dict] = field(default_factory=list)
    data_as_of: str | None = None
    note: str | None = None
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def down(cls, role: str, dma_id: str, version: str, note: str) -> "RoleOutput":
        return cls(role=role, dma_id=dma_id, score=None, confidence=0.0, status="down", version=version, note=note)


def clip(value: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, value))


def signed_pct(change: float, digits: int = 0) -> str:
    """'+12%' / '-3%'; a change that rounds to zero is '+0%', never '-0%'."""
    v = round(change, digits)
    return f"{(v if v != 0 else 0.0):+.{digits}f}%"


def sla_phrase(hours_left: float) -> str:
    """Plain SLA status for evidence text: 'SLA 36 h left', 'SLA due now', 'SLA overdue by 5 h'."""
    h = round(hours_left)
    if h > 0:
        return f"SLA {h} h left"
    return "SLA due now" if h == 0 else f"SLA overdue by {-h} h"


def evidence(eid: str, etype: str, text: str, source: str, observed_at: str | None = None,
             value: float | None = None, baseline: float | None = None) -> dict:
    return {"id": eid, "type": etype, "text": text, "source": source, "observed_at": observed_at,
            "value": value, "baseline": baseline}


def injected(fn: Callable[[], Any], mode: str | None, timeout_s: float) -> Callable[[], Any]:
    """Wrap a call so an ':error' fault raises and a ':slow' fault exceeds the timeout (plan 7.1)."""
    if mode == "error":
        def _raise():
            raise RuntimeError("injected error (fault mode :error)")
        return _raise
    if mode == "slow":
        def _slow():
            time.sleep(timeout_s + 0.5)
            return fn()
        return _slow
    return fn


def run_role_isolated(name: str, version: str, dma_ids: list[str], fn: Callable[[], dict[str, RoleOutput]],
                      faults: set[str], timeout_s: float | None = None) -> tuple[dict[str, RoleOutput], dict]:
    """Run one role for a what-if simulation: same outputs, but no breaker, no metrics and no fault modes.

    A role named in `faults` is switched off (status "down" for every DMA), exactly as fusion sees a role that
    is down in production; the live breakers and Prometheus gauges are never touched.
    """
    if name in faults:
        return ({d: RoleOutput.down(name, d, version, "switched off in the simulator") for d in dma_ids},
                {"status": "down", "reason": "switched_off", "duration_ms": 0.0})
    start = time.perf_counter()
    try:
        outputs, info = fn(), {"status": "ok", "reason": None}
    except Exception as exc:  # noqa: BLE001
        log.warning("simulated_role_failed", role=name, error=repr(exc))
        outputs = {d: RoleOutput.down(name, d, version, "role failed in the simulation") for d in dma_ids}
        info = {"status": "down", "reason": "exception"}
    info["duration_ms"] = round((time.perf_counter() - start) * 1000, 2)
    return outputs, info


def run_role(name: str, version: str, dma_ids: list[str], fn: Callable[[], dict[str, RoleOutput]],
             faults: set[str], timeout_s: float | None = None) -> tuple[dict[str, RoleOutput], dict]:
    """Run one role with fault injection, a timeout, exception isolation and a circuit breaker.

    A failed, timed-out, fault-injected or circuit-open role returns status="down" for every DMA, so fusion
    renormalises over the remaining roles (rule F7) instead of the whole pipeline failing.
    """
    from app.faults import mode_of  # local: app.faults imports settings/state, keep this module light

    timeout_s = get_settings().role_timeout_s if timeout_s is None else timeout_s
    start = time.perf_counter()
    mode = mode_of(faults, name)
    br = breaker(name)

    def all_down(note: str) -> dict[str, RoleOutput]:
        return {d: RoleOutput.down(name, d, version, note) for d in dma_ids}

    if mode == "down":
        ROLE_UP.labels(name).set(0)
        log.warning("role_down", role=name, reason="fault_injected")
        return all_down("role disabled by fault injection"), {"status": "down", "reason": "fault_injected",
                                                              "duration_ms": 0.0, "breaker": br.describe()}
    if not br.allow():
        ROLE_UP.labels(name).set(0)
        retry = br.retry_in_s()
        log.warning("role_down", role=name, reason="circuit_open", retry_in_s=retry)
        return all_down(f"circuit open after {br.failures} failures ({br.last_error}); "
                        f"next trial in about {retry:.0f}s"), {"status": "down", "reason": "circuit_open",
                                                               "duration_ms": 0.0, "breaker": br.describe()}
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        outputs = pool.submit(injected(fn, mode, timeout_s)).result(timeout=timeout_s)
        ROLE_UP.labels(name).set(1)
        br.success()
        info = {"status": "ok", "reason": None}
    except FutureTimeout:
        ROLE_UP.labels(name).set(0)
        ROLE_ERRORS.labels(name).inc()
        br.failure(f"timeout after {timeout_s:g}s")
        log.error("role_down", role=name, reason="timeout", timeout_s=timeout_s, breaker=br.state)
        outputs = all_down(f"role timed out after {timeout_s:g}s")
        info = {"status": "down", "reason": "timeout"}
    except Exception as exc:  # noqa: BLE001
        ROLE_UP.labels(name).set(0)
        ROLE_ERRORS.labels(name).inc()
        br.failure(type(exc).__name__)
        log.error("role_down", role=name, reason="exception", error=repr(exc), breaker=br.state)
        outputs = all_down("role failed; see logs")
        info = {"status": "down", "reason": "exception"}
    finally:
        pool.shutdown(wait=False)
    info["duration_ms"] = round((time.perf_counter() - start) * 1000, 2)
    info["breaker"] = br.describe()
    return outputs, info
