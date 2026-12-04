"""Phase 6 backend support: runtime faults (plan 7.1), DMA detail (6.3) and map data (6.4)."""
from __future__ import annotations

import pytest


@pytest.fixture
def api(seeded_client, models_cached):
    assert seeded_client.post("/api/recompute").status_code == 200
    return seeded_client


def items(api):
    return {it["dma_id"]: it for it in api.get("/api/queue").json()["items"]}


# --------------------------------------------------------------------------- runtime faults


def test_runtime_faults_switch_roles_and_ranker(api):
    assert api.get("/api/admin/faults").json() == {
        "active": [], "env": [], "runtime": [], "switchable": ["temporal", "hydraulic", "reports", "impact", "ranker"],
        "modes": ["down", "error", "slow"],
        "by_component": {"temporal": None, "hydraulic": None, "reports": None, "impact": None, "ranker": None}}
    r = api.post("/api/admin/faults", json={"faults": ["hydraulic"]})
    assert r.status_code == 200 and r.json()["active"] == ["hydraulic"] and "snapshot_id" in r.json()["recompute"]
    gul = items(api)["DMA-GUL-014"]
    hyd = next(f for f in gul["factors"] if f["role"] == "hydraulic")
    assert hyd["status"] == "down" and "F7" in gul["rules_fired"] and gul["review_required"]
    status = api.get("/api/system/status").json()
    assert status["faults"] == ["hydraulic"] and status["roles"]["hydraulic"] == "down"

    r = api.post("/api/admin/faults", json={"faults": ["ranker", "hydraulic"]})
    assert r.json()["runtime"] == ["hydraulic", "ranker"]
    q = api.get("/api/queue").json()
    assert q["ranker"] == "fallback-mcda-1.0" and all(it["review_required"] for it in q["items"])

    assert api.post("/api/admin/faults", json={"faults": []}).json()["active"] == []
    q = api.get("/api/queue").json()
    assert q["ranker"] == "learned-hgb-1.0" and "F7" not in items(api)["DMA-GUL-014"]["rules_fired"]


def test_runtime_faults_validation_and_reset(api):
    assert api.post("/api/admin/faults", json={"faults": ["db"]}).status_code == 422  # stretch 7.6, not switchable
    assert api.post("/api/admin/faults", json={"faults": ["nope"]}).status_code == 422
    assert api.post("/api/admin/faults", json={"faults": "hydraulic"}).status_code == 422
    api.post("/api/admin/faults", json={"faults": ["reports"]})
    assert api.get("/api/admin/faults").json()["active"] == ["reports"]
    api.post("/api/admin/reset")
    assert api.get("/api/admin/faults").json()["active"] == []  # reset to baseline clears runtime switches


def test_faults_need_admin_token_when_set(api, monkeypatch):
    from app.config import get_settings

    monkeypatch.setenv("ADMIN_TOKEN", "s3cret-test-token")
    get_settings.cache_clear()
    try:
        assert api.post("/api/admin/faults", json={"faults": []}).status_code == 401
        r = api.post("/api/admin/faults", json={"faults": []}, headers={"X-Admin-Token": "s3cret-test-token"})
        assert r.status_code == 200
        assert api.get("/api/admin/faults").status_code == 200  # reading is open
    finally:
        monkeypatch.delenv("ADMIN_TOKEN")
        get_settings.cache_clear()


# --------------------------------------------------------------------------- DMA detail


def test_dma_detail_series_band_and_context(api):
    r = api.get("/api/dma/DMA-GUL-014")
    assert r.status_code == 200
    d = r.json()
    assert d["dma"]["dma_id"] == "DMA-GUL-014" and d["dma"]["geometry_generated"] is False
    s = d["series"]
    assert 28 <= len(s) <= 35 and s[-1]["ts"] == "2025-12-01T00:00:00Z"
    assert all(x["ts"].endswith("T00:00:00Z") for x in s)  # daily rows only
    b = d["baseline"]
    assert b["window_days"] == 28 and b["sigma"] == 2.0
    for k in ("night_flow", "loss"):
        assert b[k]["low"] < b[k]["median"] < b[k]["high"]
    assert s[-1]["night_flow"] > b["night_flow"]["high"]  # the uplift sits above the band
    assert [w["wo_id"] for w in d["work_orders"]] == ["WO-8831"]
    assert d["reports"] and all(r["cluster_id"] for r in d["reports"])
    assert d["sensors"] and d["sensors"][0]["dma_id"] == "DMA-GUL-014"
    assert api.get("/api/dma/DMA-XXX-000").status_code == 404


