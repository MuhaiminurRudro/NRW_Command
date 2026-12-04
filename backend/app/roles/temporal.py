"""R1 Temporal / NRW anomaly role (plan 3.1).

Rules generate the pattern candidates (transparent, testable); a LogisticRegression trained on the
generated history supplies the `hypotheses` probabilities, and an IsolationForest adds an anomaly score.
If the models are unavailable the role still runs rule-only, with lower confidence.
"""
from __future__ import annotations

import math

from app.ml.features import BASELINE_DAYS, MIN_BASELINE_DAYS, Features, latest_features
from app.ml.training import ModelBundle
from app.roles.base import RoleOutput, clip, evidence, signed_pct
from app.roles.data import DataBundle
from app.timeutil import iso_z

ROLE = "temporal"
VERSION = "temporal-1.0"
BASE_CONF = 0.9
EXPECTED_AGE_H, TAU_H = 30.0, 24.0  # plan 7.4 freshness for metrics
QUALITY = {"stale": 0.7, "estimated": 0.85}  # D25
MULTI_CAUSE_CONS = 1.10  # D14: MDP's 1 Dec consumption is +7.7% after the heat days; the tag there is leak-only
RULE_TO_CLASS = {"physical_loss": "physical_loss", "multi_cause": "physical_loss", "billing_artifact": "billing_artifact",
                 "demand_surge": "demand_surge", "recovering": "normal", "normal": "normal"}


def short(dma_id: str) -> str:
    return dma_id.removeprefix("DMA-")


def classify(f: Features) -> list[str]:
    """Rule candidates. The first entry is the primary pattern."""
    billing = "billing_batch" in f.flags or (
        f.cons_ratio > 1.15 and abs(f.inflow_ratio - 1) < 0.03 and f.loss is not None and f.loss < 0
    )
    if billing:
        return ["billing_artifact"]
    physical = (f.nf_ratio > 1.10 and f.loss_z > 3) or (f.cusum["alarm_now"] and f.nf_ratio > 1.05)
    demand = f.cons_ratio > 1.05 and f.inflow_ratio > 1.05 and abs(f.nf_ratio - 1) < 0.05 and abs(f.loss_z) < 3
    if physical and f.cons_ratio > MULTI_CAUSE_CONS:
        return ["multi_cause", "physical_loss", "demand_surge"]
    if physical:
        return ["physical_loss"]
    if demand:
        return ["demand_surge"]
    if f.cusum["recent_alarm"] and f.nf_ratio < 1.05 and f.loss_z < 3:
        return ["recovering"]
    return ["normal"]


def score(f: Features, patterns: list[str], anomaly: float | None) -> float:
    s_nf = clip((f.nf_ratio - 1) / 0.30)
    s_loss = clip(f.excess_frac / 0.10)
    a = anomaly if anomaly is not None else max(s_nf, s_loss)
    if not (f.nf_ratio > 1.02 or f.excess_frac > 0.01):
        a *= 0.5  # an unusual but downward / sideways day is weaker evidence of loss
    value = 0.45 * s_nf + 0.35 * s_loss + 0.20 * a
    caps = {"billing_artifact": 0.1, "demand_surge": 0.25, "recovering": 0.2}
    return round(min(value, caps.get(patterns[0], 1.0)), 4)


def _rule_hypotheses(patterns: list[str]) -> dict[str, float]:
    primary = RULE_TO_CLASS[patterns[0]]
    rest = [c for c in ("physical_loss", "billing_artifact", "demand_surge", "normal") if c != primary]
    return {primary: 0.7, **{c: 0.1 for c in rest}}


