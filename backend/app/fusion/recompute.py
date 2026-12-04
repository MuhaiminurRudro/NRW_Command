"""Recompute pipeline (plan 4.4).

roles -> fusion (F1–F9) -> ranker (learned, else fallback MCDA = F10) -> crew optimizer (minus crews already
committed on cases) -> explainer -> validated snapshot -> R3 annotations persisted -> cases auto-opened
(step 5.2) -> `fusion_run` / `fusion_decision` events -> metrics.

Triggered after every ingest, scenario replay, reset and clock change, and at startup. Concurrent
triggers coalesce: if a run is in progress, one more run happens after it (debounce, D23).
"""
from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from datetime import datetime

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app import db
from app.clock import get_as_of
from app.contracts import QueueResponse
from app.explain import templates_bn, templates_en
from app.faults import active_faults, mode_of
from app.fusion.policy import FusionDecision, apply_fallback_ranker, fuse, mcda_priority
from app.cases import service as cases
from app.ml.store import get_models
from app.models import CitizenReport, Event, Snapshot
from app.obs.logging import get_logger
from app.obs.metrics import DMA_DATA_AGE, FUSION_DURATION, FUSION_RUNS, RANKER_FALLBACK, REVIEW_REQUIRED, SNAPSHOT_AGE
from app.ranking import learned
from app.ranking.crew_optimizer import ACTION_CREW, recommend
from app.resilience import breaker, next_retry_s
from app.roles.base import injected
from app.roles.data import DataBundle
from app.roles.pipeline import ROLE_ORDER, run_roles
from app.state import GLOBAL_INGEST_STATUS, get_value
from app.timeutil import iso_z, parse_utc, utcnow
from app.versions import POLICY_VERSION

log = get_logger("fusion")
RANKER_TIMEOUT_S = 2.0
KEEP_SNAPSHOTS = 200
SITE_TYPES = {"school", "clinic", "hospital"}
_lock = threading.Lock()
_pending = threading.Event()


# --------------------------------------------------------------------------- ranking


def _ranker_rows(decisions: dict[str, FusionDecision], outputs: dict) -> tuple[list[str], list]:
    ids = sorted(decisions)
    rows = []
    for d in ids:
        dec, t = decisions[d], outputs[d]["temporal"]
        primary = t["patterns"][0] if t["status"] != "down" and t["patterns"] else None
        rows.append(learned.feature_row(dec.scores["temporal"], t["confidence"] if t["status"] != "down" else None,
                                        primary, dec.scores["hydraulic"], dec.scores["reports"]))
    return ids, rows


def _learned_priorities(decisions: dict[str, FusionDecision], ids: list[str], probs) -> dict:
    # D24: priority = 100 * evidence * impact * (0.15 + 0.85 * P(actionable)). P gates 85% of the
    # priority (it saturates near 1 for every clear leak on this small history); the fused evidence
    # keeps signal strength in the ordering, and non-actionable items keep a small, ordered residual.
    return {d: (learned.priority(p, decisions[d].evidence_score, decisions[d].impact_multiplier), round(p, 4))
            for d, p in zip(ids, probs)}


def _fallback(decisions: dict[str, FusionDecision]) -> dict:
    for dec in decisions.values():
        apply_fallback_ranker(dec)
    return {d: (mcda_priority(dec), None) for d, dec in decisions.items()}


def _rank_isolated(decisions: dict[str, FusionDecision], outputs: dict, models,
                   faults: set[str]) -> tuple[str, dict, str | None]:
    """Simulator ranking: the same learned ranker and fallback, without the breaker, timeout or metrics."""
    reason = "switched_off" if "ranker" in faults else (
        "model_unavailable" if models is None or getattr(models, "ranker", None) is None else None)
    if reason is None:
        ids, rows = _ranker_rows(decisions, outputs)
        try:
            return learned.RANKER_NAME, _learned_priorities(decisions, ids, learned.predict(models.ranker, rows)), None
        except Exception as exc:  # noqa: BLE001
            reason = f"error: {type(exc).__name__}"
    return learned.FALLBACK_NAME, _fallback(decisions), reason


