"""DMA detail (evidence drawer, plan 6.3), map data (plan 6.4) and the crew board. Read-only."""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cases.service import case_refs
from app.cases.state_machine import ACTIVE_CREW_STATUSES
from app.clock import get_as_of
from app.db import get_session
from app.ml.features import BASELINE_DAYS, latest_features
from app.models import Case, CitizenReport, CriticalSite, Crew, Dma
from app.readcache import get_or_build
from app.ranking.crew_optimizer import crew_status_at
from app.roles.data import load_bundle
from app.roles.temporal import _overlay_flags
from app.snapshots import latest_snapshot
from app.timeutil import iso_z

router = APIRouter(prefix="/api", tags=["dma"])
SERIES_DAYS = 35
BAND_SIGMA = 2.0


def _num(v, nd=2):
    return None if v is None or v != v else round(float(v), nd)  # NaN-safe


@router.get("/dma/{dma_id}")
def dma_detail(dma_id: str, session: Session = Depends(get_session)) -> Response:
    """Daily series with the R1 baseline band, reports, work orders, pressure events, sensors and sites.

    Built once per data change and DMA (any committed write invalidates it); an unknown DMA raises 404 and is not cached.
    """
    body = get_or_build(
        f"dma:{dma_id}",
        lambda: json.dumps(_dma_detail(dma_id, session), ensure_ascii=False, allow_nan=False,
                           separators=(",", ":")).encode(),
        "dma",
        session,
    )
    return Response(content=body, media_type="application/json")


def _dma_detail(dma_id: str, session: Session) -> dict:
    as_of = get_as_of(session)
    bundle = load_bundle(session, as_of, dma_id=dma_id)
    if dma_id not in bundle.dmas:
        raise HTTPException(404, f"unknown dma_id {dma_id}")
    df = bundle.metrics_for(dma_id)
    daily = df[(df["ts"].dt.hour == 0) & (df["ts"].dt.minute == 0)].tail(SERIES_DAYS)
    feats = latest_features(df, _overlay_flags(bundle, dma_id, df.iloc[-1]["ts"])) if not df.empty else None
    series = [{"ts": iso_z(r.ts.to_pydatetime()), "night_flow": _num(r.nf), "consumption": _num(r.cons, 1),
               "inflow": _num(r.inflow, 1), "loss": _num(r.inflow - r.cons, 1) if r.inflow == r.inflow else None,
               "flags": list(r.flags or []), "source": r.source} for r in daily.itertuples()]
    baseline = None
    if feats is not None:
        baseline = {
            "days": feats.n_baseline_days, "window_days": BASELINE_DAYS, "sigma": BAND_SIGMA,
            "night_flow": {"median": _num(feats.med_nf), "low": _num(feats.med_nf - BAND_SIGMA * feats.sig_nf),
                           "high": _num(feats.med_nf + BAND_SIGMA * feats.sig_nf)},
            "loss": {"median": _num(feats.med_loss, 1), "low": _num(feats.med_loss - BAND_SIGMA * feats.sig_loss, 1),
                     "high": _num(feats.med_loss + BAND_SIGMA * feats.sig_loss, 1)},
            "latest_flags": feats.flags,
        }
    reports = session.scalars(select(CitizenReport).where(CitizenReport.resolved_dma_id == dma_id,
                                                          CitizenReport.ts <= as_of)
                              .order_by(CitizenReport.ts.desc())).all()
    d = bundle.dmas[dma_id]
    return {
        "as_of": iso_z(as_of),
        "dma": {k: d[k] for k in ("dma_id", "name", "zone_code", "population", "geometry_generated")},
        "series": series, "baseline": baseline,
        "reports": [{"report_id": r.report_id, "ts": iso_z(r.ts), "channel": r.channel, "text": r.text,
                     "language": r.language, "detected_language": r.detected_language, "intent": r.intent,
                     "resolution_method": r.resolution_method, "dedup_of": r.dedup_of, "cluster_id": r.cluster_id,
                     "needs_review": r.needs_review, "source": r.source, "reported_intent": r.reported_intent}
                    for r in reports],
        "work_orders": [{**w, "opened_at": iso_z(w["opened_at"]),
                         "closed_at": iso_z(w["closed_at"]) if w["closed_at"] else None}
                        for w in bundle.work_orders if w["dma_id"] == dma_id],
        "pressure_events": [{**e, "ts_start": iso_z(e["ts_start"]), "ts_end": iso_z(e["ts_end"]) if e["ts_end"] else None}
                            for e in bundle.pressure_events if e["dma_id"] == dma_id],
        "sensors": [{**x, "last_live_at": iso_z(x["last_live_at"]) if x["last_live_at"] else None}
                    for x in bundle.sensors if x["dma_id"] == dma_id],
    }


