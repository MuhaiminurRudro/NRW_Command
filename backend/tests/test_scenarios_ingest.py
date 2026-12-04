"""Phase 2: scenario replay, idempotency, reset, CLI, startup seeding (plan Step 2.5, §6.4)."""
from __future__ import annotations

import json
from datetime import datetime

from sqlalchemy import func, select

from app.clock import get_as_of
from app.ingest.scenarios import replay
from app.models import CitizenReport, DmaFlagOverlay, DmaMetric, Event, Sensor, ValidationLabel, WorkOrder
from app.state import GLOBAL_INGEST_STATUS, get_value
from app.timeutil import iso_z
from tests.conftest import DATA_DIR

DATA_TABLES = (DmaMetric, CitizenReport, WorkOrder, Sensor, DmaFlagOverlay, ValidationLabel)


def _counts(session) -> dict:
    return {m.__tablename__: session.scalar(select(func.count()).select_from(m)) for m in DATA_TABLES}


def _metric(session, dma, ts):
    return session.get(DmaMetric, {"dma_id": dma, "ts": datetime.fromisoformat(ts)})


def test_scenario_a_billing_spike(session):
    out = replay(session, "a", DATA_DIR)
    m = _metric(session, "DMA-JTR-002", "2025-12-02T00:00:00")
    assert (m.source, m.flags) == ("scenario_a", ["billing_batch"])
    assert round(m.inflow_kl - m.metered_consumption_kl, 1) == -150.0
    assert out["clock_after"] == "2025-12-02T06:00:00Z"


def test_scenario_b_report_flood(session):
    out = replay(session, "b", DATA_DIR)
    reports = session.scalars(select(CitizenReport).where(CitizenReport.source == "scenario_b")).all()
    assert len(reports) == 10
    assert {r.report_id for r in reports if r.dma_id_hint is None} == {"RPT-B-0005", "RPT-B-0007", "RPT-B-0009"}
    assert sum(1 for r in reports if r.duplicate_of == "RPT-B-0001") == 4
    assert sum(1 for r in reports if r.channel == "social") == 8
    overlay = _metric(session, "DMA-DHN-003", "2025-12-01T18:00:00")
    assert (overlay.night_flow_kl_h, overlay.source) == (12.4, "scenario_b")
    assert out["clock_after"] == "2025-12-01T18:30:00Z"


def test_scenario_c_stale_pressure_keeps_last_known_readings(session):
    before = _metric(session, "DMA-GUL-014", "2025-12-01T00:00:00")
    snapshot = (before.night_flow_kl_h, before.inflow_kl, list(before.flags), before.source)
    replay(session, "c", DATA_DIR)
    sensors = {s.dma_id: (s.feed_status, iso_z(s.last_live_at)) for s in session.scalars(select(Sensor))}
    assert sensors == {
        "DMA-GUL-014": ("stale", "2025-12-01T14:32:00Z"),
        "DMA-MDP-007": ("offline", "2025-12-01T10:05:00Z"),
        "DMA-DHN-003": ("live", "2025-12-01T18:00:00Z"),
    }
    overlays = {o.dma_id: (o.flags, iso_z(o.applies_at)) for o in session.scalars(select(DmaFlagOverlay))}
    assert overlays == {
        "DMA-GUL-014": (["stale", "estimated"], "2025-12-01T18:00:00Z"),
        "DMA-MDP-007": (["stale"], "2025-12-01T18:00:00Z"),
    }
    after = _metric(session, "DMA-GUL-014", "2025-12-01T00:00:00")
    assert (after.night_flow_kl_h, after.inflow_kl, after.flags, after.source) == snapshot  # untouched (T7)
    assert get_value(session, GLOBAL_INGEST_STATUS) == "degraded"


def test_scenario_d_combined_stress(session):
    replay(session, "d", DATA_DIR)
    d2, d3 = _metric(session, "DMA-MDP-007", "2025-12-02T00:00:00"), _metric(session, "DMA-MDP-007", "2025-12-03T00:00:00")
    assert (d2.night_flow_kl_h, d3.night_flow_kl_h, d3.metered_consumption_kl) == (24.1, 24.3, 598.0)
    assert iso_z(get_as_of(session)) == "2025-12-03T06:00:00Z"


def test_scenario_e_wo_merge_preserves_owner_and_audits(session):
    replay(session, "e", DATA_DIR)
    wo = session.get(WorkOrder, {"wo_id": "WO-8831"})
    assert (wo.status, iso_z(wo.closed_at), wo.resolution_code) == ("closed", "2025-12-01T20:15:00Z", "leak_repaired")
    assert wo.notes == "Acoustic survey confirmed joint leak; clamped."
    assert wo.assignee_role == "crew_lead_night"  # preserved
    events = session.scalars(select(Event).where(Event.kind == "wo_update")).all()
    assert len(events) == 1
    assert events[0].payload["changes"]["status"] == ["open", "closed"]
    assert events[0].payload["preserved"] == {"assignee_role": "crew_lead_night"}
    norm = _metric(session, "DMA-GUL-014", "2025-12-02T00:00:00")
    assert (norm.night_flow_kl_h, norm.inflow_kl - norm.metered_consumption_kl) == (18.9, 38.0)
    # replaying again changes nothing and logs no second wo_update
    out = replay(session, "e", DATA_DIR)
    assert out["batches"][0]["warnings"][0]["code"] == "no_change"
    assert session.scalar(select(func.count()).select_from(Event).where(Event.kind == "wo_update")) == 1