def _rank(decisions: dict[str, FusionDecision], outputs: dict, models, faults: set[str]) -> tuple[str, dict, str | None]:
    """Return (ranker name, {dma: (priority, p_actionable)}, fallback reason).

    The learned ranker runs behind a timeout and a circuit breaker; any failure means rule F10 (MCDA fallback,
    every item REVIEW REQUIRED, confidence capped).
    """
    mode = mode_of(faults, "ranker")
    br = breaker("ranker")
    reason = None
    if mode == "down":
        reason = "fault_injected"
    elif models is None or getattr(models, "ranker", None) is None:
        reason = "model_unavailable"
    elif not br.allow():
        reason = f"circuit_open ({br.last_error}; next trial in about {br.retry_in_s():.0f}s)"
    if reason is None:
        ids, rows = _ranker_rows(decisions, outputs)
        pool = ThreadPoolExecutor(max_workers=1)
        try:
            call = injected(lambda: learned.predict(models.ranker, rows), mode, RANKER_TIMEOUT_S)
            probs = pool.submit(call).result(timeout=RANKER_TIMEOUT_S)
            br.success()
            return learned.RANKER_NAME, _learned_priorities(decisions, ids, probs), None
        except Exception as exc:  # noqa: BLE001 - includes timeout
            kind = "timeout" if isinstance(exc, FutureTimeout) else type(exc).__name__
            br.failure(kind)
            reason = f"error: {kind}"
            log.error("ranker_failed", error=repr(exc), breaker=br.state)
        finally:
            pool.shutdown(wait=False)
    log.warning("ranker_fallback", reason=reason, ranker=learned.FALLBACK_NAME, breaker=br.state)
    return learned.FALLBACK_NAME, _fallback(decisions), reason


# --------------------------------------------------------------------------- queue items


def _factors(dec: FusionDecision, roles: dict) -> list[dict]:
    out = []
    for name in ("temporal", "hydraulic", "reports"):
        o = roles[name]
        score = dec.scores.get(name)
        w = dec.weights.get(name)
        f = {"role": name, "status": o["status"], "score": score, "weight": w,
             "contribution": round(w * score, 4) if (w is not None and score is not None) else None,
             "frozen_at": o.get("details", {}).get("frozen_at"), "note": o.get("note")}
        raw = dec.raw_scores.get(name)
        if raw is not None and score is not None and abs(raw - score) > 1e-9:
            f["note"] = f"score adjusted {raw:.2f} -> {score:.2f} by fusion rule" + (f"; {f['note']}" if f["note"] else "")
        out.append(f)
    imp = roles["impact"]
    out.append({"role": "impact", "status": imp["status"],
                "multiplier": imp.get("details", {}).get("multiplier") if imp["status"] != "down" else None,
                "note": imp.get("note")})
    return out


def _evidence(roles: dict) -> list[dict]:
    seen, out = set(), []
    for name in ("temporal", "reports", "hydraulic", "impact"):
        for e in roles[name].get("evidence", []):
            if e["id"] not in seen:
                seen.add(e["id"])
                out.append(e)
    return out


def _impact(roles: dict, population: int | None) -> dict:
    d = roles["impact"].get("details", {}) if roles["impact"]["status"] != "down" else {}
    band = d.get("loss_band_kl_day")
    return {"suspected_loss_band_kl_day": tuple(band) if band else None, "population": population,
            "critical_sites": [{"site_id": s["site_id"], "type": s["site_type"] if s["site_type"] in SITE_TYPES
                                else "other", "distance_m": s["distance_m"], "name": s["name"]}
                               for s in d.get("sites", [])]}


