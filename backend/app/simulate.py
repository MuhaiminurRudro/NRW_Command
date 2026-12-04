"""What-if simulator: change the raw inputs of any area and see how the real engine responds.

The simulation runs the production pipeline (R1-R4 roles -> fusion rules -> learned ranker or fallback -> crew
optimizer -> explanation templates) on an in-memory copy of the current data. Nothing is written: no snapshot,
no case, no event, no breaker or metric change. A slider never sets a score directly; it changes what the
meters, sensors, work orders and citizens would have produced, and the roles reason about that data.

Each change is relative to the live data and only applies to the fields that were sent:

- Flow (R1): a leak (night flow X% above normal for the last N days; the leaked water also raises the supply,
  because it flows in day and night but is never billed), extra real demand, a billing glitch, a billing-batch
  flag, late data (the last K days have not arrived) and quality flags on the latest reading.
- Pressure (R2): the pressure-sensor state (live, late, offline or none; a simulated sensor is added where the
  area has none), one ongoing low-pressure event, and an open leak work order with its SLA.
- Citizen reports (R3): extra reports (count, share of duplicates, share from social media, complaint type,
  time span) in Bangla, Banglish and English, optionally replacing the live reports of the area.
- Impact (R4): population and one critical site next to the area.
- System: switch off any role or the learned ranker.
"""
from __future__ import annotations

import copy
import threading
import time
from dataclasses import replace
from datetime import timedelta
from typing import Literal

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.cases import service as cases
from app.clock import get_as_of
from app.explain.templates_bn import landmark_names
from app.fusion.recompute import build_queue
from app.ml.features import latest_features
from app.ml.store import get_models
from app.obs.logging import get_logger
from app.roles.data import DataBundle, load_bundle
from app.roles.hydraulic import PRESSURE_IGNORE_AFTER_H, WO_BASE
from app.roles.impact import SITE_WEIGHT
from app.roles.pipeline import run_roles_on_bundle
from app.snapshots import latest_snapshot
from app.timeutil import iso_z

log = get_logger("simulate")

SEVERITY_KPA = {"low": 140.0, "medium": 125.0, "high": 105.0}
SEVERITY_ORDER = {"none": 0, "low": 1, "medium": 2, "high": 3}
QUALITY_FLAGS = {"estimated", "stale"}
CUSUM_WINDOW_DAYS = 14  # the leak story covers the drift detector's window (app/ml/features.py CUSUM_DAYS)
ABOVE_NORMAL = 1.05
Intent = Literal["no_water", "low_pressure", "visible_leak", "dirty_water"]


class AreaChange(BaseModel):
    """Changes to one area. A field left out (None) keeps the live data."""

    model_config = ConfigDict(extra="forbid")

    # Flow (R1)
    leak_pct: float | None = Field(None, ge=-30, le=150, description="Night flow vs normal, %")
    leak_days: int | None = Field(None, ge=1, le=CUSUM_WINDOW_DAYS, description="Days the night-flow level has lasted")
    demand_pct: float | None = Field(None, ge=0, le=60, description="Extra real water use today, %")
    billing_pct: float | None = Field(None, ge=0, le=80, description="Extra billed volume today (billing glitch), %")
    billing_flag: bool | None = None
    data_delay_days: int | None = Field(None, ge=0, le=3, description="The last N days of flow data have not arrived")
    reading_flags: list[Literal["estimated", "stale"]] | None = None
    # Pressure and work orders (R2)
    sensor: Literal["live", "late", "offline", "none"] | None = None
    sensor_delay_min: int | None = Field(None, ge=5, le=1440)
    pressure_event: Literal["none", "low", "medium", "high"] | None = None
    work_order: Literal["none", "open"] | None = None
    wo_sla_hours: float | None = Field(None, ge=-48, le=168)
    wo_age_days: float | None = Field(None, ge=0, le=30)
    # Citizen reports (R3)
    reports_add: int | None = Field(None, ge=0, le=40)
    reports_duplicate_pct: float | None = Field(None, ge=0, le=90)
    reports_social_pct: float | None = Field(None, ge=0, le=100)
    reports_intent: Intent | None = None
    reports_hours: float | None = Field(None, ge=1, le=48)
    reports_replace_live: bool | None = None
    # Impact (R4)
    population: int | None = Field(None, ge=1000, le=300000)
    critical_site: Literal["none", "school", "clinic", "hospital"] | None = None


class SimulationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    changes: dict[str, AreaChange] = Field(default_factory=dict)
    switched_off: list[Literal["temporal", "hydraulic", "reports", "impact", "ranker"]] = Field(default_factory=list)


class SimulationUnavailable(RuntimeError):
    pass


# --------------------------------------------------------------------------- report texts
# Distinct phrasings per complaint type in English, Bangla and Banglish. Unique reports cycle through them, so
# the text-similarity dedup (cosine >= 0.8 within 30 min) does not merge reports that are meant to be unique.
REPORT_TEXTS: dict[str, list[str]] = {
    "no_water": [
        "No water in our taps since morning near {en}",
        "{bn} এলাকায় সকাল থেকে কলে পানি নেই",
        "{en} e kal theke pani nai, khub kosto hocche",
        "Our building near {en} has been completely dry all day",
        "{bn} এ গতকাল রাত থেকে একফোঁটা পানি আসেনি",
        "{en} e pani nai, kal theke ekdom pani ashe na",
        "WASA supply stopped at {en}, nothing coming from the line",
        "{bn} মহল্লায় পানির লাইন বন্ধ, রান্না করা যাচ্ছে না",
        "amader basay pani nei {en}, please dekhen",
        "No water at all in the lane behind {en} market",
        "{bn} পানি সরবরাহ নেই, বাচ্চারা কষ্ট পাচ্ছে",
        "kono pani pacchi na {en} er kache, shob bari dry",
    ],
    "low_pressure": [
        "Very low water pressure near {en} this evening",
        "{bn} এলাকায় পানির চাপ খুব কম",
        "{en} e pani khub ashte ashte ashe, chap kom",
        "Only a trickle from the tap at {en}, cannot fill the tank",
        "{bn} এ পানি আসছে কিন্তু চাপ একেবারে কম",
        "chap nai pani te {en} lane e, motor o tante parche na",
        "Pressure dropped badly in the line around {en}",
        "{bn} মহল্লায় উপরের তলায় পানি উঠছে না, চাপ কম",
        "pressure low {en} block, bucket bhorte ek ghonta",
        "Weak flow from the supply near {en} since afternoon",
        "{bn} এ পানির চাপ কমে গেছে, কল থেকে অল্প পানি",
        "pani ashche khub kom chape {en} er dike",
    ],
    "visible_leak": [
        "Water leaking from a burst pipe on the road near {en}",
        "{bn} রাস্তায় পাইপ ফেটে পানি বের হচ্ছে",
        "{en} e pipe futa, rastay pani pore jacche",
        "Clean water gushing out of the footpath at {en}",
        "{bn} এর মোড়ে লাইন লিক করছে, রাস্তা ভিজে গেছে",
        "leak hocche {en} main road e, onek pani noshto",
        "Big leak from the WASA main beside {en}",
        "{bn} গলিতে মাটির নিচ থেকে পানি উঠছে, লিক মনে হয়",
        "pipe theke pani beriye jacche {en} market er pashe",
        "A broken pipe is spraying water near {en} bus stop",
        "{bn} এ পাইপ ভাঙা, সারাদিন পানি পড়ছে",
        "rastar niche leak {en}, gorto te pani jomche",
    ],
    "dirty_water": [
        "Dirty brown water from the taps near {en}",
        "{bn} এলাকায় কলে ময়লা পানি আসছে",
        "{en} e pani moyla, gondho ache",
        "The supply water smells bad at {en}",
        "{bn} এ পানিতে দুর্গন্ধ, খাওয়া যাচ্ছে না",
        "{en} lane e moyla kalo pani ashche",
        "Dirty muddy water with a bad smell in {en}",
        "{bn} মহল্লায় পানি ঘোলা ও ময়লা",
        "pani te moyla bhasche {en} er basay",
        "Yellowish dirty water in the tank near {en}",
        "{bn} এ কলে ময়লা পানি, রঙ খারাপ",
        "durgondho pani {en} road, ki korbo",
    ],
}
NON_SOCIAL = ("app", "call_center")


