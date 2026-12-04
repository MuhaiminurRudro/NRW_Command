"""Fusion rules F1–F10 and the confidence formula (plan §7.3, §7.4). Policy version: fusion-1.0.0.

Input: the four role outputs for one DMA (dicts from app.roles). Output: a FusionDecision with the
adjusted role scores, evidence score, confidence (value, band, drivers), rule IDs that fired,
patterns, next safe step, caveats, disagreements and alternatives. Ranking and crew choice happen
after this (app.ranking), and F10 (fallback ranker) is applied there.

Confidence (plan §7.4, with D21):
    conf_r      = role confidence (already includes freshness, data quality and history)
    base        = sum(w_r * conf_r) / sum(w_r over ALL of R1..R3)      (a missing role adds 0)
    agreement   = 1 - 0.5 * max(0, max(s) - min(s) - 0.3) over R1..R3 roles with a signal (score >= 0.1)
    confidence  = base * agreement, then the rule caps below; never "high" while any input is not ok.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta

from app.contracts import HIGH_MIN, band_for

WEIGHTS = {"temporal": 0.45, "hydraulic": 0.30, "reports": 0.25}
SIGNAL_MIN = 0.10  # D21: a role with no signal is silent, not disagreeing
AGREEMENT_TOLERANCE = 0.30  # D21: weaker supporting evidence is not a conflict
F1_MULT = 1.15
F2_R3_CAP = 0.50
CAP_F2, CAP_F4, CAP_F5, CAP_F7, CAP_F10 = 0.50, 0.74, 0.44, 0.74, 0.74
F3_PHYSICAL_MAX = 0.20
STALE_REVIEW_MIN = 60.0
REVIEW_BELOW = 0.60
RECOVERY_WO_DAYS = 7
ROLE_LABEL = {"temporal": "R1 temporal", "hydraulic": "R2 hydraulic", "reports": "R3 reports", "impact": "R4 impact"}

ACTION_TEXT = {
    "acoustic_survey": "Acoustic survey - verify before excavation",
    "check_feed": "Check the pressure feed, then an acoustic survey when a crew is available",
    "verify_reports": "Verify the reports first: control-room call-back and a nearby pressure logger; "
                      "field look only if a crew is idle",
    "data_review": "DMA and meter data review - no field dispatch",
    "monitor": "Monitor - no dispatch",
}
ACTION_WHO = {"acoustic_survey": "Crew lead", "check_feed": "Coordinator", "verify_reports": "Coordinator",
              "data_review": "NRW analyst", "monitor": "Analyst"}


@dataclass
class FusionDecision:
    dma_id: str
    scores: dict[str, float | None]  # adjusted R1..R3 scores used for ranking (None = unavailable)
    raw_scores: dict[str, float | None]
    weights: dict[str, float]  # renormalised weights over the available roles
    evidence_score: float
    confidence: float
    band: str
    drivers: list[str]
    rules_fired: list[str]
    review_required: bool
    patterns: list[str]
    next_action: str
    next_text: str
    who: str | None
    caveats: list[str] = field(default_factory=list)
    disagreements: list[str] = field(default_factory=list)
    alternatives: list[dict] = field(default_factory=list)
    human_decides: list[str] = field(default_factory=list)
    data_as_of: dict[str, str | None] = field(default_factory=dict)
    statuses: dict[str, str] = field(default_factory=dict)
    impact_multiplier: float = 1.0
    narrative: list[str] = field(default_factory=list)
    stale_delay_min: float | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def _fmt_delay(minutes: float) -> str:
    h, m = divmod(int(round(minutes)), 60)
    return f"{h}h{m:02d}m" if h else f"{m} min"


def _closed_wo_recently(work_orders: list[dict], dma_id: str, as_of: datetime) -> dict | None:
    for wo in work_orders:
        if wo["dma_id"] == dma_id and wo["status"] == "closed" and wo.get("closed_at") is not None \
                and as_of - timedelta(days=RECOVERY_WO_DAYS) <= wo["closed_at"] <= as_of:
            return wo
    return None


def _alternatives(t: dict | None, r: dict | None, f2: bool, f3: bool) -> list[dict]:
    """Relative plausibility of the competing explanations, from role evidence (not free text)."""
    if f2:
        phys = max(0.05, (t or {}).get("hypotheses", {}).get("physical_loss", 0.0))
        d = (r or {}).get("details", {})
        social = d.get("social_share", 0.0)
        intents = (r or {}).get("hypotheses", {})
        supply = intents.get("no_water", 0.0) + intents.get("low_pressure", 0.0)
        raw = {"report_noise": 0.2 + social, "supply_interruption": 0.2 + supply * (1 - 0.5 * social),
               "physical_loss": phys}
    elif t is not None and t.get("status") != "down" and t.get("hypotheses"):
        raw = dict(t["hypotheses"])
        if f3:
            raw["physical_loss"] = min(raw.get("physical_loss", 0.0), F3_PHYSICAL_MAX / 2)
        if r is not None and r.get("details", {}).get("raw", 0) > 0:
            raw["report_noise"] = 0.1 * (0.5 + r["details"].get("social_share", 0.0))
    else:
        return []
    total = sum(raw.values()) or 1.0
    out = [{"hypothesis": k, "p": round(v / total, 2)} for k, v in raw.items()]
    if f3:
        for a in out:
            if a["hypothesis"] == "physical_loss":
                a["p"] = min(a["p"], F3_PHYSICAL_MAX)
    return sorted(out, key=lambda a: -a["p"])[:4]


def _multi_cause_narrative(t: dict) -> list[str]:
    f = t.get("details", {}).get("features", {})
    if not f:
        return []
    cons = (f["cons_ratio"] - 1) * 100
    nf = (f["nf_ratio"] - 1) * 100
    return [f"Consumption {cons:+.0f}% vs baseline (demand, consistent with heat) and night flow {nf:+.0f}%, "
            f"apparent loss about {f['loss_delta']:+.0f} kL/day above baseline (suspected physical loss, "
            "not explained by demand); the demand share is not counted in the loss band"]


def fuse(dma_id: str, roles: dict[str, dict], *, as_of: datetime, work_orders: list[dict]) -> FusionDecision:
    t, h, r, imp = (roles.get(k) for k in ("temporal", "hydraulic", "reports", "impact"))
    statuses = {k: (roles[k]["status"] if roles.get(k) else "down") for k in ("temporal", "hydraulic", "reports",
                                                                                "impact")}
    avail = {k: roles[k] for k in WEIGHTS if roles.get(k) and roles[k]["status"] != "down"}
    raw = {k: (avail[k]["score"] if k in avail else None) for k in WEIGHTS}
    s = {k: v for k, v in raw.items() if v is not None}
    conf_r = {k: avail[k]["confidence"] for k in avail}
    fired: list[str] = []
    caveats: list[str] = []
    drivers: list[str] = []
    disagreements: list[str] = []
    review = False
    t_pat = (t or {}).get("patterns") or []
    primary = t_pat[0] if (t and t["status"] != "down" and t_pat) else None

    # F3 data artifact: the loss signal of that day does not count.
    f3 = primary == "billing_artifact"
    if f3:
        fired.append("F3")
        s["temporal"] = 0.0
        review = True
        drivers.append("possible billing data artifact")

    # F2 report-only conflict.
    f2 = s.get("reports", 0.0) >= 0.5 and s.get("temporal", 0.0) < 0.3 and s.get("hydraulic", 0.0) < 0.3
    if f2:
        fired.append("F2")
        s["reports"] = min(s["reports"], F2_R3_CAP)
        if "hydraulic" in conf_r:
            conf_r["hydraulic"] *= 0.5
        review = True
        disagreements.append(
            f"Citizen reports elevated (R3 {raw['reports']:.2f}) while flow and pressure are flat "
            f"(R1 {raw.get('temporal') or 0:.2f}, R2 {raw.get('hydraulic') or 0:.2f})")
        drivers.append("reports not supported by flow or pressure")

    # F4 stale feed or stale/estimated metric flags.
    h_details = (h or {}).get("details", {})
    stale_delay = h_details.get("delay_min") if h and h["status"] == "degraded" and h_details.get("frozen_at") else None
    t_flags = set((t or {}).get("details", {}).get("features", {}).get("flags", []))
    f4 = stale_delay is not None or bool(t_flags & {"stale", "estimated"})
    if f4:
        fired.append("F4")
        if stale_delay is not None:
            caveats.append(h["note"])
            drivers.append(f"pressure feed stale {_fmt_delay(stale_delay)}")
            if stale_delay > STALE_REVIEW_MIN:
                review = True
        if t_flags & {"stale", "estimated"}:
            flags_txt = ", ".join(sorted(t_flags & {"stale", "estimated"}))
            caveats.append(f"Latest metric reading flagged {flags_txt}; last known values from "
                           f"{(t or {}).get('data_as_of')} are shown")
            drivers.append(f"metric reading flagged {flags_txt}")
            if "stale" in t_flags:
                review = True

    # F5 offline feed (R2 down for this DMA only).
    sensor = h_details.get("sensor") or {}
    f5 = bool(h and h["status"] == "down" and sensor.get("feed_status") == "offline")
    if f5:
        fired.append("F5")
        caveats.append(f"{h['note']}; weights renormalised over the remaining roles")
        drivers.append("pressure feed offline")
        review = True

    # F6 multi-cause.
    narrative: list[str] = []
    if primary == "multi_cause":
        fired.append("F6")
        narrative = _multi_cause_narrative(t)
        caveats.extend(narrative)

    # F7 role down (other than the F5 offline-feed case).
    missing = [k for k, st in statuses.items() if st == "down" and not (k == "hydraulic" and f5)]
    if missing:
        fired.append("F7")
        review = True
        for k in missing:
            caveats.append(f"{ROLE_LABEL[k]} unavailable ({(roles.get(k) or {}).get('note') or 'down'}); "
                           "weights renormalised")
        drivers.append(f"{len(missing)} role(s) unavailable")

    # F8 recovery: linked WO closed and R1 back inside the baseline.
    closed = _closed_wo_recently(work_orders, dma_id, as_of)
    f8 = primary == "recovering" and closed is not None
    if f8:
        fired.append("F8")
        drivers.append(f"{closed['wo_id']} closed ({closed.get('resolution_code') or 'closed'})")

    # F1 agreement (only on fresh data).
    strong = [k for k in ("temporal", "hydraulic", "reports") if s.get(k, 0.0) >= 0.5]
    fresh = not f4 and not f5 and not missing and (t or {}).get("details", {}).get("freshness", 1.0) >= 1.0
    f1 = len(strong) >= 2 and fresh
    if f1:
        fired.append("F1")

    # Evidence score over the available roles.
    w_avail = {k: WEIGHTS[k] for k in s}
    total_w = sum(w_avail.values())
    weights = {k: round(w / total_w, 4) for k, w in w_avail.items()} if total_w else {}
    evidence_score = sum(WEIGHTS[k] * s[k] for k in s) / total_w if total_w else 0.0
    if f1:
        evidence_score = min(1.0, evidence_score * F1_MULT)

    # Confidence.
    base = sum(WEIGHTS[k] * conf_r.get(k, 0.0) for k in WEIGHTS) / sum(WEIGHTS.values())
    signal = [s[k] for k in s if s[k] >= SIGNAL_MIN]
    agreement = 1 - 0.5 * max(0.0, max(signal) - min(signal) - AGREEMENT_TOLERANCE) if len(signal) >= 2 else 1.0
    conf = base * agreement
    if len(signal) >= 2:
        drivers.append("roles agree" if agreement >= 0.8 else f"roles partly disagree (agreement {agreement:.2f})")
    if f2:
        conf = min(conf, CAP_F2)
    if f4:
        conf = min(conf, CAP_F4)
    if f5:
        conf = min(conf, CAP_F5)
    if missing:
        conf = min(conf * (0.8 ** len(missing)), CAP_F7)
    if any(st != "ok" for st in statuses.values()) and conf >= HIGH_MIN:
        conf = HIGH_MIN - 0.01  # never "high" while any input is degraded or down (PDF §3)
        drivers.append("an input is degraded")
    conf = round(max(0.0, min(1.0, conf)), 4)
    if conf < REVIEW_BELOW:
        review = True

    if t and t["status"] != "down" and t.get("details", {}).get("model_agrees") is False:
        disagreements.append("R1 rule pattern and learned classifier disagree")
    if primary in ("physical_loss", "multi_cause") and "hydraulic" in s and s["hydraulic"] < 0.2:
        disagreements.append("Flow suggests loss but pressure and work-order signals are weak")
    if s.get("hydraulic", 0.0) >= 0.5 and s.get("temporal", 1.0) < 0.3 and not f3:
        disagreements.append("Pressure or work-order stress without a flow anomaly")

    # Patterns.
    r_pat = (r.get("patterns") or []) if (r and r["status"] != "down") else []
    if f2:
        patterns = ["report_driven_suspicion", "report_cluster"]
    else:
        patterns = list(t_pat) if primary else ["normal"]
        if "report_cluster" in r_pat and "report_cluster" not in patterns:
            patterns.append("report_cluster")

    # Next safe step (plan §7.5).
    sensor_id = sensor.get("sensor_id")
    if f2:
        action = "verify_reports"
    elif f3:
        action = "data_review"
    elif primary in ("physical_loss", "multi_cause"):
        feed_problem = f5 or stale_delay is not None
        action = "check_feed" if (band_for(conf) == "low" and feed_problem) else "acoustic_survey"
    elif primary is None and evidence_score >= 0.5:
        action = "check_feed"
    else:
        action = "monitor"
    text = ACTION_TEXT[action]
    if action == "check_feed" and sensor_id:
        text = f"Check pressure feed {sensor_id}, then an acoustic survey when a crew is available"
    if action == "acoustic_survey" and primary == "multi_cause":
        text += "; note the demand component"
    if action == "monitor":
        text = {"recovering": "Monitor for 48 h and confirm the closure",
                "demand_surge": "Monitor - demand surge, no dispatch"}.get(primary or "", "Monitor - no action needed")
    human = []
    if action in ("acoustic_survey", "check_feed"):
        if action == "check_feed":
            human.append("Assign a crew without live pressure data (override with a note) or wait for the feed")
        human.append("Excavate only after acoustic confirmation is recorded on the case")
    elif action == "verify_reports":
        human += ["Whether a field check is needed after the call-back",
                  "Whether the reports point to a supply interruption for operations"]
    elif action == "data_review":
        human.append("Whether billing data needs correction - the system changes no bills")
    elif primary == "recovering":
        human.append("Close the case after 48 h of readings near baseline")

    data_as_of = {"metrics": (t or {}).get("data_as_of"), "pressure": (h or {}).get("data_as_of"),
                  "reports": (r or {}).get("data_as_of")}
    return FusionDecision(
        dma_id=dma_id, scores={k: (round(s[k], 4) if k in s else None) for k in WEIGHTS}, raw_scores=raw,
        weights=weights, evidence_score=round(evidence_score, 4), confidence=conf, band=band_for(conf),
        drivers=drivers, rules_fired=sorted(set(fired), key=lambda x: int(x[1:])), review_required=review,
        patterns=patterns, next_action=action, next_text=text, who=ACTION_WHO.get(action), caveats=caveats,
        disagreements=disagreements, alternatives=_alternatives(t, r, f2, f3), human_decides=human,
        data_as_of=data_as_of, statuses=statuses,
        impact_multiplier=(imp or {}).get("details", {}).get("multiplier", 1.0) if imp and imp["status"] != "down"
        else 1.0,
        narrative=narrative, stale_delay_min=stale_delay,
    )


def apply_fallback_ranker(d: FusionDecision) -> None:
    """F10: the learned ranker is unavailable -> cap confidence and require review."""
    if "F10" not in d.rules_fired:
        d.rules_fired.append("F10")
    d.confidence = round(min(d.confidence, CAP_F10), 4)
    d.band = band_for(d.confidence)
    d.review_required = True
    d.caveats.append("Fallback ranker (MCDA) in use - manual review")
    d.drivers.append("fallback ranker")


def mcda_priority(d: FusionDecision) -> float:
    """Fallback ranker (plan §7.4): 100 * evidence * impact * (0.2 if F3)."""
    return round(100 * d.evidence_score * d.impact_multiplier * (0.2 if "F3" in d.rules_fired else 1.0), 2)