def _build_items(decisions, priorities, outputs, bundle, crew) -> list[dict]:
    order = sorted(decisions, key=lambda d: (-priorities[d][0], -decisions[d].evidence_score, d))
    by_crew: dict[str, list[str]] = {}
    for d in order:
        cid = crew.get(d, {}).get("crew_id")
        if cid:
            by_crew.setdefault(cid, []).append(d)
    items = []
    for rank, d in enumerate(order, start=1):
        dec, roles = decisions[d], outputs[d]
        rec = crew.get(d, {})
        text = dec.next_text
        if dec.next_action in ACTION_CREW and rec.get("status") != "recommended":
            text += f" ({rec.get('label', 'Queued - no suitable crew on shift')})"
        human = list(dec.human_decides)
        cid = rec.get("crew_id")
        others = [o for o in by_crew.get(cid, []) if o != d] if cid else []
        if others:
            human.insert(0, f"Send {cid} here or to {others[0]} first")
        items.append({
            "rank": rank, "dma_id": d, "dma_name": bundle.dmas[d]["name"], "priority_score": priorities[d][0],
            "patterns": dec.patterns,
            "confidence": {"value": dec.confidence, "band": dec.band, "drivers": dec.drivers},
            "review_required": dec.review_required, "rules_fired": dec.rules_fired,
            "factors": _factors(dec, roles), "evidence": _evidence(roles),
            "impact": _impact(roles, bundle.dmas[d]["population"]),
            "next_step": {"action": dec.next_action, "text": text, "who": dec.who,
                          "crew_recommendation": cid if rec.get("status") == "recommended" else None},
            "disagreements": dec.disagreements, "alternatives_considered": dec.alternatives,
            "human_decides": human, "caveats": dec.caveats, "data_as_of": dec.data_as_of, "case": None,
        })
    return items


# --------------------------------------------------------------------------- persistence helpers


def _persist_annotations(session: Session, annotations: list[dict]) -> None:
    """O8: write R3's derived fields back to citizen_reports (original columns are untouched)."""
    by_id = {a["report_id"]: a for a in annotations}
    if not by_id:
        return
    for rep in session.scalars(select(CitizenReport).where(CitizenReport.report_id.in_(list(by_id)))):
        a = by_id[rep.report_id]
        rep.detected_language = a["detected_language"]
        rep.resolved_dma_id = a["resolved_dma_id"]
        rep.resolution_method = a["resolution_method"]
        rep.needs_review = a["needs_review"]
        rep.intent = a["intent"]
        rep.dedup_of = a["dedup_of"]
        rep.cluster_id = a["cluster_id"]


def _data_age_metrics(items: list[dict], as_of: datetime) -> None:
    for it in items:
        for source, ts in it["data_as_of"].items():
            if ts:
                DMA_DATA_AGE.labels(it["dma_id"], source).set((as_of - parse_utc(ts)).total_seconds())


def _role_status(info: dict, outputs: dict) -> dict:
    status = {}
    for name in ROLE_ORDER:
        if info[name]["status"] == "down":
            status[name] = "down"
        elif any(outputs[d][name]["status"] == "down" for d in outputs):
            status[name] = "degraded"
        else:
            status[name] = "ok"
    return status


# --------------------------------------------------------------------------- main entry points


def build_queue(bundle: DataBundle, outputs: dict, models, faults: set[str], committed: dict[str, str], *,
                global_ingest_status: str = "unknown", isolated: bool = False) -> dict:
    """Fusion -> ranker -> crew optimizer -> validated queue items -> explanations. No database access.

    Shared by the live recompute and the what-if simulator (`isolated=True`: no breaker, timeout or metrics),
    so a simulation runs exactly the same decision logic as production.
    """
    as_of = bundle.as_of
    decisions = {d: fuse(d, outputs[d], as_of=as_of, work_orders=bundle.work_orders) for d in bundle.dma_ids}
    rank = _rank_isolated if isolated else _rank
    ranker, priorities, fallback_reason = rank(decisions, outputs, models, faults)
    order = sorted(decisions, key=lambda d: (-priorities[d][0], -decisions[d].evidence_score, d))
    crew = recommend([{"dma_id": d, "priority": priorities[d][0], "next_action": decisions[d].next_action}
                      for d in order], bundle, committed=committed)
    items = _build_items(decisions, priorities, outputs, bundle, crew)
    queue = QueueResponse.model_validate({
        "snapshot_id": None, "generated_at": iso_z(utcnow().replace(microsecond=0)), "as_of": iso_z(as_of),
        "policy_version": POLICY_VERSION, "ranker": ranker, "global_ingest_status": global_ingest_status,
        "mock": False, "items": items,
    }).model_dump(mode="json")
    explanations = {}
    for it in queue["items"]:
        d = it["dma_id"]
        alert_bn, alert_bl, alert_en = templates_bn.alerts(it, decisions[d].to_dict(), outputs[d], bundle.landmarks,
                                                           as_of)
        explanations[d] = {"card_en": templates_en.card(it, ranker, POLICY_VERSION), "alert_en": alert_en,
                           "alert_bn": alert_bn, "alert_banglish": alert_bl,
                           "evidence_ids": [e["id"] for e in it["evidence"]]}
    return {"queue": queue, "explanations": explanations, "decisions": decisions, "priorities": priorities,
            "ranker": ranker, "fallback_reason": fallback_reason, "crew": crew}