# --------------------------------------------------------------------------- live state (cached per snapshot)

_cache_lock = threading.Lock()
_cache: dict = {}
_slots = threading.BoundedSemaphore(2)  # at most two simulations at once; the single API process stays responsive


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()


def _short(dma_id: str) -> str:
    return dma_id.removeprefix("DMA-")


def _live_state(session: Session) -> dict:
    """Pristine bundle + baseline run for the current data, cached until the next snapshot or crew change."""
    snap = latest_snapshot(session)
    if snap is None:
        raise SimulationUnavailable("no queue snapshot yet; the simulator starts from the live data")
    committed = cases.crew_commitments(session)
    # Snapshot ids restart after a reset to baseline (rows are deleted), so the creation time is part of the key.
    key = (snap.id, snap.created_at, tuple(sorted(committed.items())))
    with _cache_lock:
        if _cache.get("key") == key:
            return _cache["state"]
    as_of = get_as_of(session)
    bundle = load_bundle(session, as_of)
    try:
        models = get_models(session)
    except Exception as exc:  # noqa: BLE001 - the roles and ranker fall back exactly as in production
        log.error("models_unavailable", error=repr(exc))
        models = None
    run = run_roles_on_bundle(_copy_bundle(bundle), models, set(), isolated=True)
    built = build_queue(run["bundle"], run["outputs"], models, set(), committed, isolated=True)
    state = {"snapshot_id": snap.id, "bundle": bundle, "models": models, "committed": committed,
             "outputs": run["outputs"], "annotations": run["reports"], "baseline": built}
    state["inputs"] = {d: _area_inputs(bundle, d, run["outputs"][d]) for d in bundle.dma_ids}
    with _cache_lock:
        _cache.clear()
        _cache.update({"key": key, "state": state})
    return state


def _copy_bundle(b: DataBundle) -> DataBundle:
    return replace(b, dmas=copy.deepcopy(b.dmas), metrics=b.metrics.copy(deep=True),
                   overlays=[dict(o) for o in b.overlays], sensors=[dict(s) for s in b.sensors],
                   pressure_events=[dict(p) for p in b.pressure_events], work_orders=[dict(w) for w in b.work_orders],
                   reports=[dict(r) for r in b.reports], sites=[dict(s) for s in b.sites], crews=list(b.crews),
                   landmarks=list(b.landmarks))


def _dates(df: pd.DataFrame) -> list[pd.Timestamp]:
    return sorted(df["ts"].dt.normalize().unique())


def _leak_days_live(df: pd.DataFrame, med_nf: float) -> int:
    """How many of the latest days had night flow above normal (the live value of the leak-days slider)."""
    days = 0
    daily = df[(df["ts"].dt.hour == 0) & (df["ts"].dt.minute == 0)].sort_values("ts")
    for nf in reversed(daily["nf"].tolist()):
        if nf > med_nf * ABOVE_NORMAL:
            days += 1
        else:
            break
    return days


