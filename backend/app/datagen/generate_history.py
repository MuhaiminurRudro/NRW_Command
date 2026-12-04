"""Synthetic history generator (plan Step 2.4). Documented in docs/DATA_NOTE.md.

The starter pack has 1–4 days per DMA, too short for a 28-day baseline. This module generates a
labelled multi-week history *before* each DMA's first original row:

- Deterministic: numpy Generator seeded with SEED (2026). Same input -> same rows.
- Never overwrites: only dates with no existing row for that DMA are produced; every row is
  ingested with source="generated" through the normal validator.
- Anchored on each DMA's first original (clean) row: GUL/DHN/MDP on 28 Nov, the rest on 1 Dec.
- Model per day:
    consumption = anchor_consumption * weekday_factor * (1 + N(0, 1.5%))
    loss        = anchor_loss * (1 + N(0, 8%))             (anchor_loss = inflow - consumption)
    inflow      = consumption + loss
    night_flow  = anchor_night_flow * (1 + N(0, 2%)),  clamped below 0.95 * inflow / 24
  weekday_factor: Friday 1.03, Saturday 1.02 (Bangladesh weekend; assumption).
- Labelled events (ground_truth_tag -> validation_labels only, never used for ranking):
    billing batch   2025-10-31, all DMAs: metered consumption x1.30-1.40, inflow unchanged
    heat surge      2025-11-10..11, MDP-007 and MDP-019: consumption and inflow +7%, night flow flat
    leak            UTT-011 2025-11-05..11 (2-day ramp): night flow +25%, loss +60 kL/day; repaired 12 Nov
    leak            MOT-012 2025-11-18..21 (3-day ramp): night flow +30%, loss +35 kL/day; repaired 22 Nov
- Data-quality noise: about 3% of ordinary days flagged "estimated" (1% "stale|estimated").
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Dma, DmaMetric
from app.timeutil import parse_utc

GENERATOR_VERSION = "gen-1.0"
SEED = 2026
START = date(2025, 10, 24)
WEEKDAY_FACTOR = {4: 1.03, 5: 1.02}  # Friday, Saturday
SQUARE_HALF_DEG = 0.0025  # generated DMA squares are ~550 m across


@dataclass(frozen=True)
class GeneratedEvent:
    kind: str  # billing | heat | leak
    dmas: tuple[str, ...] | None  # None = all DMAs
    start: date
    end: date  # inclusive
    label: str
    ramp_days: int = 1
    nf_pct: float = 0.0
    loss_add: float = 0.0


EVENTS: tuple[GeneratedEvent, ...] = (
    GeneratedEvent("billing", None, date(2025, 10, 31), date(2025, 10, 31), "billing_batch_artifact"),
    GeneratedEvent("heat", ("DMA-MDP-007", "DMA-MDP-019"), date(2025, 11, 10), date(2025, 11, 11), "heat_demand_surge"),
    GeneratedEvent("leak", ("DMA-UTT-011",), date(2025, 11, 5), date(2025, 11, 11), "physical_leak_onset",
                   ramp_days=2, nf_pct=0.25, loss_add=60.0),
    GeneratedEvent("leak", ("DMA-MOT-012",), date(2025, 11, 18), date(2025, 11, 21), "physical_leak_onset",
                   ramp_days=3, nf_pct=0.30, loss_add=35.0),
)


def _active(event: GeneratedEvent, dma_id: str, day: date) -> bool:
    return (event.dmas is None or dma_id in event.dmas) and event.start <= day <= event.end


def generate_history(session: Session, *, seed: int = SEED, start: date = START) -> list[dict]:
    """Return CSV-style metric records (with ground_truth_tag) for the missing pre-history of every DMA."""
    rng = np.random.default_rng(seed)
    records: list[dict] = []
    for dma_id in sorted(session.scalars(select(Dma.dma_id))):
        originals = session.scalars(
            select(DmaMetric).where(DmaMetric.dma_id == dma_id, DmaMetric.source == "original").order_by(DmaMetric.ts)
        ).all()
        if not originals:
            continue
        anchor = originals[0]
        a_cons, a_nf = anchor.metered_consumption_kl, anchor.night_flow_kl_h
        a_loss = (anchor.inflow_kl or a_cons) - a_cons
        existing_days = {
            ts.date() for ts in session.scalars(select(DmaMetric.ts).where(DmaMetric.dma_id == dma_id))
        }
        day = start
        while day < anchor.ts.date():
            # Draw the same number of random values every day so output does not depend on gaps.
            n_cons, n_loss, n_nf = rng.normal(size=3)
            u_bill, u_flag = rng.random(2)
            if day not in existing_days:
                records.append(_day_record(dma_id, day, a_cons, a_loss, a_nf, n_cons, n_loss, n_nf, u_bill, u_flag))
            day += timedelta(days=1)
    return records


def _day_record(dma_id: str, day: date, a_cons: float, a_loss: float, a_nf: float,
                n_cons: float, n_loss: float, n_nf: float, u_bill: float, u_flag: float) -> dict:
    consumption = a_cons * WEEKDAY_FACTOR.get(day.weekday(), 1.0) * (1 + 0.015 * n_cons)
    loss = a_loss * (1 + 0.08 * n_loss)
    night_flow = a_nf * (1 + 0.02 * n_nf)
    metered = consumption
    flags, label = ["ok"], "ok"
    for event in EVENTS:
        if not _active(event, dma_id, day):
            continue
        label = event.label
        if event.kind == "heat":
            consumption *= 1.07
            metered = consumption
        elif event.kind == "leak":
            ramp = min(1.0, ((day - event.start).days + 1) / event.ramp_days)
            night_flow += event.nf_pct * a_nf * ramp
            loss += event.loss_add * ramp
        elif event.kind == "billing":
            metered = consumption * (1.30 + 0.10 * u_bill)  # billed volume jumps; real inflow does not
            flags = ["billing_batch"]
    inflow = consumption + loss
    night_flow = min(night_flow, 0.95 * inflow / 24)
    if label == "ok" and u_flag < 0.03:
        flags = ["stale", "estimated"] if u_flag < 0.01 else ["estimated"]
    return {
        "dma_id": dma_id,
        "ts": datetime(day.year, day.month, day.day).isoformat() + "Z",
        "metered_consumption_kl": round(metered, 1),
        "night_flow_kl_h": round(night_flow, 1),
        "inflow_kl": round(inflow, 1),
        "data_quality_flags": flags,
        "ground_truth_tag": label,
    }


def generate_geometry(session: Session) -> list[str]:
    """Approximate square polygons for DMAs without a boundary (flagged geometry_generated)."""
    filled = []
    for dma in session.scalars(select(Dma).where(Dma.geometry.is_(None))):
        lat, lon, h = dma.centroid_lat, dma.centroid_lon, SQUARE_HALF_DEG
        ring = [[lon - h, lat - h], [lon + h, lat - h], [lon + h, lat + h], [lon - h, lat + h], [lon - h, lat - h]]
        dma.geometry = {"type": "Polygon", "coordinates": [[[round(x, 5), round(y, 5)] for x, y in ring]]}
        dma.geometry_generated = True
        filled.append(dma.dma_id)
    session.commit()
    return filled


def holdout_records(session: Session, rows: list[dict]) -> list[dict]:
    """Complete the partial holdout rows (documented fill rule, plan Step 2.4).

    metered_consumption_kl = previous day's value; inflow_kl = previous inflow + (delta night flow x 24);
    data_quality_flags = estimated. ground_truth_tag is kept for validation only.
    """
    out = []
    for raw in rows:
        dma_id, ts = (raw.get("dma_id") or "").strip(), (raw.get("ts") or "").strip()
        nf = float(raw["night_flow_kl_h"])
        prev = session.scalars(
            select(DmaMetric)
            .where(DmaMetric.dma_id == dma_id, DmaMetric.ts < parse_utc(ts))
            .order_by(DmaMetric.ts.desc())
            .limit(1)
        ).first()
        if prev is None:
            out.append({"dma_id": dma_id, "ts": ts, "night_flow_kl_h": nf, "data_quality_flags": "estimated"})
            continue
        prev_inflow = prev.inflow_kl if prev.inflow_kl is not None else prev.metered_consumption_kl
        out.append({
            "dma_id": dma_id,
            "ts": ts,
            "metered_consumption_kl": prev.metered_consumption_kl,
            "night_flow_kl_h": nf,
            "inflow_kl": round(prev_inflow + (nf - prev.night_flow_kl_h) * 24, 1),
            "data_quality_flags": ["estimated"],
            "ground_truth_tag": (raw.get("ground_truth_tag") or "").strip() or None,
        })
    return out