def recompute(session: Session, reason: str = "manual", faults: set[str] | None = None) -> dict:
    start = time.perf_counter()
    faults = active_faults(session) if faults is None else faults
    as_of = get_as_of(session)
    models = None
    try:
        models = get_models(session)
    except Exception as exc:  # noqa: BLE001
        log.error("models_unavailable", error=repr(exc))
    run = run_roles(session, as_of, faults, models=models)
    bundle = run.pop("bundle")
    outputs = run["outputs"]
    built = build_queue(bundle, outputs, models, faults, cases.crew_commitments(session),
                        global_ingest_status=get_value(session, GLOBAL_INGEST_STATUS, "unknown"))
    queue, explanations, decisions = built["queue"], built["explanations"], built["decisions"]
    ranker, priorities, fallback_reason, crew = built["ranker"], built["priorities"], built["fallback_reason"], \
        built["crew"]
    role_status = _role_status(run["roles"], outputs)
    duration_ms = round((time.perf_counter() - start) * 1000, 2)
    payload = {
        **queue,
        "role_status": role_status, "roles": run["roles"], "ranker_fallback_reason": fallback_reason,
        "explanations": explanations,
        "fusion": {d: {**dec.to_dict(), "priority": priorities[d][0], "p_actionable": priorities[d][1]}
                   for d, dec in decisions.items()},
        "crew": crew, "unresolved_reports": run["unresolved_reports"],
        # For the map (plan 6.4): where the in-window reports are, and which incident cluster they belong to.
        "report_points": [{k: a.get(k) for k in ("report_id", "resolved_dma_id", "cluster_id", "point", "intent",
                                                 "dedup_of", "channel", "ts")}
                          for a in run["reports"] if a.get("in_window")],
        "reason": reason, "duration_ms": duration_ms,
    }
    snap = Snapshot(as_of=as_of, policy_version=POLICY_VERSION, ranker=ranker, payload=payload)
    session.add(snap)
    session.flush()
    _persist_annotations(session, run["reports"])
    reports_by_dma: dict[str, list[str]] = {}
    for a in run["reports"]:
        if a.get("resolved_dma_id"):
            reports_by_dma.setdefault(a["resolved_dma_id"], []).append(a["report_id"])
    opened = cases.auto_open(session, queue["items"], snapshot_id=snap.id, at=as_of,
                             work_orders=bundle.work_orders, reports_by_dma=reports_by_dma)
    refs = cases.case_refs(session)
    snap.payload = {**payload, "items": [{**it, "case": refs.get(it["dma_id"])} for it in payload["items"]],
                    "cases_opened": opened}
    rules_by_dma = {it["dma_id"]: it["rules_fired"] for it in queue["items"]}
    for it in queue["items"]:
        session.add(Event(kind="fusion_decision", dma_id=it["dma_id"], payload={
            "snapshot_id": snap.id, "rank": it["rank"], "priority": it["priority_score"],
            "rules_fired": it["rules_fired"], "confidence": it["confidence"]["value"],
            "band": it["confidence"]["band"], "review_required": it["review_required"],
            "next_action": it["next_step"]["action"], "policy_version": POLICY_VERSION, "ranker": ranker}))
    session.add(Event(kind="fusion_run", payload={
        "snapshot_id": snap.id, "reason": reason, "as_of": iso_z(as_of), "ranker": ranker,
        "fallback_reason": fallback_reason, "duration_ms": duration_ms, "rules": rules_by_dma, "roles": role_status}))
    old = session.scalars(select(Snapshot.id).order_by(Snapshot.id.desc()).offset(KEEP_SNAPSHOTS)).all()
    if old:
        session.execute(delete(Snapshot).where(Snapshot.id.in_(old)))
    session.commit()

    for it in queue["items"]:
        log.info("fusion_decision", dma_id=it["dma_id"], rank=it["rank"], priority=it["priority_score"],
                 rules=it["rules_fired"], band=it["confidence"]["band"], review=it["review_required"],
                 next_action=it["next_step"]["action"], snapshot_id=snap.id)
    log.info("fusion_run", snapshot_id=snap.id, reason=reason, as_of=iso_z(as_of), ranker=ranker,
             fallback_reason=fallback_reason, duration_ms=duration_ms, top=[it["dma_id"] for it in queue["items"][:3]],
             cases_opened=opened)
    FUSION_RUNS.labels("ok").inc()
    FUSION_DURATION.observe(duration_ms / 1000)
    RANKER_FALLBACK.set(1 if ranker == learned.FALLBACK_NAME else 0)
    REVIEW_REQUIRED.set(sum(1 for it in queue["items"] if it["review_required"]))
    SNAPSHOT_AGE.set(0)
    _data_age_metrics(queue["items"], as_of)
    _remember_for_read_only(session)
    return {"snapshot_id": snap.id, "as_of": iso_z(as_of), "ranker": ranker, "duration_ms": duration_ms,
            "top": [it["dma_id"] for it in queue["items"][:3]], "cases_opened": opened}