def _area_inputs(bundle: DataBundle, dma_id: str, roles: dict) -> dict:
    """The live value behind every slider, so the page starts from what the engine sees now."""
    df = bundle.metrics_for(dma_id)
    f = latest_features(df) if not df.empty else None
    t, imp, rep = roles["temporal"], roles["impact"], roles["reports"]
    sensors = [s for s in bundle.sensors if s["dma_id"] == dma_id]
    rank = {"live": 3, "stale": 2, "offline": 1}
    sensor = max(sensors, key=lambda s: rank.get(s["feed_status"], 0)) if sensors else None
    sensor_state = "none" if sensor is None else {"live": "live", "stale": "late", "offline": "offline"}.get(
        sensor["feed_status"], "live")
    delay = None
    if sensor is not None and sensor["last_live_at"] is not None and sensor_state != "live":
        delay = round((bundle.as_of - sensor["last_live_at"]).total_seconds() / 60)
    pressure = "none"
    for e in bundle.pressure_events:
        if e["dma_id"] != dma_id or e["ts_start"] > bundle.as_of:
            continue
        ended = e["ts_end"] is not None and e["ts_end"] <= bundle.as_of
        if ended and (bundle.as_of - e["ts_end"]).total_seconds() / 3600 > PRESSURE_IGNORE_AFTER_H:
            continue
        if SEVERITY_ORDER.get(e["severity"], 0) > SEVERITY_ORDER[pressure]:
            pressure = e["severity"]
    elapsed_h = max(0.0, (bundle.as_of - bundle.sla_reference).total_seconds() / 3600)
    wos = [w for w in bundle.work_orders if w["dma_id"] == dma_id and w["status"] != "closed" and w["type"] in WO_BASE]
    wo = min(wos, key=lambda w: (w["sla_hours_remaining"] is None, w["sla_hours_remaining"] or 0)) if wos else None
    rd = rep.get("details", {}) if rep["status"] != "down" else {}
    intents = rep.get("hypotheses") or {}
    sites = (imp.get("details") or {}).get("sites", []) if imp["status"] != "down" else []
    site = max((s["site_type"] for s in sites), key=lambda s: SITE_WEIGHT.get(s, 0), default="none")
    latest_flags = set(df.iloc[-1]["flags"] or []) if not df.empty else set()
    lm_bn, lm_en = landmark_names(bundle.landmarks, dma_id, None)
    return {
        "name": bundle.dmas[dma_id]["name"],
        "landmark": lm_en if lm_en != dma_id else None,
        "has_sensor": sensor is not None,
        "flow": None if f is None else {
            "leak_pct": round((f.nf_ratio - 1) * 100), "leak_days": _leak_days_live(df, f.med_nf),
            "night_flow_kl_h": round(f.nf, 1), "normal_night_flow_kl_h": round(f.med_nf, 1),
            "consumption_pct": round((f.cons_ratio - 1) * 100), "supply_pct": round((f.inflow_ratio - 1) * 100),
            "billing_flag": "billing_batch" in latest_flags,
            "reading_flags": sorted(latest_flags & QUALITY_FLAGS),
            "latest_reading": iso_z(f.target_ts.to_pydatetime()),
            "reading_age_h": round((bundle.as_of - f.target_ts.to_pydatetime()).total_seconds() / 3600),
            "pattern": (t.get("patterns") or [None])[0] if t["status"] != "down" else None,
        },
        "pressure": {"sensor": sensor_state, "sensor_id": sensor["sensor_id"] if sensor else None,
                     "sensor_delay_min": delay, "pressure_event": pressure},
        "work_order": None if wo is None else {
            "wo_id": wo["wo_id"], "type": wo["type"], "status": wo["status"],
            "sla_hours": None if wo["sla_hours_remaining"] is None else round(wo["sla_hours_remaining"] - elapsed_h),
            "age_days": round((bundle.as_of - wo["opened_at"]).total_seconds() / 86400, 1)},
        "reports": {"raw": rd.get("raw", 0), "unique": rd.get("unique", 0),
                    "social_pct": round(100 * rd.get("social_share", 0)),
                    "intent": max(intents, key=intents.get) if intents else None},
        "impact": {"population": bundle.dmas[dma_id]["population"], "critical_site": site,
                   "sites": [f"{s['site_type']} {s['distance_m']} m" for s in sites]},
    }


# --------------------------------------------------------------------------- applying changes