@router.get("/crews")
def crews(session: Session = Depends(get_session)) -> dict:
    """Crew board at the simulated clock: shift status now and how many case jobs each crew already holds."""
    as_of = get_as_of(session)
    held: dict[str, list[str]] = {}
    for c in session.scalars(select(Case).where(Case.status.in_(ACTIVE_CREW_STATUSES))):
        if c.assignee:
            held.setdefault(c.assignee, []).append(c.case_id)
    out = []
    for c in session.scalars(select(Crew).order_by(Crew.crew_id)):
        row = {"crew_id": c.crew_id, "crew_type": c.crew_type, "shift_start": c.shift_start,
               "shift_end": c.shift_end, "status": c.status}
        out.append({"crew_id": c.crew_id, "crew_name": c.crew_name, "crew_type": c.crew_type,
                    "assignee_role": c.assignee_role, "shift": c.shift, "status_now": crew_status_at(row, as_of),
                    "max_jobs_per_shift": c.max_jobs_per_shift, "cases_held": sorted(held.get(c.crew_id, []))})
    return {"as_of": iso_z(as_of), "crews": out}


@router.get("/map")
def map_data(session: Session = Depends(get_session)) -> dict:
    """DMA polygons coloured by fused priority, critical sites, report clusters and unresolved reports."""
    snap = latest_snapshot(session)
    payload = snap.payload if snap else {}
    items = {it["dma_id"]: it for it in payload.get("items", [])}
    refs = case_refs(session)
    dmas = []
    for d in session.scalars(select(Dma).order_by(Dma.dma_id)):
        it = items.get(d.dma_id, {})
        dmas.append({
            "dma_id": d.dma_id, "name": d.name, "geometry": d.geometry, "approximate": d.geometry_generated,
            "centroid": [d.centroid_lat, d.centroid_lon], "rank": it.get("rank"), "priority": it.get("priority_score"),
            "band": (it.get("confidence") or {}).get("band"), "review_required": it.get("review_required"),
            "patterns": it.get("patterns", []), "next_action": (it.get("next_step") or {}).get("action"),
            "case": refs.get(d.dma_id),
        })
    sites = [{"site_id": s.site_id, "name": s.name, "type": s.site_type, "dma_id": s.dma_id, "lat": s.lat,
              "lon": s.lon, "radius_m": 400} for s in session.scalars(select(CriticalSite)) if s.lat is not None]
    clusters: dict[str, dict] = {}
    for rp in payload.get("report_points", []):
        if not rp.get("cluster_id"):
            continue
        c = clusters.setdefault(rp["cluster_id"], {"cluster_id": rp["cluster_id"], "dma_id": rp["resolved_dma_id"],
                                                   "reports": 0, "unique": 0, "intents": set(), "points": []})
        c["reports"] += 1
        c["unique"] += 0 if rp.get("dedup_of") else 1
        if rp.get("intent"):
            c["intents"].add(rp["intent"])
        if rp.get("point"):
            c["points"].append(rp["point"])
    centroid = {d["dma_id"]: d["centroid"] for d in dmas}
    out_clusters = []
    for c in clusters.values():
        pts = c.pop("points")
        lat, lon = ((sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)) if pts
                    else tuple(centroid.get(c["dma_id"], (None, None))))
        out_clusters.append({**c, "intents": sorted(c["intents"]), "lat": lat, "lon": lon, "located": bool(pts)})
    unresolved = [{"report_id": u.get("report_id"), "ts": u.get("ts"), "reason": u.get("review_reason"),
                   "lat": (u.get("point") or [None, None])[0], "lon": (u.get("point") or [None, None])[1]}
                  for u in payload.get("unresolved_reports", [])]
    return {"snapshot_id": snap.id if snap else None, "as_of": payload.get("as_of"), "dmas": dmas, "sites": sites,
            "clusters": sorted(out_clusters, key=lambda c: c["cluster_id"]), "unresolved_reports": unresolved}
