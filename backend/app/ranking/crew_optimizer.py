"""Crew recommendation under shift and capacity constraints (plan 3.4).

This only *recommends*. Assigning a crew is always a human action in the case workflow.

- Next step -> crew type (plan 7.5). Desk actions (data review, report call-back, monitor) need no
  field crew. Excavation is never auto-recommended; it needs acoustic confirmation first.
- Shifts repeat daily at the same time of day (assumption, D16). The status in crews.csv applies to the
  shift instance listed in the file; `off_shift` there only means "not on shift at load time", so other
  instances default to available.
- Capacity = max_jobs_per_shift. Value = priority - 1.5 x distance_km (crew base zone centroid ->
  DMA centroid). Solved with scipy.optimize.linear_sum_assignment on a matrix expanded per job slot.
"""
from __future__ import annotations

from datetime import datetime, timedelta

import numpy as np
from scipy.optimize import linear_sum_assignment

from app.roles.data import DataBundle
from app.roles.geo import haversine_m

ACTION_CREW = {"acoustic_survey": "acoustic_survey", "check_feed": "acoustic_survey"}  # plan 7.5
DESK_ACTIONS = {
    "data_review": "NRW analyst desk review (meter and billing data) - no field dispatch",
    "verify_reports": "Control-room call-back verification - no field crew",
    "monitor": "Monitor - no dispatch",
    "excavation_repair": "Excavation only after acoustic confirmation on the case - human decision",
}
DISTANCE_PENALTY_PER_KM = 1.5
_INFEASIBLE = -1e9


def shift_instance(crew: dict, at: datetime) -> tuple[datetime, datetime] | None:
    """The shift instance (start, end) that contains `at`, assuming the shift repeats daily."""
    start, end = crew["shift_start"], crew["shift_end"]
    duration = end - start
    for day_offset in (-1, 0):
        day = at.date() + timedelta(days=day_offset)
        s = datetime.combine(day, start.time())
        if s <= at < s + duration:
            return s, s + duration
    return None


def crew_status_at(crew: dict, at: datetime) -> str:
    inst = shift_instance(crew, at)
    if inst is None:
        return "off_shift"
    if inst[0] == crew["shift_start"] and crew["status"] not in ("off_shift", None):
        return crew["status"]
    return "available"


def _zone_points(bundle: DataBundle) -> dict[str, tuple[float, float]]:
    zones: dict[str, list[tuple[float, float]]] = {}
    for d in bundle.dmas.values():
        zones.setdefault(d["zone_code"], []).append((d["lat"], d["lon"]))
    return {z: (float(np.mean([p[0] for p in pts])), float(np.mean([p[1] for p in pts]))) for z, pts in zones.items()}


def recommend(items: list[dict], bundle: DataBundle, at: datetime | None = None,
              committed: dict[str, str] | None = None) -> dict[str, dict]:
    """items: [{dma_id, priority, next_action}] -> {dma_id: recommendation}.

    committed: {dma_id: crew_id} from cases a human already assigned (assigned / acknowledged / in progress).
    Each one holds a slot of that crew until the case closes; the DMA keeps showing its assigned crew.
    """
    at = at or bundle.as_of
    committed = committed or {}
    zones = _zone_points(bundle)
    crews = [dict(c, status_now=crew_status_at(c, at)) for c in bundle.crews]
    available = [c for c in crews if c["status_now"] == "available"]
    by_id = {c["crew_id"]: c for c in crews}
    out: dict[str, dict] = {}
    field_items = []
    for it in items:
        action = it["next_action"]
        cid = committed.get(it["dma_id"])
        if cid and cid in by_id and action in ACTION_CREW:
            c = by_id[cid]
            out[it["dma_id"]] = {"next_action": action, "crew_type": c["crew_type"], "crew_id": cid,
                                 "crew_name": c["crew_name"], "assignee_role": c["assignee_role"],
                                 "status": "recommended", "committed": True,
                                 "label": f"Assigned to {cid} on the case"}
        elif action in ACTION_CREW:
            field_items.append(it)
        else:
            out[it["dma_id"]] = {"next_action": action, "crew_type": None, "crew_id": None, "status": "no_crew",
                                 "label": DESK_ACTIONS.get(action, "No field crew needed")}

    used = {}
    for cid in committed.values():
        used[cid] = used.get(cid, 0) + 1
    slots = [c for c in available
             for _ in range(max(0, int(c["max_jobs_per_shift"] or 1) - used.get(c["crew_id"], 0)))]
    if field_items and slots:
        value = np.full((len(field_items), len(slots)), _INFEASIBLE)
        dist_km = np.zeros_like(value)
        for i, it in enumerate(field_items):
            dma = bundle.dmas[it["dma_id"]]
            for j, c in enumerate(slots):
                if c["crew_type"] != ACTION_CREW[it["next_action"]]:
                    continue
                base = zones.get(c["base_zone_code"], (dma["lat"], dma["lon"]))
                dist_km[i, j] = haversine_m(base[0], base[1], dma["lat"], dma["lon"]) / 1000
                value[i, j] = it["priority"] - DISTANCE_PENALTY_PER_KM * dist_km[i, j]
        rows, cols = linear_sum_assignment(value, maximize=True)
        for i, j in zip(rows, cols):
            if value[i, j] <= 0:
                continue
            it, c = field_items[i], slots[j]
            when = "tonight" if c["shift"] == "night" else f"({c['shift']} shift)"
            out[it["dma_id"]] = {"next_action": it["next_action"], "crew_type": c["crew_type"],
                                 "crew_id": c["crew_id"], "crew_name": c["crew_name"],
                                 "assignee_role": c["assignee_role"], "status": "recommended",
                                 "distance_km": round(float(dist_km[i, j]), 2),
                                 "label": f"Recommended for {c['crew_id']} {when}"}
    for it in field_items:
        if it["dma_id"] in out:
            continue
        crew_type = ACTION_CREW[it["next_action"]]
        has_type = any(c["crew_type"] == crew_type for c in available)
        out[it["dma_id"]] = {"next_action": it["next_action"], "crew_type": crew_type, "crew_id": None,
                             "status": "queued",
                             "label": "Queued - crew capacity full this shift" if has_type
                             else "Queued - no suitable crew on shift"}
    return out


def crew_board(bundle: DataBundle, at: datetime | None = None) -> list[dict]:
    at = at or bundle.as_of
    return [{"crew_id": c["crew_id"], "crew_type": c["crew_type"], "shift": c["shift"],
             "status_now": crew_status_at(c, at), "max_jobs_per_shift": c["max_jobs_per_shift"]} for c in bundle.crews]
