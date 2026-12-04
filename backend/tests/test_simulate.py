"""What-if simulator (app/simulate.py): the real engine on a copy of the data, nothing saved."""
from __future__ import annotations

import pytest
from sqlalchemy import func, select

DHN, GUL, JTR, MDP, BRD, MOT, UTT = ("DMA-DHN-003", "DMA-GUL-014", "DMA-JTR-002", "DMA-MDP-007", "DMA-BRD-005",
                                     "DMA-MOT-012", "DMA-UTT-011")


@pytest.fixture
def sim(seeded_client, models_cached):
    from app import simulate

    simulate.clear_cache()  # every test has its own database copy
    assert seeded_client.post("/api/recompute").status_code == 200

    def run(changes: dict | None = None, off: list[str] | None = None) -> tuple[dict, dict, dict]:
        r = seeded_client.post("/api/simulate", json={"changes": changes or {}, "switched_off": off or []})
        assert r.status_code == 200, r.text
        body = r.json()
        return body, {it["dma_id"]: it for it in body["simulated"]["items"]}, body["simulated"]["explanations"]

    run.client = seeded_client
    yield run
    simulate.clear_cache()


def _counts(client) -> dict:
    from app import db
    from app.models import Case, CaseAudit, CitizenReport, DmaMetric, Event, Snapshot

    with db.new_session() as s:
        return {m.__name__: s.scalar(select(func.count()).select_from(m))
                for m in (Snapshot, Event, Case, CaseAudit, CitizenReport, DmaMetric)}


def test_inputs_start_from_the_live_data(sim):
    body = sim.client.get("/api/simulate/inputs").json()
    live = sim.client.get("/api/queue").json()
    assert body["snapshot_id"] == live["snapshot_id"] and len(body["areas"]) == 8
    gul = body["areas"][GUL]
    assert gul["flow"]["leak_pct"] == 18 and gul["flow"]["pattern"] == "physical_loss"
    assert gul["pressure"] == {"sensor": "live", "sensor_id": "SNS-GUL-14A", "sensor_delay_min": None,
                               "pressure_event": "medium"}
    assert gul["work_order"]["wo_id"] == "WO-8831" and gul["work_order"]["sla_hours"] == 36
    assert gul["reports"]["raw"] == 3 and gul["reports"]["unique"] == 2
    assert body["areas"][UTT]["has_sensor"] is False and body["areas"][UTT]["pressure"]["sensor"] == "none"
    assert body["areas"][JTR]["impact"]["critical_site"] == "hospital"


def test_no_change_reproduces_the_live_queue_exactly(sim):
    body, items, exps = sim()
    live = sim.client.get("/api/queue").json()
    for it in live["items"]:
        s = items[it["dma_id"]]
        for key in ("rank", "priority_score", "patterns", "confidence", "review_required", "rules_fired", "next_step",
                    "factors", "evidence", "caveats"):
            assert s[key] == it[key], (it["dma_id"], key)
        exp = sim.client.get(f"/api/queue/{it['dma_id']}/explanation").json()
        assert exps[it["dma_id"]]["alert_en"] == exp["alert_en"] and exps[it["dma_id"]]["alert_bn"] == exp["alert_bn"]
    assert body["simulated"]["ranker"] == live["ranker"] == "learned-hgb-1.0"
    assert body["baseline"]["items"] == body["simulated"]["items"]


def test_simulation_writes_nothing_and_never_touches_the_live_breakers(sim):
    from app.resilience import breaker

    before = _counts(sim.client)
    status_before = sim.client.get("/api/system/status").json()
    sim({JTR: {"leak_pct": 80, "reports_add": 20}, GUL: {"sensor": "offline"}},
        off=["temporal", "hydraulic", "reports", "impact", "ranker"])
    assert _counts(sim.client) == before
    status = sim.client.get("/api/system/status").json()
    assert status["ranker"] == "learned-hgb-1.0" and status["faults"] == []
    assert {k: status["snapshot"][k] for k in ("id", "created_at")} ==         {k: status_before["snapshot"][k] for k in ("id", "created_at")}
    assert all(breaker(n).state == "closed" and breaker(n).failures == 0
               for n in ("temporal", "hydraulic", "reports", "impact", "ranker"))
    q = sim.client.get("/api/queue").json()
    assert q["items"][0]["dma_id"] == MDP and not any(i["review_required"] for i in q["items"][:2])


