"""DataBundle: one read of everything the roles need, as of the simulated clock.

Roles receive this bundle instead of a database session. It deliberately has no access to
`validation_labels`, so ground truth can never leak into inference (trap T9).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import (
    CitizenReport, Crew, CriticalSite, Dma, DmaFlagOverlay, DmaMetric, Landmark, PressureEvent, Sensor, WorkOrder,
)
from app.timeutil import parse_utc

METRIC_COLUMNS = ["dma_id", "ts", "cons", "nf", "inflow", "flags", "source"]


@dataclass
class DataBundle:
    as_of: datetime
    sla_reference: datetime  # when sla_hours_remaining was measured (baseline load clock, assumption)
    dmas: dict[str, dict]
    metrics: pd.DataFrame
    overlays: list[dict]
    sensors: list[dict]
    pressure_events: list[dict]
    work_orders: list[dict]
    reports: list[dict]
    sites: list[dict]
    crews: list[dict]
    landmarks: list[dict]

    @property
    def dma_ids(self) -> list[str]:
        return sorted(self.dmas)

    def metrics_for(self, dma_id: str) -> pd.DataFrame:
        df = self.metrics[self.metrics["dma_id"] == dma_id]
        return df.sort_values("ts").reset_index(drop=True)


def _row(obj, fields: list[str]) -> dict:
    return {f: getattr(obj, f) for f in fields}


def load_bundle(session: Session, as_of: datetime, dma_id: str | None = None) -> DataBundle:
    """Everything the roles need as of `as_of`.

    With `dma_id`, only that DMA's rows are read (metrics, overlays, sensors, pressure events, work orders) and the
    city-wide lists (reports, sites, crews, landmarks) are left empty: the DMA detail endpoint needs no more, and
    reading every DMA on each drawer request made it collapse under concurrent load (GIL convoy on row fetches;
    Phase 8 load test).
    """
    one = (lambda col: col == dma_id) if dma_id else None

    def where(stmt, col):
        return stmt.where(one(col)) if one else stmt

    dmas = {
        d.dma_id: {
            "dma_id": d.dma_id, "name": d.name, "zone_code": d.zone_code, "lat": d.centroid_lat,
            "lon": d.centroid_lon, "population": d.population_est, "geometry": d.geometry,
            "geometry_generated": d.geometry_generated,
        }
        for d in session.scalars(where(select(Dma), Dma.dma_id))
    }
    # Plain column rows, not ORM objects: several times cheaper per row, and this is the largest table.
    metric_rows = [
        (r[0], r[1], r[2], r[3], r[4], list(r[5] or []), r[6])
        for r in session.execute(where(
            select(DmaMetric.dma_id, DmaMetric.ts, DmaMetric.metered_consumption_kl, DmaMetric.night_flow_kl_h,
                   DmaMetric.inflow_kl, DmaMetric.flags, DmaMetric.source).where(DmaMetric.ts <= as_of),
            DmaMetric.dma_id))
    ]
    metrics = pd.DataFrame(metric_rows, columns=METRIC_COLUMNS)
    overlays = [_row(o, ["dma_id", "applies_at", "flags", "source"])
                for o in session.scalars(where(select(DmaFlagOverlay).where(DmaFlagOverlay.applies_at <= as_of),
                                               DmaFlagOverlay.dma_id))]
    sensors = [_row(s, ["sensor_id", "dma_id", "feed_status", "last_live_at", "source"])
               for s in session.scalars(where(select(Sensor), Sensor.dma_id))]
    pressure = [_row(p, ["event_id", "dma_id", "ts_start", "ts_end", "severity", "pressure_kpa", "sensor_id"])
                for p in session.scalars(where(select(PressureEvent).where(PressureEvent.ts_start <= as_of),
                                               PressureEvent.dma_id))]
    wos = [_row(w, ["wo_id", "dma_id", "opened_at", "type", "status", "priority_hint", "sla_hours_remaining",
                    "assignee_role", "closed_at", "resolution_code"])
           for w in session.scalars(where(select(WorkOrder).where(WorkOrder.opened_at <= as_of), WorkOrder.dma_id))]
    if dma_id:
        return DataBundle(
            as_of=as_of, sla_reference=parse_utc(get_settings().as_of), dmas=dmas, metrics=metrics, overlays=overlays,
            sensors=sensors, pressure_events=pressure, work_orders=wos, reports=[], sites=[], crews=[], landmarks=[],
        )
    reports = [_row(r, ["report_id", "ts", "channel", "text", "language", "landmark", "dma_id_hint", "lat", "lon",
                        "duplicate_of", "source", "reported_intent"])
               for r in session.scalars(select(CitizenReport).where(CitizenReport.ts <= as_of).order_by(CitizenReport.ts))]
    sites = [_row(s, ["site_id", "name", "site_type", "dma_id", "lat", "lon"]) for s in session.scalars(select(CriticalSite))]
    crews = [_row(c, ["crew_id", "crew_name", "crew_type", "assignee_role", "shift", "shift_start", "shift_end",
                      "status", "base_zone_code", "max_jobs_per_shift"]) for c in session.scalars(select(Crew))]
    landmarks = [_row(lm, ["landmark_id", "landmark", "aliases", "dma_id", "lat", "lon"])
                 for lm in session.scalars(select(Landmark))]
    return DataBundle(
        as_of=as_of, sla_reference=parse_utc(get_settings().as_of), dmas=dmas, metrics=metrics, overlays=overlays,
        sensors=sensors, pressure_events=pressure, work_orders=wos, reports=reports, sites=sites, crews=crews,
        landmarks=landmarks,
    )