def _apply_flow(bundle: DataBundle, dma_id: str, ch: AreaChange, live: dict) -> None:
    m = bundle.metrics
    mine = m["dma_id"] == dma_id
    if ch.data_delay_days:
        late_dates = _dates(m[mine])[-ch.data_delay_days:]
        m = m[~(mine & m["ts"].dt.normalize().isin(late_dates))].reset_index(drop=True)
        mine = m["dma_id"] == dma_id
    df = m[mine].sort_values("ts")
    if df.empty:
        bundle.metrics = m
        return
    f = latest_features(df.reset_index(drop=True))
    dates = _dates(df)
    if f is not None and (ch.leak_pct is not None or ch.leak_days is not None):
        flow = live.get("flow") or {}
        pct = ch.leak_pct if ch.leak_pct is not None else flow.get("leak_pct", 0)
        days = ch.leak_days if ch.leak_days is not None else max(1, flow.get("leak_days") or 1)
        target = f.med_nf * (1 + pct / 100)
        story = set(dates[-CUSUM_WINDOW_DAYS:])
        leak_dates = set(dates[-days:])
        for idx in df.index:
            day = m.at[idx, "ts"].normalize()
            if day not in story:
                continue
            nf = float(m.at[idx, "nf"])
            if day in leak_dates:
                new = target
            elif nf > f.med_nf * ABOVE_NORMAL:
                new = f.med_nf  # before the simulated leak started, night flow was normal
            else:
                continue
            m.at[idx, "nf"] = round(new, 2)
            if pd.notna(m.at[idx, "inflow"]):
                m.at[idx, "inflow"] = round(float(m.at[idx, "inflow"]) + (new - nf) * 24, 1)  # leaks run all day
    latest = df.index[df["ts"].dt.normalize() == dates[-1]]
    if f is not None and ch.demand_pct:
        extra = f.med_cons * ch.demand_pct / 100  # real use: billed and supplied both rise
        for idx in latest:
            m.at[idx, "cons"] = round(float(m.at[idx, "cons"]) + extra, 1)
            if pd.notna(m.at[idx, "inflow"]):
                m.at[idx, "inflow"] = round(float(m.at[idx, "inflow"]) + extra, 1)
    if f is not None and ch.billing_pct:
        extra = f.med_cons * ch.billing_pct / 100  # billed volume only; no extra water entered the network
        for idx in latest:
            m.at[idx, "cons"] = round(float(m.at[idx, "cons"]) + extra, 1)
    if ch.billing_flag is not None or ch.reading_flags is not None:
        for idx in latest:
            flags = set(m.at[idx, "flags"] or []) - {"ok"}
            if ch.billing_flag is not None:
                flags = (flags | {"billing_batch"}) if ch.billing_flag else (flags - {"billing_batch"})
            if ch.reading_flags is not None:
                flags = (flags - QUALITY_FLAGS) | set(ch.reading_flags)
            m.at[idx, "flags"] = sorted(flags) or ["ok"]
        # Overlay flags (late corrections) also feed R1; the simulated reading flags replace them for this day.
        if ch.reading_flags is not None:
            bundle.overlays = [o for o in bundle.overlays if o["dma_id"] != dma_id]
    bundle.metrics = m