def test_holdout_fill_rule(session):
    replay(session, "holdout", DATA_DIR)
    brd = _metric(session, "DMA-BRD-005", "2025-12-02T00:00:00")
    utt = _metric(session, "DMA-UTT-011", "2025-12-02T00:00:00")
    assert (brd.metered_consumption_kl, brd.inflow_kl, brd.night_flow_kl_h, brd.flags) == (378.0, 536.8, 14.2, ["estimated"])
    assert (utt.metered_consumption_kl, utt.inflow_kl, utt.night_flow_kl_h) == (398.0, 402.6, 11.1)
    labels = {l.entity_key: l.label for l in session.scalars(select(ValidationLabel).where(ValidationLabel.source == "holdout"))}
    assert labels == {"DMA-BRD-005|2025-12-02T00:00:00Z": "physical_leak_onset", "DMA-UTT-011|2025-12-02T00:00:00Z": "ok"}


def test_every_replay_is_idempotent(session):
    for sid in ("a", "b", "c", "d", "e", "holdout"):
        replay(session, sid, DATA_DIR)
        once = _counts(session)
        out = replay(session, sid, DATA_DIR)
        assert _counts(session) == once, sid
        assert all(b["rejected"] == 0 for b in out["batches"]), sid


def test_b_then_c_compose_and_clock_only_moves_forward(session):
    replay(session, "a", DATA_DIR)  # clock -> 2 Dec 06:00
    out = replay(session, "b", DATA_DIR)  # wants 1 Dec 18:30 -> ignored
    assert out["clock_after"] == "2025-12-02T06:00:00Z"
    replay(session, "c", DATA_DIR)
    assert session.scalar(select(func.count()).select_from(CitizenReport).where(CitizenReport.source == "scenario_b")) == 10
    assert session.get(Sensor, {"sensor_id": "SNS-GUL-14A"}).feed_status == "stale"


def test_reset_restores_baseline(seeded_client):
    seeded_client.post("/api/scenarios/b/replay")
    seeded_client.post("/api/scenarios/c/replay")
    assert seeded_client.get("/api/system/status").json()["scenarios_applied"] == ["b", "c"]
    r = seeded_client.post("/api/admin/reset")
    assert r.status_code == 200 and r.json()["reset"] is True
    status = seeded_client.get("/api/system/status").json()
    assert status["scenarios_applied"] == [] and status["global_ingest_status"] == "ok"
    assert status["as_of"] == "2025-12-01T18:30:00Z"
    from app import db

    with db.new_session() as s:
        assert s.scalar(select(func.count()).select_from(CitizenReport)) == 5
        assert s.get(Sensor, {"sensor_id": "SNS-GUL-14A"}).feed_status == "live"


def test_scenario_api(seeded_client):
    listed = seeded_client.get("/api/scenarios").json()
    assert [s["id"] for s in listed] == ["a", "b", "c", "d", "e", "holdout"]
    assert seeded_client.post("/api/scenarios/z/replay").status_code == 404
    body = seeded_client.post("/api/scenarios/C/replay").json()
    assert body["scenario"] == "c" and body["batches"][0]["accepted"] == 5


def test_admin_token_enforced_when_set(seeded_client, monkeypatch):
    from app.config import get_settings

    monkeypatch.setenv("ADMIN_TOKEN", "s3cret-token")
    get_settings.cache_clear()
    assert seeded_client.post("/api/admin/clock", json={"as_of": "2025-12-02T00:00:00Z"}).status_code == 401
    r = seeded_client.post("/api/admin/clock", json={"as_of": "2025-12-02T00:00:00Z"},
                           headers={"X-Admin-Token": "s3cret-token"})
    assert r.status_code == 200 and r.json()["after"] == "2025-12-02T00:00:00Z"
    r = seeded_client.post("/api/admin/clock", json={"as_of": "nope"}, headers={"X-Admin-Token": "s3cret-token"})
    assert r.status_code == 422


def test_cli_invalid_and_status(seeded_client, capsys):
    from app.cli import main

    assert main(["ingest", "invalid"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert (out["accepted"], out["rejected"]) == (0, 6)
    assert main(["scenario", "b"]) == 0
    capsys.readouterr()
    assert main(["status"]) == 0
    status = json.loads(capsys.readouterr().out)
    assert status["scenarios_applied"] == ["b"] and status["rows"]["citizen_reports"] == 15


def test_seed_on_start_runs_once(app_env, monkeypatch):
    from fastapi.testclient import TestClient

    from app.config import get_settings
    from app.main import create_app

    monkeypatch.setenv("SEED_ON_START", "true")
    get_settings.cache_clear()
    with TestClient(create_app()) as c:
        status = c.get("/api/system/status").json()
        batches_first = len(c.get("/api/ingest/batches?limit=500").json())
    assert status["global_ingest_status"] == "ok" and batches_first == 9
    with TestClient(create_app()) as c:  # restart on the same database: no reseed
        assert len(c.get("/api/ingest/batches?limit=500").json()) == batches_first
