"""Run R1–R4 for every DMA with per-role isolation (plan Phase 3; Phase 4 adds fusion on top)."""
from __future__ import annotations

import time
from datetime import datetime

from sqlalchemy.orm import Session

from app.clock import get_as_of
from app.faults import active_faults
from app.ml.store import get_models
from app.ml.training import ModelBundle
from app.obs.logging import get_logger
from app.roles import hydraulic, impact, reports_nlp, temporal
from app.roles.base import RoleOutput, run_role, run_role_isolated
from app.roles.data import DataBundle, load_bundle
from app.timeutil import iso_z

log = get_logger("roles")
ROLE_ORDER = ("temporal", "hydraulic", "reports", "impact")
ROLE_VERSIONS = {"temporal": temporal.VERSION, "hydraulic": hydraulic.VERSION, "reports": reports_nlp.VERSION,
                 "impact": impact.VERSION}


def run_roles(session: Session, as_of: datetime | None = None, faults: set[str] | None = None,
              models: ModelBundle | None = None) -> dict:
    """Run every role. `models` may be injected (tests); otherwise loaded or trained via the store."""
    start = time.perf_counter()
    as_of = as_of or get_as_of(session)
    faults = active_faults(session) if faults is None else faults
    bundle: DataBundle = load_bundle(session, as_of)
    if models is None:
        try:
            models = get_models(session)
        except Exception as exc:  # noqa: BLE001 - roles fall back to rule-only scoring
            log.error("models_unavailable", error=repr(exc))
    result = run_roles_on_bundle(bundle, models, faults)
    result["duration_ms"] = round((time.perf_counter() - start) * 1000, 2)
    log.info("roles_run", as_of=result["as_of"], duration_ms=result["duration_ms"],
             roles={k: v["status"] for k, v in result["roles"].items()})
    return result


def run_roles_on_bundle(bundle: DataBundle, models: ModelBundle | None, faults: set[str], *,
                        isolated: bool = False) -> dict:
    """Run R1-R4 on an already loaded bundle. `isolated` (simulator): no breakers, metrics or fault modes."""
    start = time.perf_counter()
    run_role_fn = run_role_isolated if isolated else run_role
    as_of = bundle.as_of
    ids = bundle.dma_ids
    info: dict[str, dict] = {}
    outputs: dict[str, dict[str, RoleOutput]] = {}

    outputs["temporal"], info["temporal"] = run_role_fn("temporal", temporal.VERSION, ids,
                                                     lambda: temporal.run(bundle, models), faults)
    outputs["hydraulic"], info["hydraulic"] = run_role_fn("hydraulic", hydraulic.VERSION, ids,
                                                       lambda: hydraulic.run(bundle, models), faults)
    holder: dict = {}

    def _reports():
        holder["analysis"] = reports_nlp.analyze(bundle, models)
        return holder["analysis"].outputs

    outputs["reports"], info["reports"] = run_role_fn("reports", reports_nlp.VERSION, ids, _reports, faults)
    outputs["impact"], info["impact"] = run_role_fn(
        "impact", impact.VERSION, ids, lambda: impact.run(bundle, outputs["temporal"], outputs["reports"]), faults)

    for name in ROLE_ORDER:
        per_dma = [o.status for o in outputs[name].values()]
        info[name]["dma_status"] = {s: per_dma.count(s) for s in sorted(set(per_dma))}
        info[name]["version"] = ROLE_VERSIONS[name]
    analysis = holder.get("analysis")
    result = {
        "as_of": iso_z(as_of),
        "roles": info,
        "models": None if models is None else {"version": models.version, "trained_at": models.trained_at,
                                               **models.meta},
        "outputs": {d: {name: outputs[name][d].to_dict() for name in ROLE_ORDER} for d in ids},
        "reports": analysis.annotations if analysis else [],
        "unresolved_reports": analysis.unresolved if analysis else [],
        "bundle": bundle,
        "duration_ms": round((time.perf_counter() - start) * 1000, 2),
    }
    return result