def _apply_pressure(bundle: DataBundle, dma_id: str, ch: AreaChange, live: dict) -> None:
    sid = _short(dma_id)
    pressure = live["pressure"]
    if ch.sensor is not None or ch.sensor_delay_min is not None:
        state = ch.sensor or pressure["sensor"]
        delay = ch.sensor_delay_min or pressure["sensor_delay_min"] or 240
        bundle.sensors = [s for s in bundle.sensors if s["dma_id"] != dma_id]
        if state != "none":
            bundle.sensors.append({
                "sensor_id": pressure["sensor_id"] or f"SNS-SIM-{sid}", "dma_id": dma_id,
                "feed_status": {"live": "live", "late": "stale", "offline": "offline"}[state],
                "last_live_at": None if state == "live" else bundle.as_of - timedelta(minutes=delay),
                "source": "simulated"})
    if ch.pressure_event is not None:
        bundle.pressure_events = [e for e in bundle.pressure_events if e["dma_id"] != dma_id]
        if ch.pressure_event != "none":
            sensor = next((s["sensor_id"] for s in bundle.sensors if s["dma_id"] == dma_id), None)
            bundle.pressure_events.append({
                "event_id": f"PE-SIM-{sid}", "dma_id": dma_id, "ts_start": bundle.as_of - timedelta(hours=2),
                "ts_end": None, "severity": ch.pressure_event, "pressure_kpa": SEVERITY_KPA[ch.pressure_event],
                "sensor_id": sensor})
    if ch.work_order is not None or ch.wo_sla_hours is not None or ch.wo_age_days is not None:
        wo_live = live["work_order"] or {}
        state = ch.work_order or ("open" if wo_live else "none")
        bundle.work_orders = [w for w in bundle.work_orders
                              if not (w["dma_id"] == dma_id and w["status"] != "closed" and w["type"] in WO_BASE)]
        if state == "open":
            elapsed_h = max(0.0, (bundle.as_of - bundle.sla_reference).total_seconds() / 3600)
            sla = ch.wo_sla_hours if ch.wo_sla_hours is not None else (wo_live.get("sla_hours") or 48)
            age = ch.wo_age_days if ch.wo_age_days is not None else (wo_live.get("age_days") or 2)
            bundle.work_orders.append({
                "wo_id": f"WO-SIM-{sid}", "dma_id": dma_id, "opened_at": bundle.as_of - timedelta(days=age),
                "type": "suspected_leak", "status": "open", "priority_hint": "high",
                "sla_hours_remaining": sla + elapsed_h, "assignee_role": "crew_lead_night", "closed_at": None,
                "resolution_code": None})