def _evidence(dma_id: str, f: Features, patterns: list[str]) -> list[dict]:
    sid, day = short(dma_id), f.target_ts.strftime("%Y%m%d")
    obs = f.target_ts.strftime("%Y-%m-%dT%H:%M:%SZ")
    pct = (f.nf_ratio - 1) * 100
    ev = [evidence(f"ev-nf-{sid}-{day}", "metric",
                   f"Night flow {f.nf:.1f} kL/h, {signed_pct(pct)} vs {BASELINE_DAYS}-day baseline {f.med_nf:.1f}",
                   "dma_metrics", obs, round(f.nf, 2), round(f.med_nf, 2))]
    if f.loss is not None:
        ev.append(evidence(f"ev-loss-{sid}-{day}", "metric",
                           f"Apparent loss {f.loss:.0f} kL/day vs baseline ~{f.med_loss:.0f} (inflow - metered)",
                           "dma_metrics", obs, round(f.loss, 1), round(f.med_loss, 1)))
    if patterns[0] in ("billing_artifact", "demand_surge", "multi_cause"):
        ev.append(evidence(f"ev-cons-{sid}-{day}", "metric",
                           f"Metered consumption {f.cons:.0f} kL, {signed_pct((f.cons_ratio - 1) * 100)} vs baseline "
                           f"{f.med_cons:.0f}; inflow {signed_pct((f.inflow_ratio - 1) * 100, 1)}",
                           "dma_metrics", obs, round(f.cons, 1), round(f.med_cons, 1)))
    if "billing_batch" in f.flags:
        ev.append(evidence(f"ev-flag-{sid}-{day}", "data_quality",
                           "Billing-batch flag on this row: metered volume is a billing-cycle artifact, not a field reading",
                           "dma_metrics", obs))
    cs = f.cusum
    if cs["alarm_now"] or cs["recent_alarm"]:
        ev.append(evidence(f"ev-cusum-{sid}-{day}", "statistic",
                           f"Sustained night-flow shift since {cs['onset']} (CUSUM alarm since {cs['alarm_date']})",
                           "dma_metrics", obs, cs["s"], cs["h"]))
    dq = sorted(set(f.flags) & set(QUALITY))
    if dq:
        ev.append(evidence(f"ev-dq-{sid}-{day}", "data_quality",
                           f"Data-quality flags on latest reading: {', '.join(dq)}", "dma_metrics", obs))
    return ev


def _overlay_flags(bundle: DataBundle, dma_id: str, target_ts) -> list[str]:
    flags: set[str] = set()
    for ov in bundle.overlays:
        if ov["dma_id"] == dma_id and ov["applies_at"] >= target_ts.to_pydatetime():
            flags |= set(ov["flags"] or [])
    flags.discard("ok")
    return sorted(flags)


def assess(bundle: DataBundle, dma_id: str, models: ModelBundle | None) -> RoleOutput:
    df = bundle.metrics_for(dma_id)
    if df.empty:
        return RoleOutput.down(ROLE, dma_id, VERSION, "no metric rows")
    overlay = _overlay_flags(bundle, dma_id, df.iloc[-1]["ts"])
    f = latest_features(df, overlay)
    if f is None:
        return RoleOutput.down(ROLE, dma_id, VERSION, "no usable baseline days")
    patterns = classify(f)
    vector = f.vector()
    anomaly = models.anomaly_score(vector) if models else None
    proba = models.temporal_proba(vector) if models else None
    hypotheses = proba or _rule_hypotheses(patterns)

    age_h = (bundle.as_of - f.target_ts.to_pydatetime()).total_seconds() / 3600
    fresh = 1.0 if age_h <= EXPECTED_AGE_H else math.exp(-(age_h - EXPECTED_AGE_H) / TAU_H)
    quality = min([QUALITY[fl] for fl in f.flags if fl in QUALITY], default=1.0)
    history = min(1.0, f.n_baseline_days / BASELINE_DAYS)
    agree = proba is None or max(proba, key=proba.get) == RULE_TO_CLASS[patterns[0]]
    confidence = BASE_CONF * history * quality * fresh * (1.0 if agree else 0.8) * (1.0 if proba else 0.85)

    notes = []
    if quality < 1:
        notes.append(f"latest reading flagged {', '.join(fl for fl in f.flags if fl in QUALITY)}")
    if fresh < 1:
        notes.append(f"latest reading is {age_h:.0f} h old")
    if f.n_baseline_days < MIN_BASELINE_DAYS:
        notes.append(f"short history ({f.n_baseline_days} baseline days)")
    if not agree:
        notes.append("rule and learned classifier disagree")
    status = "degraded" if (quality < 1 or fresh < 1 or f.n_baseline_days < MIN_BASELINE_DAYS) else "ok"

    return RoleOutput(
        role=ROLE, dma_id=dma_id, score=score(f, patterns, anomaly), confidence=round(confidence, 4), status=status,
        version=VERSION, patterns=patterns, hypotheses=hypotheses, evidence=_evidence(dma_id, f, patterns),
        data_as_of=iso_z(f.target_ts.to_pydatetime()), note="; ".join(notes) or None,
        details={"features": f.to_dict(), "anomaly": None if anomaly is None else round(anomaly, 4),
                 "freshness": round(fresh, 4), "quality": quality, "history": round(history, 4),
                 "model_agrees": agree, "overlay_flags": overlay},
    )


def run(bundle: DataBundle, models: ModelBundle | None) -> dict[str, RoleOutput]:
    return {dma_id: assess(bundle, dma_id, models) for dma_id in bundle.dma_ids}
