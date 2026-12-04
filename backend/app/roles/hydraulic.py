"""R2 Hydraulic / stress role (plan 3.2).

Inputs: pressure events (severity, recency, kPa below a nominal 150 kPa reference), work orders
(open suspected-leak age and SLA urgency), and the night-flow share of inflow scored by a small
LogisticRegression learned on the generated history (hybrid with hand-set weights).

Freshness: a `stale` feed freezes pressure inputs at `last_live_at` and decays confidence with the
delay (status degraded); an `offline` feed makes this role `down` for that DMA only.
"""
from __future__ import annotations

import math
from datetime import datetime

from app.ml.features import latest_features
from app.ml.training import ModelBundle
from app.roles.base import RoleOutput, clip, evidence, signed_pct, sla_phrase
from app.roles.data import DataBundle
from app.timeutil import dhaka_str, iso_z

ROLE = "hydraulic"
VERSION = "hydraulic-1.0"
SEVERITY = {"low": 0.3, "medium": 0.6, "high": 1.0}
NOMINAL_KPA = 150.0  # D15: no per-DMA typical pressure in the pack; documented network reference
PRESSURE_TAU_H = 24.0
PRESSURE_IGNORE_AFTER_H = 48.0
EXPECTED_FEED_MIN, FEED_TAU_MIN = 15.0, 60.0  # plan 7.4 freshness for pressure
STALE_CONF_FLOOR = 0.3  # D25: frozen last-known inputs still carry information; offline carries none
WEIGHTS = {"pressure": 0.45, "work_orders": 0.30, "learned": 0.25}
WO_BASE = {"suspected_leak": 0.5, "pressure_survey": 0.2}  # other types are not hydraulic signals
SENSOR_RANK = {"live": 3, "stale": 2, "offline": 1}


def _hours(a: datetime, b: datetime) -> float:
    return (a - b).total_seconds() / 3600


def _hhmm(ts: datetime) -> str:
    return ts.strftime("%H:%MZ")


def sensor_state(bundle: DataBundle, dma_id: str) -> dict | None:
    sensors = [s for s in bundle.sensors if s["dma_id"] == dma_id]
    if not sensors:
        return None
    return max(sensors, key=lambda s: SENSOR_RANK.get(s["feed_status"], 0))


def pressure_component(bundle: DataBundle, dma_id: str, at: datetime) -> tuple[float | None, list[dict]]:
    events = [e for e in bundle.pressure_events if e["dma_id"] == dma_id and e["ts_start"] <= at]
    best, ev = None, []
    for e in events:
        ended = e["ts_end"] is not None and e["ts_end"] <= at
        age_h = _hours(at, e["ts_end"]) if ended else 0.0  # an ongoing event is current
        if age_h > PRESSURE_IGNORE_AFTER_H:
            continue
        depth = clip((NOMINAL_KPA - e["pressure_kpa"]) / 40.0)
        value = SEVERITY.get(e["severity"], 0.3) * math.exp(-age_h / PRESSURE_TAU_H) * (0.7 + 0.3 * depth)
        best = value if best is None else max(best, value)
        when = f"{_hhmm(e['ts_start'])}-{_hhmm(e['ts_end'])} ({e['ts_end']:%d %b})" if ended else \
            f"since {_hhmm(e['ts_start'])} (ongoing)"
        ev.append(evidence(f"ev-pe-{e['event_id'].removeprefix('PE-')}", "pressure",
                           f"Pressure event {e['event_id']}: {e['severity']} severity, {e['pressure_kpa']:.0f} kPa, {when}",
                           "pressure_events", iso_z(e["ts_start"]), e["pressure_kpa"], NOMINAL_KPA))
    return best, ev


def work_order_component(bundle: DataBundle, dma_id: str) -> tuple[float, list[dict]]:
    elapsed_h = max(0.0, _hours(bundle.as_of, bundle.sla_reference))
    best, ev = 0.0, []
    for wo in bundle.work_orders:
        if wo["dma_id"] != dma_id or wo["status"] == "closed" or wo["type"] not in WO_BASE:
            continue
        age_d = _hours(bundle.as_of, wo["opened_at"]) / 24
        sla_left = None if wo["sla_hours_remaining"] is None else wo["sla_hours_remaining"] - elapsed_h
        urgency = 0.0 if sla_left is None else clip(1 - sla_left / 120)
        value = WO_BASE[wo["type"]] + 0.3 * min(age_d / 14, 1.0) + 0.2 * urgency
        best = max(best, value)
        sla_txt = "" if sla_left is None else f", {sla_phrase(sla_left)}"
        ev.append(evidence(f"ev-wo-{wo['wo_id'].removeprefix('WO-')}", "work_order",
                           f"{wo['wo_id']} ({wo['type'].replace('_', ' ')}): {wo['status'].replace('_', ' ')}, "
                           f"raised {age_d:.1f} days ago{sla_txt}",
                           "work_orders", iso_z(wo["opened_at"]), round(age_d, 2), None))
    return clip(best), ev