def test_dma_detail_under_scenario_c_shows_flags(api):
    api.post("/api/scenarios/c/replay")
    d = api.get("/api/dma/DMA-GUL-014").json()
    assert set(d["baseline"]["latest_flags"]) >= {"stale", "estimated"}
    assert d["sensors"][0]["feed_status"] == "stale"


# --------------------------------------------------------------------------- map


def test_map_data(api):
    m = api.get("/api/map").json()
    dmas = {d["dma_id"]: d for d in m["dmas"]}
    assert len(dmas) == 8 and all(d["geometry"]["type"] == "Polygon" for d in dmas.values())
    assert sum(d["approximate"] for d in dmas.values()) == 6  # generated polygons are labelled approximate
    assert not dmas["DMA-GUL-014"]["approximate"] and dmas["DMA-MDP-007"]["rank"] == 1
    assert dmas["DMA-GUL-014"]["priority"] > 90 and dmas["DMA-GUL-014"]["case"]["status"] == "new"
    assert m["sites"] and all(s["radius_m"] == 400 and s["lat"] for s in m["sites"])
    gul = [c for c in m["clusters"] if c["dma_id"] == "DMA-GUL-014"]
    assert gul and gul[0]["lat"] and gul[0]["unique"] >= 1


def test_map_after_report_flood(api):
    api.post("/api/scenarios/b/replay")
    m = api.get("/api/map").json()
    dhn = [c for c in m["clusters"] if c["dma_id"] == "DMA-DHN-003"]
    assert len(dhn) == 1, dhn  # 10 raw reports -> one incident
    assert dhn[0]["reports"] >= 10 and dhn[0]["unique"] <= 6
    assert {d["dma_id"]: d for d in m["dmas"]}["DMA-DHN-003"]["review_required"] is True


# --------------------------------------------------------------------------- crew board


def test_crew_board_shows_shift_status_and_held_cases(api):
    crews = {c["crew_id"]: c for c in api.get("/api/crews").json()["crews"]}
    assert len(crews) == 5
    assert crews["CREW-N1"]["status_now"] == "available" and crews["CREW-D1"]["status_now"] == "off_shift"
    assert crews["CREW-N2"]["status_now"] == "busy" and crews["CREW-N1"]["cases_held"] == []
    gul = next(c for c in api.get("/api/cases").json()["cases"] if c["dma_id"] == "DMA-GUL-014")
    r = api.post(f"/api/cases/{gul['case_id']}/transition", json={"action": "assign", "assignee": "CREW-N1"},
                 headers={"X-Actor": "Coordinator-A", "X-Actor-Role": "coordinator"})
    assert r.status_code == 200
    after = {c["crew_id"]: c for c in api.get("/api/crews").json()["crews"]}
    assert after["CREW-N1"]["cases_held"] == [gul["case_id"]] and after["CREW-D1"]["cases_held"] == []


# --------------------------------------------------------------------------- reset while the UI polls


def test_reads_during_reset_never_fail(api):
    """The UI polls every 5 s; a reset (Data page button) must not make those reads fail with 'no such table'."""
    import threading

    done = threading.Event()
    result: dict = {}

    def run_reset():
        try:
            result["status"] = api.post("/api/admin/reset").status_code
        finally:
            done.set()

    t = threading.Thread(target=run_reset)
    t.start()
    codes = []
    while not done.is_set():
        for path in ("/api/queue", "/api/cases", "/api/system/status", "/api/map"):
            codes.append(api.get(path).status_code)
    t.join()
    assert result["status"] == 200
    assert codes and all(c == 200 for c in codes), sorted(set(codes))
    assert api.get("/api/cases").json()["count"] == 4  # baseline cases re-opened after the reset
