"""Common role output contract and the fault-tolerant runner (plan Phase 3 interface)."""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import asdict, dataclass, field
from typing import Any, Callable

from app.obs.logging import get_logger
from app.obs.metrics import ROLE_ERRORS, ROLE_UP

log = get_logger("roles")
ROLE_TIMEOUT_S = 10.0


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


def evidence(eid: str, etype: str, text: str, source: str, observed_at: str | None = None,
             value: float | None = None, baseline: float | None = None) -> dict:
    return {"id": eid, "type": etype, "text": text, "source": source, "observed_at": observed_at,
            "value": value, "baseline": baseline}


def run_role(name: str, version: str, dma_ids: list[str], fn: Callable[[], dict[str, RoleOutput]],
             faults: set[str], timeout_s: float = ROLE_TIMEOUT_S) -> tuple[dict[str, RoleOutput], dict]:
    """Run one role with fault injection, a timeout and exception isolation.

    A failed, timed-out or fault-injected role returns status="down" for every DMA, so fusion can
    renormalise over the remaining roles (rule F7) instead of the whole pipeline failing.
    """
    start = time.perf_counter()
    if name in faults:
        ROLE_UP.labels(name).set(0)
        log.warning("role_down", role=name, reason="fault_injected")
        outputs = {d: RoleOutput.down(name, d, version, "role disabled by fault injection") for d in dma_ids}
        return outputs, {"status": "down", "reason": "fault_injected", "duration_ms": 0.0}
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        outputs = pool.submit(fn).result(timeout=timeout_s)
        ROLE_UP.labels(name).set(1)
        info = {"status": "ok", "reason": None}
    except FutureTimeout:
        ROLE_UP.labels(name).set(0)
        ROLE_ERRORS.labels(name).inc()
        log.error("role_down", role=name, reason="timeout", timeout_s=timeout_s)
        outputs = {d: RoleOutput.down(name, d, version, f"role timed out after {timeout_s:.0f}s") for d in dma_ids}
        info = {"status": "down", "reason": "timeout"}
    except Exception as exc:  # noqa: BLE001
        ROLE_UP.labels(name).set(0)
        ROLE_ERRORS.labels(name).inc()
        log.error("role_down", role=name, reason="exception", error=repr(exc))
        outputs = {d: RoleOutput.down(name, d, version, "role failed; see logs") for d in dma_ids}
        info = {"status": "down", "reason": "exception"}
    finally:
        pool.shutdown(wait=False)
    info["duration_ms"] = round((time.perf_counter() - start) * 1000, 2)
    return outputs, info