def assess(bundle: DataBundle, dma_id: str, models: ModelBundle | None) -> RoleOutput:
    sensor = sensor_state(bundle, dma_id)
    notes: list[str] = []
    details: dict = {"sensor": None}
    feed_ev: list[dict] = []
    at = bundle.as_of
    confidence, status = 0.85, "ok"

    if sensor is not None:
        details["sensor"] = {"sensor_id": sensor["sensor_id"], "feed_status": sensor["feed_status"],
                             "last_live_at": iso_z(sensor["last_live_at"]) if sensor["last_live_at"] else None}
        last = sensor["last_live_at"]
        if sensor["feed_status"] == "offline":
            since = f" since {_hhmm(last)} ({dhaka_str(last)[-5:]} Dhaka)" if last else ""
            out = RoleOutput.down(ROLE, dma_id, VERSION, f"Pressure feed {sensor['sensor_id']} offline{since}; "
                                                          "hydraulic role unavailable for this DMA")
            out.evidence = [evidence(f"ev-feed-{sensor['sensor_id']}", "feed",
                                     f"Pressure feed {sensor['sensor_id']} offline{since}", "pressure_feed_status",
                                     iso_z(last) if last else None)]
            out.details = details
            return out
        if sensor["feed_status"] == "stale" and last is not None:
            at = min(last, bundle.as_of)  # inputs frozen at the last live reading
            delay_min = max(0.0, (bundle.as_of - last).total_seconds() / 60)
            fresh = 1.0 if delay_min <= EXPECTED_FEED_MIN else math.exp(-(delay_min - EXPECTED_FEED_MIN) / FEED_TAU_MIN)
            confidence *= max(STALE_CONF_FLOOR, fresh)
            status = "degraded"
            caveat = (f"Pressure feed {sensor['sensor_id']} stale since {_hhmm(last)} ({dhaka_str(last)[-5:]} Dhaka); "
                      f"hydraulic inputs frozen, delay {delay_min:.0f} min")
            notes.append(caveat)
            details.update({"frozen_at": iso_z(last), "delay_min": round(delay_min, 1), "freshness": round(fresh, 4)})
            feed_ev.append(evidence(f"ev-feed-{sensor['sensor_id']}", "feed", caveat, "pressure_feed_status",
                                    iso_z(last), round(delay_min, 1), EXPECTED_FEED_MIN))
    else:
        confidence, status = 0.55, "degraded"
        notes.append("no pressure sensor in this DMA; score from work orders and flow share only")

    p_score, p_ev = pressure_component(bundle, dma_id, at) if sensor is not None else (None, [])
    if sensor is not None and p_score is None:
        p_score = 0.0  # live sensor and no recent events = no pressure stress
    wo_score, wo_ev = work_order_component(bundle, dma_id)

    feats = latest_features(bundle.metrics_for(dma_id))
    learned = None
    share_ev: list[dict] = []
    if feats is not None:
        learned = models.hydraulic_proba(feats.share_ratio - 1, feats.inflow_ratio - 1) if models else None
        if learned is None:
            learned = clip((feats.share_ratio - 1) / 0.15)
        if feats.share is not None:
            day = feats.target_ts.strftime("%Y%m%d")
            share_ev.append(evidence(
                f"ev-share-{dma_id.removeprefix('DMA-')}-{day}", "statistic",
                f"Night-flow share of daily inflow {feats.share:.2f} vs baseline {feats.med_share:.2f} "
                f"({signed_pct((feats.share_ratio - 1) * 100)})", "dma_metrics",
                feats.target_ts.strftime("%Y-%m-%dT%H:%M:%SZ"), round(feats.share, 4), round(feats.med_share, 4)))

    parts = {"pressure": p_score, "work_orders": wo_score, "learned": learned}
    used = {k: v for k, v in parts.items() if v is not None}
    total_w = sum(WEIGHTS[k] for k in used)
    value = sum(WEIGHTS[k] * v for k, v in used.items()) / total_w if total_w else 0.0
    details.update({"components": {k: (None if v is None else round(v, 4)) for k, v in parts.items()},
                    "weights": WEIGHTS})

    return RoleOutput(
        role=ROLE, dma_id=dma_id, score=round(value, 4), confidence=round(confidence, 4), status=status,
        version=VERSION, patterns=[], hypotheses={"hydraulic_stress": round(value, 4)},
        evidence=feed_ev + p_ev + wo_ev + share_ev,
        data_as_of=iso_z(at) if sensor is not None else None, note="; ".join(notes) or None, details=details,
    )


def run(bundle: DataBundle, models: ModelBundle | None) -> dict[str, RoleOutput]:
    return {dma_id: assess(bundle, dma_id, models) for dma_id in bundle.dma_ids}