def _spread(n: int, k: int, first: int = 0) -> set[int]:
    """k of the slots first..n-1, spread evenly."""
    slots = n - first
    k = max(0, min(k, slots))
    return {first + (i * slots) // k for i in range(k)} if k else set()


def _apply_reports(bundle: DataBundle, dma_id: str, ch: AreaChange, live: dict, annotations: list[dict]) -> None:
    if ch.reports_replace_live:
        mine = {a["report_id"] for a in annotations if a["resolved_dma_id"] == dma_id}
        bundle.reports = [r for r in bundle.reports if r["report_id"] not in mine]
    n = ch.reports_add or 0
    if n <= 0:
        return
    rep_live = live["reports"]
    intent = ch.reports_intent or rep_live.get("intent") or "no_water"
    if intent not in REPORT_TEXTS:
        intent = "no_water"
    dup_pct = ch.reports_duplicate_pct if ch.reports_duplicate_pct is not None else 0
    social_pct = ch.reports_social_pct if ch.reports_social_pct is not None else 0
    hours = ch.reports_hours if ch.reports_hours is not None else 6
    dups = _spread(n, round(n * dup_pct / 100), first=1)  # the first report is always an original
    social = _spread(n, round(n * social_pct / 100))
    lm_bn, lm_en = landmark_names(bundle.landmarks, dma_id, None)
    landmark = lm_en if lm_en != dma_id else None
    texts = REPORT_TEXTS[intent]
    start, end = bundle.as_of - timedelta(hours=hours), bundle.as_of - timedelta(minutes=5)
    if n == 1:
        start = end
    step = (end - start) / max(1, n - 1)
    sid, unique_i, last_unique, other = _short(dma_id), 0, None, 0
    for i in range(n):
        rid = f"RPT-SIM-{sid}-{i + 1:03d}"
        if i in social:
            channel = "social"
        else:
            channel, other = NON_SOCIAL[other % 2], other + 1
        is_dup = i in dups and last_unique is not None
        if is_dup:
            text = next(r["text"] for r in bundle.reports if r["report_id"] == last_unique)
        else:
            base = texts[unique_i % len(texts)]
            text = base.format(en=landmark or bundle.dmas[dma_id]["name"], bn=lm_bn if landmark else
                               bundle.dmas[dma_id]["name"])
            if unique_i >= len(texts):
                text += f" (house {unique_i + 3}, road {unique_i % 9 + 1})"
            unique_i += 1
        lang = "bn" if any("ঀ" <= c <= "৿" for c in text) else "en"
        bundle.reports.append({
            "report_id": rid, "ts": (start + step * i).replace(microsecond=0), "channel": channel, "text": text,
            "language": lang, "landmark": landmark, "dma_id_hint": dma_id, "lat": None, "lon": None,
            "duplicate_of": last_unique if is_dup else None, "source": "simulated"})
        if not is_dup:
            last_unique = rid
    bundle.reports.sort(key=lambda r: (r["ts"], r["report_id"]))


def _apply_impact(bundle: DataBundle, dma_id: str, ch: AreaChange) -> None:
    if ch.population is not None:
        bundle.dmas[dma_id]["population"] = ch.population
    if ch.critical_site is not None:
        bundle.sites = [s for s in bundle.sites if s["dma_id"] != dma_id]
        if ch.critical_site != "none":
            d = bundle.dmas[dma_id]
            bundle.sites.append({"site_id": f"SITE-SIM-{_short(dma_id)}",
                                 "name": f"Simulated {ch.critical_site}", "site_type": ch.critical_site,
                                 "dma_id": dma_id, "lat": d["lat"] + 0.00135, "lon": d["lon"]})  # about 150 m north


def apply_changes(state: dict, req: SimulationRequest) -> DataBundle:
    bundle = _copy_bundle(state["bundle"])
    unknown = sorted(set(req.changes) - set(bundle.dmas))
    if unknown:
        raise ValueError(f"unknown area(s) {unknown}")
    for dma_id, ch in req.changes.items():
        live = state["inputs"][dma_id]
        _apply_flow(bundle, dma_id, ch, live)
        _apply_pressure(bundle, dma_id, ch, live)
        _apply_reports(bundle, dma_id, ch, live, state["annotations"])
        _apply_impact(bundle, dma_id, ch)
    return bundle


# --------------------------------------------------------------------------- entry points

def _view(built: dict, outputs: dict) -> dict:
    q = built["queue"]
    return {"ranker": built["ranker"], "fallback_reason": built["fallback_reason"], "items": q["items"],
            "explanations": {d: {k: e[k] for k in ("alert_en", "alert_bn", "alert_banglish")}
                             for d, e in built["explanations"].items()},
            "role_status": {name: sorted({outputs[d][name]["status"] for d in outputs})
                            for name in ("temporal", "hydraulic", "reports", "impact")}}


def inputs(session: Session) -> dict:
    state = _live_state(session)
    b = state["bundle"]
    return {"snapshot_id": state["snapshot_id"], "as_of": iso_z(b.as_of), "areas": state["inputs"],
            "baseline": _view(state["baseline"], state["outputs"])}


def simulate(session: Session, req: SimulationRequest) -> dict:
    if not _slots.acquire(timeout=10):
        raise SimulationUnavailable("the simulator is busy; try again in a moment")
    try:
        start = time.perf_counter()
        state = _live_state(session)
        bundle = apply_changes(state, req)
        faults = set(req.switched_off)
        run = run_roles_on_bundle(bundle, state["models"], faults, isolated=True)
        built = build_queue(run["bundle"], run["outputs"], state["models"], faults, state["committed"], isolated=True)
        out = {"snapshot_id": state["snapshot_id"], "as_of": iso_z(bundle.as_of),
               "baseline": _view(state["baseline"], state["outputs"]), "simulated": _view(built, run["outputs"]),
               "duration_ms": round((time.perf_counter() - start) * 1000, 1)}
        log.info("simulation", areas=sorted(req.changes), switched_off=sorted(faults),
                 duration_ms=out["duration_ms"], top=[it["dma_id"] for it in built["queue"]["items"][:3]])
        return out
    finally:
        _slots.release()
