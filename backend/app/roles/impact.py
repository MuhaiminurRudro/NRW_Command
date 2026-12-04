"""R4 Impact role (plan 3.4): who is affected and how much water is plausibly being lost.

- Critical sites within 400 m (haversine) of the DMA centroid or of a report-incident point,
  weighted hospital 1.0, clinic 0.8, school 0.6 (sum capped at 1).
- Population normalised by the largest DMA.
- SLA urgency from the most urgent open work order (sla measured at the baseline load clock, T16).
- Suspected-loss band (kL/day) = loss - baseline loss +/- 1.5 sigma, only for physical-loss patterns;
  artifacts and demand-only days have no band. In multi-cause cases the band is already net of demand,
  because apparent loss = inflow - metered and extra demand raises both.

multiplier = 1 + 0.30*site + 0.15*population + 0.15*sla + 0.10*clip(band_mid / 150)
"""
from __future__ import annotations

from app.roles.base import RoleOutput, clip, evidence, sla_phrase
from app.roles.data import DataBundle
from app.roles.geo import haversine_m

ROLE = "impact"
VERSION = "impact-1.0"
SITE_RADIUS_M = 400.0
SITE_WEIGHT = {"hospital": 1.0, "clinic": 0.8, "school": 0.6}
BAND_SIGMAS = 1.5
BAND_NORM_KL = 150.0
PHYSICAL = {"physical_loss", "multi_cause"}


def multiplier(site: float, pop: float, sla: float, band_mid: float | None) -> float:
    return 1 + 0.30 * site + 0.15 * pop + 0.15 * sla + 0.10 * clip((band_mid or 0.0) / BAND_NORM_KL)


def loss_band(temporal: RoleOutput | None) -> tuple[list[float] | None, float | None]:
    if temporal is None or temporal.status == "down" or not (set(temporal.patterns) & PHYSICAL):
        return None, None
    f = temporal.details.get("features", {})
    delta, sig = f.get("loss_delta"), f.get("sig_loss")
    if delta is None or sig is None:
        return None, None
    lo, hi = max(0.0, delta - BAND_SIGMAS * sig), max(0.0, delta + BAND_SIGMAS * sig)
    return [round(lo, 1), round(hi, 1)], round((lo + hi) / 2, 1)


def assess(bundle: DataBundle, dma_id: str, temporal: RoleOutput | None, reports: RoleOutput | None) -> RoleOutput:
    dma = bundle.dmas[dma_id]
    sid = dma_id.removeprefix("DMA-")
    points = [("centroid", dma["lat"], dma["lon"])]
    if reports is not None and reports.status != "down":
        for inc in reports.details.get("incidents", []):
            if inc.get("point"):
                points.append((inc["incident_id"], inc["point"][0], inc["point"][1]))

    sites, ev = [], []
    for s in bundle.sites:
        dist, ref = min((haversine_m(lat, lon, s["lat"], s["lon"]), name) for name, lat, lon in points)
        if dist <= SITE_RADIUS_M:
            sites.append({"site_id": s["site_id"], "name": s["name"], "site_type": s["site_type"],
                          "distance_m": round(dist), "from": ref})
    sites.sort(key=lambda x: x["distance_m"])
    for s in sites:
        ev.append(evidence(f"ev-site-{s['site_id']}", "critical_site",
                           f"{s['site_type'].capitalize()} {s['name']} {s['distance_m']} m from "
                           f"{'DMA centre' if s['from'] == 'centroid' else 'report cluster'}",
                           "critical_sites", None, s["distance_m"], SITE_RADIUS_M))
    site_score = clip(sum(SITE_WEIGHT.get(s["site_type"], 0.3) for s in sites))

    max_pop = max((d["population"] or 0) for d in bundle.dmas.values()) or 1
    pop = dma["population"] or 0
    pop_norm = pop / max_pop
    ev.append(evidence(f"ev-pop-{sid}", "population", f"Population ~{pop:,}", "dma_master", None, pop, max_pop))

    elapsed_h = max(0.0, (bundle.as_of - bundle.sla_reference).total_seconds() / 3600)
    sla_urgency, sla_wo = 0.0, None
    for wo in bundle.work_orders:
        if wo["dma_id"] != dma_id or wo["status"] == "closed" or wo["sla_hours_remaining"] is None:
            continue
        left = wo["sla_hours_remaining"] - elapsed_h
        urgency = clip(1 - left / 120)
        if urgency > sla_urgency:
            sla_urgency, sla_wo = urgency, (wo["wo_id"], left)
    if sla_wo:
        ev.append(evidence(f"ev-sla-{sla_wo[0].removeprefix('WO-')}", "work_order",
                           f"{sla_wo[0]} {sla_phrase(sla_wo[1])}", "work_orders", None, round(sla_wo[1], 1), 120.0))

    band, mid = loss_band(temporal)
    if band:
        ev.append(evidence(f"ev-band-{sid}", "estimate",
                           f"Suspected loss ~{band[0]:.0f}-{band[1]:.0f} kL/day (loss above baseline +/- "
                           f"{BAND_SIGMAS} sigma)", "dma_metrics", temporal.data_as_of, mid, None))
    mult = multiplier(site_score, pop_norm, sla_urgency, mid)
    notes = []
    if temporal is None or temporal.status == "down":
        notes.append("temporal role unavailable: no loss band")
    return RoleOutput(
        role=ROLE, dma_id=dma_id, score=round((mult - 1) / 0.70, 4), confidence=0.9, status="ok", version=VERSION,
        patterns=[], hypotheses={}, evidence=ev, data_as_of=None, note="; ".join(notes) or None,
        details={"multiplier": round(mult, 4), "site_score": round(site_score, 4), "sites": sites,
                 "population": pop, "population_norm": round(pop_norm, 4), "sla_urgency": round(sla_urgency, 4),
                 "loss_band_kl_day": band, "loss_band_mid": mid},
    )


def run(bundle: DataBundle, temporal: dict[str, RoleOutput], reports: dict[str, RoleOutput]) -> dict[str, RoleOutput]:
    return {d: assess(bundle, d, temporal.get(d), reports.get(d)) for d in bundle.dma_ids}