def test_a_leak_moves_an_area_up_and_removing_one_moves_it_down(sim):
    _, items, exps = sim({JTR: {"leak_pct": 60, "leak_days": 3}})
    jtr = items[JTR]
    assert jtr["rank"] == 1 and jtr["patterns"][0] == "physical_loss" and jtr["next_step"]["action"] == "acoustic_survey"
    assert "Night flow in Jatrabari Kadamtali (DMA-JTR-002) is 60% above normal." in exps[JTR]["alert_en"]
    assert any(e["id"].startswith("ev-band-JTR") for e in jtr["evidence"])  # a suspected-loss band appears
    assert any("Sustained night-flow shift" in e["text"] for e in jtr["evidence"])  # 3 days trip the drift detector

    _, items, _ = sim({GUL: {"leak_pct": 0}})
    assert items[GUL]["patterns"][0] == "normal" and items[GUL]["priority_score"] < 10 and items[GUL]["rank"] > 1


def test_a_one_day_spike_is_not_a_sustained_drift(sim):
    _, one, _ = sim({JTR: {"leak_pct": 8, "leak_days": 1}})
    _, many, _ = sim({JTR: {"leak_pct": 8, "leak_days": 8}})
    assert one[JTR]["patterns"][0] == "normal"
    assert many[JTR]["patterns"][0] == "physical_loss"  # +8% alone is small; the CUSUM sees it sustained


def test_billing_glitch_and_real_demand_are_told_apart(sim):
    _, items, exps = sim({BRD: {"billing_pct": 40}})
    assert items[BRD]["patterns"] == ["billing_artifact"] and "F3" in items[BRD]["rules_fired"]
    assert items[BRD]["next_step"]["action"] == "data_review" and "no field team is needed" in exps[BRD]["alert_en"]
    _, items, _ = sim({BRD: {"demand_pct": 20}})
    assert items[BRD]["patterns"] == ["demand_surge"] and items[BRD]["next_step"]["action"] == "monitor"
    _, items, _ = sim({BRD: {"billing_flag": True}})
    assert items[BRD]["patterns"] == ["billing_artifact"]


def test_viral_reports_are_discounted_and_need_verification(sim):
    _, items, exps = sim({DHN: {"reports_add": 10, "reports_duplicate_pct": 40, "reports_social_pct": 80,
                                "reports_intent": "no_water", "reports_hours": 1}})
    dhn = items[DHN]
    assert dhn["patterns"][0] == "report_driven_suspicion" and dhn["rules_fired"] == ["F2"]
    assert dhn["review_required"] and dhn["next_step"]["action"] == "verify_reports"
    rc = next(e["text"] for e in dhn["evidence"] if e["id"].startswith("ev-rc-DHN"))
    assert rc.startswith("10 reports in") and "6 unique, 4 duplicates; channels: social 8" in rc
    assert "viral discount" in next(f["note"] for f in dhn["factors"] if f["role"] == "reports")
    assert "but 4 of them repeat an earlier complaint (6 unique)" in exps[DHN]["alert_en"]
    assert dhn["rank"] > 2  # reports alone never outrank measured leaks


@pytest.mark.parametrize("intent", ["no_water", "low_pressure", "visible_leak", "dirty_water"])
def test_simulated_reports_are_read_by_the_real_nlp(sim, intent):
    from app import simulate

    body, items, exps = sim({UTT: {"reports_add": 14, "reports_intent": intent, "reports_hours": 1}})
    rc = next(e["text"] for e in items[UTT]["evidence"] if e["id"].startswith("ev-rc-UTT"))
    assert "14 reports" in rc and "14 unique, 0 duplicates" in rc  # distinct texts are not merged as duplicates
    # every generated text is classified as the requested complaint (no slider says one thing and the NLP another)
    state = simulate._cache["state"]
    bundle = simulate.apply_changes(state, simulate.SimulationRequest(
        changes={UTT: {"reports_add": 14, "reports_intent": intent, "reports_hours": 1}}))
    from app.roles import reports_nlp

    ann = [a for a in reports_nlp.annotate(bundle, state["models"]) if a["report_id"].startswith("RPT-SIM-UTT")]
    assert len(ann) == 14 and {a["intent"] for a in ann} == {intent} and {a["resolved_dma_id"] for a in ann} == {UTT}
    assert {a["detected_language"] for a in ann} >= {"bn", "en"}
    # no pressure sensor here, and every report is unique: the alert says exactly that
    assert "14 reports came in from the Uttara Sector 7 area. Flow readings are normal (this area has no pressure " \
           "sensor)" in exps[UTT]["alert_en"]