def _remember_for_read_only(session: Session) -> None:
    """Keep the queue and status as the API would serve them, for read-only mode (plan 7.6). Never raises."""
    from app import dbguard  # local imports: these API modules import this one indirectly
    from app.api.queue import _build_queue
    from app.api.system import system_status

    try:
        dbguard.remember_snapshot(_build_queue(session).model_dump(mode="json"), system_status(session))
    except Exception as exc:  # noqa: BLE001
        log.warning("remember_snapshot_failed", error=repr(exc))


def trigger_recompute(reason: str) -> dict:
    """Run a recompute in its own session; coalesce concurrent triggers. Never raises."""
    if not _lock.acquire(blocking=False):
        _pending.set()
        return {"coalesced": True, "reason": reason}
    try:
        result: dict = {}
        while True:
            _pending.clear()
            try:
                with db.new_session() as session:
                    result = recompute(session, reason)
            except Exception as exc:  # noqa: BLE001 - ingest must still succeed; the old snapshot stays served
                FUSION_RUNS.labels("error").inc()
                log.error("fusion_run_failed", reason=reason, error=repr(exc))
                return {"error": repr(exc), "reason": reason}
            if not _pending.is_set():
                _schedule_breaker_trial()
                return result
            reason = "coalesced"
    finally:
        _lock.release()


# Recomputes are event-driven, so an open breaker would otherwise wait for the next data change. Schedule one
# run for when the earliest breaker allows its half-open trial: recovery then shows without anyone acting.
_trial_timer: threading.Timer | None = None
_trial_lock = threading.Lock()


def _schedule_breaker_trial() -> None:
    global _trial_timer
    wait = next_retry_s()
    if wait is None:
        return
    with _trial_lock:
        if _trial_timer is not None and _trial_timer.is_alive():
            return
        _trial_timer = threading.Timer(wait + 0.5, trigger_recompute, args=("breaker_trial",))
        _trial_timer.daemon = True
        _trial_timer.start()
    log.info("breaker_trial_scheduled", in_s=round(wait + 0.5, 1))


def cancel_breaker_trial() -> None:
    global _trial_timer
    with _trial_lock:
        if _trial_timer is not None:
            _trial_timer.cancel()
            _trial_timer = None
