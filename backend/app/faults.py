"""Fault injection (plan 7.1): the FAULTS environment variable plus switches set at runtime.

A fault token is "<component>" (switched off), "<component>:error" (raises on every call) or
"<component>:slow" (exceeds its timeout). The last two exercise the real failure path: timeout or
exception -> role down -> circuit breaker. Components: temporal, hydraulic, reports, impact, ranker.

Runtime switches live in app_state, so the next fusion run sees them and a reset to baseline clears them.
Environment faults cannot be switched off at runtime. The database fault ("db", plan 7.6) is separate
(app/dbguard.py): it lives in memory, because a switch stored in the database cannot be read while the
database is down.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.config import get_settings
from app.state import get_value, set_value

RUNTIME_KEY = "runtime_faults"
SWITCHABLE = ("temporal", "hydraulic", "reports", "impact", "ranker")
MODES = ("down", "error", "slow")


def _valid(token: str) -> bool:
    name, _, mode = token.partition(":")
    return name in SWITCHABLE and (not mode or mode in ("error", "slow"))


def mode_of(faults: set[str], name: str) -> str | None:
    """'down', 'error', 'slow' or None for one component."""
    if name in faults:
        return "down"
    for mode in ("error", "slow"):
        if f"{name}:{mode}" in faults:
            return mode
    return None


def env_faults() -> set[str]:
    return {f for f in get_settings().fault_set if f != "db"}


def runtime_faults(session: Session) -> set[str]:
    raw = get_value(session, RUNTIME_KEY, "") or ""
    return {f for f in raw.split(",") if _valid(f)}


def active_faults(session: Session) -> set[str]:
    return env_faults() | runtime_faults(session)


def set_runtime_faults(session: Session, faults: set[str]) -> set[str]:
    bad = {f for f in faults if not _valid(f)}
    if bad:
        raise ValueError(f"unknown or non-switchable faults {sorted(bad)}; allowed {list(SWITCHABLE)}, "
                         f"optionally with :error or :slow")
    names = [f.partition(":")[0] for f in faults]
    dup = sorted({n for n in names if names.count(n) > 1})
    if dup:
        raise ValueError(f"one fault mode per component; got several for {dup}")
    set_value(session, RUNTIME_KEY, ",".join(sorted(faults)))
    return set(faults)


def describe(session: Session) -> dict:
    env = env_faults()
    runtime = runtime_faults(session)
    active = env | runtime
    return {"active": sorted(active), "env": sorted(env), "runtime": sorted(runtime),
            "switchable": list(SWITCHABLE), "modes": list(MODES),
            "by_component": {n: mode_of(active, n) for n in SWITCHABLE}}