def test_pressure_sensor_states(sim):
    _, items, exps = sim({GUL: {"sensor": "offline"}})
    assert "F5" in items[GUL]["rules_fired"] and items[GUL]["next_step"]["action"] == "check_feed"
    assert "The pressure sensor is offline" in exps[GUL]["alert_en"]
    _, items, exps = sim({GUL: {"sensor": "late", "sensor_delay_min": 240}})
    assert "F4" in items[GUL]["rules_fired"] and items[GUL]["confidence"]["band"] != "high"
    assert "Data from the pressure sensor is 4 h late." in exps[GUL]["alert_en"]
    # an area without a sensor can get a simulated one, and its pressure event then counts
    _, before, _ = sim()
    _, items, _ = sim({JTR: {"sensor": "live", "pressure_event": "high"}})
    h = next(f for f in items[JTR]["factors"] if f["role"] == "hydraulic")
    h0 = next(f for f in before[JTR]["factors"] if f["role"] == "hydraulic")
    assert h["status"] == "ok" and h0["status"] == "degraded" and h["score"] > h0["score"]
    assert any(e["id"] == "ev-pe-SIM-JTR-002" for e in items[JTR]["evidence"])


def test_work_order_sla(sim):
    _, items, _ = sim({JTR: {"work_order": "open", "wo_sla_hours": -5, "wo_age_days": 10}})
    texts = [e["text"] for e in items[JTR]["evidence"]]
    assert "WO-SIM-JTR-002 (suspected leak): open, raised 10.0 days ago, SLA overdue by 5 h" in texts
    _, items, _ = sim({GUL: {"work_order": "none"}})
    assert not any(e["id"].startswith("ev-wo-") for e in items[GUL]["evidence"])


def test_late_and_flagged_flow_data(sim):
    _, items, exps = sim({MOT: {"data_delay_days": 2}})
    assert items[MOT]["review_required"] and "The latest flow reading is 66 hours old." in exps[MOT]["alert_en"]
    _, items, exps = sim({MOT: {"reading_flags": ["estimated"]}})
    assert "F4" in items[MOT]["rules_fired"] and "marked estimated" in exps[MOT]["alert_en"]


def test_switching_parts_off(sim):
    _, items, _ = sim(off=["temporal"])
    assert all("F7" in it["rules_fired"] and it["review_required"] for it in items.values())
    body, items, _ = sim(off=["ranker"])
    assert body["simulated"]["ranker"] == "fallback-mcda-1.0" and all("F10" in it["rules_fired"] for it in items.values())


def test_impact_population_and_critical_site(sim):
    _, base, _ = sim()
    _, items, _ = sim({MDP: {"critical_site": "hospital"}})
    assert items[MDP]["priority_score"] > base[MDP]["priority_score"]
    # measured from the nearest point: the area centre (150 m) or the report cluster, whichever is closer
    assert any(e["text"].startswith("Hospital Simulated hospital ") and e["id"] == "ev-site-SITE-SIM-MDP-007"
               for e in items[MDP]["evidence"]), [e["text"] for e in items[MDP]["evidence"]]
    _, items, _ = sim({GUL: {"population": 5000}})
    assert items[GUL]["priority_score"] < base[GUL]["priority_score"]


def test_bad_requests_are_rejected(sim):
    c = sim.client
    assert c.post("/api/simulate", json={"changes": {"DMA-NOPE-1": {"leak_pct": 10}}}).status_code == 422
    assert c.post("/api/simulate", json={"changes": {JTR: {"leak_pct": 500}}}).status_code == 422
    assert c.post("/api/simulate", json={"changes": {JTR: {"made_up": 1}}}).status_code == 422
    assert c.post("/api/simulate", json={"switched_off": ["database"]}).status_code == 422


def test_a_simulation_is_fast_enough_for_sliders(sim):
    body, _, _ = sim({JTR: {"leak_pct": 50}, DHN: {"reports_add": 30}, GUL: {"sensor": "late"}})
    assert body["duration_ms"] < 1500
