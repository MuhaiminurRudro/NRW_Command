"""Phase 3: intelligence roles R1–R4 and the crew optimizer (plan 3.1–3.4 "Done when")."""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

import pytest

from tests.conftest import DATA_DIR

DMAS = ["DMA-BRD-005", "DMA-DHN-003", "DMA-GUL-014", "DMA-JTR-002", "DMA-MDP-007", "DMA-MDP-019", "DMA-MOT-012",
        "DMA-UTT-011"]
APP_DIR = Path(__file__).resolve().parents[1] / "app"

# Hand labels for the 15 real reports (5 samples + 10 Scenario B).
INTENT_LABELS = {
    "RPT-1001": "low_pressure", "RPT-1002": "low_pressure", "RPT-1003": "no_water", "RPT-1010": "low_pressure",
    "RPT-1020": "low_pressure", "RPT-B-0001": "no_water", "RPT-B-0002": "no_water", "RPT-B-0003": "no_water",
    "RPT-B-0004": "low_pressure", "RPT-B-0005": "no_water", "RPT-B-0006": "no_water", "RPT-B-0007": "low_pressure",
    "RPT-B-0008": "no_water", "RPT-B-0009": "other", "RPT-B-0010": "no_water",
}


def roles_at(session, models, *scenarios, faults=None):
    from app.ingest.scenarios import replay
    from app.roles.pipeline import run_roles

    for sc in scenarios:
        replay(session, sc, DATA_DIR)
    return run_roles(session, faults=faults or set(), models=models)


def out(result, dma, role):
    return result["outputs"][dma][role]


# --------------------------------------------------------------------------- milestone M3


def test_all_roles_produce_output_for_all_dmas(session, trained_models):
    result = roles_at(session, trained_models)
    assert sorted(result["outputs"]) == DMAS
    for dma, roles in result["outputs"].items():
        assert set(roles) == {"temporal", "hydraulic", "reports", "impact"}
        for name, o in roles.items():
            assert o["status"] in {"ok", "degraded", "down"}
            assert o["status"] == "down" or 0.0 <= o["score"] <= 1.0, (dma, name)
            assert 0.0 <= o["confidence"] <= 1.0
    assert all(info["status"] == "ok" for info in result["roles"].values())


# --------------------------------------------------------------------------- R1 temporal


def test_r1_baseline_gul_and_mdp_physical_rest_normal(session, trained_models):
    result = roles_at(session, trained_models)
    gul, mdp = out(result, "DMA-GUL-014", "temporal"), out(result, "DMA-MDP-007", "temporal")
    assert gul["patterns"] == ["physical_loss"]
    assert mdp["patterns"] == ["physical_loss"]  # not multi_cause on 1 Dec (D14)
    assert mdp["score"] > gul["score"] > 0.5
    cusum = gul["details"]["features"]["cusum"]
    assert cusum["onset"] in {"2025-11-29", "2025-11-30"} and cusum["alarm_date"] in {"2025-11-30", "2025-12-01"}
    for dma in set(DMAS) - {"DMA-GUL-014", "DMA-MDP-007"}:
        assert out(result, dma, "temporal")["patterns"] == ["normal"], dma
        assert out(result, dma, "temporal")["score"] < 0.2, dma


def test_r1_evidence_cites_ids_and_baseline(session, trained_models):
    gul = out(roles_at(session, trained_models), "DMA-GUL-014", "temporal")
    ev = {e["id"]: e for e in gul["evidence"]}
    assert "ev-nf-GUL-014-20251201" in ev and "ev-loss-GUL-014-20251201" in ev
    assert "+18%" in ev["ev-nf-GUL-014-20251201"]["text"]
    assert ev["ev-nf-GUL-014-20251201"]["value"] == 21.5


def _features_on(session, dma, day):
    from app.ml.features import compute_features
    from app.roles.data import load_bundle

    df = load_bundle(session, datetime(2025, 12, 31)).metrics_for(dma)
    idx = int(df.index[df["ts"] == datetime.fromisoformat(day)][0])
    return df, idx, compute_features(df, idx)


@pytest.mark.parametrize("dma,day,expected", [
    ("DMA-DHN-003", "2025-11-30", "billing_artifact"),
    ("DMA-MDP-007", "2025-11-29", "demand_surge"),
    ("DMA-MDP-007", "2025-11-30", "physical_loss"),
    ("DMA-GUL-014", "2025-11-28", "normal"),
])
def test_r1_historical_days(session, dma, day, expected):
    from app.roles.temporal import classify

    assert classify(_features_on(session, dma, day)[2])[0] == expected


def test_r1_scenario_a_billing_even_without_flag(session, trained_models):
    from app.ml.features import compute_features
    from app.roles.temporal import classify

    result = roles_at(session, trained_models, "a")
    assert out(result, "DMA-JTR-002", "temporal")["patterns"] == ["billing_artifact"]
    df, idx, _ = _features_on(session, "DMA-JTR-002", "2025-12-02")
    df.at[idx, "flags"] = ["ok"]  # remove the billing_batch flag: the physics alone must still say artifact
    assert classify(compute_features(df, idx))[0] == "billing_artifact"


def test_r1_scenario_d_multi_cause(session, trained_models):
    mdp = out(roles_at(session, trained_models, "d"), "DMA-MDP-007", "temporal")
    assert mdp["patterns"][0] == "multi_cause" and "physical_loss" in mdp["patterns"]


def test_r1_scenario_e_recovering(session, trained_models):
    gul = out(roles_at(session, trained_models, "e"), "DMA-GUL-014", "temporal")
    assert gul["patterns"] == ["recovering"]
    assert gul["score"] <= 0.2


def test_r1_holdout_brd_flagged_utt_not(session, trained_models):
    result = roles_at(session, trained_models, "holdout")
    brd, utt = out(result, "DMA-BRD-005", "temporal"), out(result, "DMA-UTT-011", "temporal")
    assert brd["patterns"] == ["physical_loss"] and brd["score"] > 0.5
    assert brd["status"] == "degraded"  # holdout rows are filled -> flagged estimated -> lower confidence
    assert utt["patterns"] == ["normal"] and utt["score"] < 0.2


def test_r1_stale_overlay_lowers_confidence(session, trained_models):
    base = out(roles_at(session, trained_models), "DMA-GUL-014", "temporal")
    stale = out(roles_at(session, trained_models, "c"), "DMA-GUL-014", "temporal")
    assert stale["status"] == "degraded" and stale["confidence"] < base["confidence"] * 0.8  # D25: stale x0.7
    assert stale["data_as_of"] == "2025-12-01T00:00:00Z"  # last known reading keeps its original timestamp


# --------------------------------------------------------------------------- R2 hydraulic


def test_r2_baseline(session, trained_models):
    result = roles_at(session, trained_models)
    for dma in ("DMA-GUL-014", "DMA-MDP-007", "DMA-DHN-003"):
        assert out(result, dma, "hydraulic")["status"] == "ok", dma
    for dma in ("DMA-BRD-005", "DMA-JTR-002", "DMA-MDP-019", "DMA-MOT-012", "DMA-UTT-011"):
        o = out(result, dma, "hydraulic")
        assert o["status"] == "degraded" and "no pressure sensor" in o["note"]
    assert out(result, "DMA-GUL-014", "hydraulic")["score"] > 0.5
    assert out(result, "DMA-DHN-003", "hydraulic")["score"] < 0.3
    ids = {e["id"] for e in out(result, "DMA-GUL-014", "hydraulic")["evidence"]}
    assert {"ev-pe-4401", "ev-wo-8831"} <= ids


def test_r2_scenario_c_stale_offline_live(session, trained_models):
    base = roles_at(session, trained_models)
    result = roles_at(session, trained_models, "c")
    gul, mdp, dhn = (out(result, d, "hydraulic") for d in ("DMA-GUL-014", "DMA-MDP-007", "DMA-DHN-003"))
    assert gul["status"] == "degraded"
    assert gul["details"]["frozen_at"] == "2025-12-01T14:32:00Z" and gul["data_as_of"] == "2025-12-01T14:32:00Z"
    assert "14:32Z" in gul["note"] and "20:32 Dhaka" in gul["note"]
    assert gul["confidence"] < out(base, "DMA-GUL-014", "hydraulic")["confidence"]
    assert mdp["status"] == "down" and mdp["score"] is None and "offline since 10:05Z" in mdp["note"]
    assert dhn["status"] == "ok" and dhn["score"] == out(base, "DMA-DHN-003", "hydraulic")["score"]
    assert result["roles"]["hydraulic"]["status"] == "ok"  # down for one DMA only, not globally


def test_r2_closed_work_order_lowers_score(session, trained_models):
    base = out(roles_at(session, trained_models), "DMA-GUL-014", "hydraulic")["score"]
    after = out(roles_at(session, trained_models, "e"), "DMA-GUL-014", "hydraulic")["score"]
    assert after < base - 0.3


# --------------------------------------------------------------------------- R3 citizen reports


def test_r3_language_labels_corrected(session, trained_models):
    reports = {r["report_id"]: r for r in roles_at(session, trained_models)["reports"]}
    assert reports["RPT-1010"]["language"] == "en" and reports["RPT-1010"]["detected_language"] == "mixed"
    assert reports["RPT-1020"]["language"] == "en" and reports["RPT-1020"]["detected_language"] == "mixed"
    assert reports["RPT-1003"]["language"] == "mixed" and reports["RPT-1003"]["detected_language"] == "bn"
    assert reports["RPT-1002"]["language_corrected"] is False


def test_r3_scenario_b_flood(session, trained_models):
    result = roles_at(session, trained_models, "b")
    dhn = out(result, "DMA-DHN-003", "reports")
    d = dhn["details"]
    assert d["raw"] == 10 and d["unique"] <= 6
    assert len(d["incidents"]) == 1
    inc = d["incidents"][0]
    assert inc["explicit_duplicates"] == 4 and inc["channels"]["social"] == 8
    assert "social 8" in dhn["evidence"][0]["text"]
    b = {r["report_id"]: r for r in result["reports"] if r["report_id"].startswith("RPT-B-")}
    gazetteer = sorted(k for k, r in b.items() if r["resolution_method"] == "gazetteer")
    assert gazetteer == ["RPT-B-0005", "RPT-B-0007", "RPT-B-0009"]
    assert b["RPT-B-0006"]["intent"] == "no_water"  # negation-aware (T19)
    assert dhn["score"] >= 0.5
    assert dhn["confidence"] < 0.6  # social-heavy flood is discounted
    # metrics and pressure stay flat in DHN: the F2 conflict setup for Phase 4
    assert out(result, "DMA-DHN-003", "temporal")["score"] < 0.3
    assert out(result, "DMA-DHN-003", "hydraulic")["score"] < 0.3


def test_r3_intent_accuracy_on_real_reports(session, trained_models):
    result = roles_at(session, trained_models, "b")
    pred = {r["report_id"]: r["intent"] for r in result["reports"]}
    correct = sum(pred[k] == v for k, v in INTENT_LABELS.items())
    assert correct / len(INTENT_LABELS) >= 0.85, {k: pred[k] for k in INTENT_LABELS}


def test_r3_bare_mirpur_needs_review(session):
    from app.roles.data import load_bundle
    from app.roles.reports_nlp import Gazetteer, resolve

    bundle = load_bundle(session, datetime(2025, 12, 1, 18, 30))
    gaz = Gazetteer(bundle.landmarks)
    loc = resolve({"text": "Mirpur e pani nai", "landmark": "Mirpur", "dma_id_hint": None, "lat": None, "lon": None},
                  gaz, bundle.dmas)
    assert loc["dma_id"] is None and loc["needs_review"] is True
    assert "DMA-MDP-007" in loc["reason"] and "DMA-MDP-019" in loc["reason"]
    loc10 = resolve({"text": "pani kom", "landmark": "Mirpur-10", "dma_id_hint": None, "lat": None, "lon": None},
                    gaz, bundle.dmas)
    assert loc10["dma_id"] == "DMA-MDP-007" and loc10["method"] == "gazetteer"
    poly = resolve({"text": "low pressure", "landmark": None, "dma_id_hint": None, "lat": 23.7563, "lon": 90.3689},
                   gaz, bundle.dmas)
    assert poly["dma_id"] == "DMA-GUL-014" and poly["method"] == "polygon"


def test_r3_unresolved_reports_not_counted(session, trained_models):
    from app.ingest.service import ingest_records

    ingest_records(session, "citizen_reports", [{
        "report_id": "RPT-T-0001", "ts": "2025-12-01T18:00:00Z", "channel": "app", "text": "Mirpur e pani nai",
        "language": "mixed", "landmark": "Mirpur", "dma_id_hint": "", "lat": "", "lon": "", "duplicate_of": "",
    }], source="manual")
    result = roles_at(session, trained_models)
    assert [r["report_id"] for r in result["unresolved_reports"]] == ["RPT-T-0001"]
    assert out(result, "DMA-MDP-007", "reports")["details"]["raw"] == 1  # only RPT-1010
    assert out(result, "DMA-MDP-019", "reports")["details"]["raw"] == 0


# --------------------------------------------------------------------------- R4 impact


def test_r4_sites_population_and_loss_band(session, trained_models):
    result = roles_at(session, trained_models)
    gul = out(result, "DMA-GUL-014", "impact")["details"]
    sites = {s["site_id"]: s["distance_m"] for s in gul["sites"]}
    assert 130 <= sites["SITE-001"] <= 160 and 210 <= sites["SITE-002"] <= 260
    assert gul["site_score"] == 1.0
    lo, hi = gul["loss_band_kl_day"]
    assert 25 <= lo < 37 < hi <= 50  # loss 72 vs baseline ~35
    mdp = out(result, "DMA-MDP-007", "impact")["details"]
    assert 140 <= mdp["loss_band_mid"] <= 160
    assert out(result, "DMA-DHN-003", "impact")["details"]["loss_band_kl_day"] is None
    jtr = out(result, "DMA-JTR-002", "impact")["details"]
    assert jtr["sites"][0]["site_type"] == "hospital" and jtr["site_score"] == 1.0
    assert all(1.0 <= o["impact"]["details"]["multiplier"] <= 1.7 for o in result["outputs"].values())


def test_r4_no_band_for_artifact_and_when_temporal_down(session, trained_models):
    a = roles_at(session, trained_models, "a")
    assert out(a, "DMA-JTR-002", "impact")["details"]["loss_band_kl_day"] is None
    down = roles_at(session, trained_models, faults={"temporal"})
    gul = out(down, "DMA-GUL-014", "impact")
    assert gul["details"]["loss_band_kl_day"] is None and "no loss band" in gul["note"]


# --------------------------------------------------------------------------- crew optimizer


def _bundle(session, when):
    from app.roles.data import load_bundle

    return load_bundle(session, datetime.fromisoformat(when))


def test_crew_night_of_1_dec(session):
    from app.ranking.crew_optimizer import crew_status_at, recommend

    bundle = _bundle(session, "2025-12-01T18:30:00")
    status = {c["crew_id"]: crew_status_at(c, bundle.as_of) for c in bundle.crews}
    assert status == {"CREW-N1": "available", "CREW-N2": "busy", "CREW-D1": "off_shift", "CREW-D2": "off_shift",
                      "CREW-D3": "off_shift"}
    items = [
        {"dma_id": "DMA-MDP-007", "priority": 80, "next_action": "acoustic_survey"},
        {"dma_id": "DMA-GUL-014", "priority": 70, "next_action": "acoustic_survey"},
        {"dma_id": "DMA-BRD-005", "priority": 20, "next_action": "acoustic_survey"},
        {"dma_id": "DMA-DHN-003", "priority": 40, "next_action": "verify_reports"},
        {"dma_id": "DMA-JTR-002", "priority": 15, "next_action": "data_review"},
    ]
    rec = recommend(items, bundle)
    assert rec["DMA-MDP-007"]["crew_id"] == "CREW-N1" and rec["DMA-GUL-014"]["crew_id"] == "CREW-N1"
    assert rec["DMA-GUL-014"]["label"] == "Recommended for CREW-N1 tonight"
    assert rec["DMA-BRD-005"]["status"] == "queued" and "capacity full" in rec["DMA-BRD-005"]["label"]
    assert rec["DMA-DHN-003"]["crew_id"] is None and "call-back" in rec["DMA-DHN-003"]["label"]
    assert rec["DMA-JTR-002"]["crew_id"] is None and "analyst" in rec["DMA-JTR-002"]["label"]


def test_crew_shifts_repeat_daily(session):
    from app.ranking.crew_optimizer import crew_status_at, recommend

    bundle = _bundle(session, "2025-12-02T06:00:00")
    status = {c["crew_id"]: crew_status_at(c, bundle.as_of) for c in bundle.crews}
    assert status["CREW-N1"] == "off_shift" and status["CREW-D1"] == "available"
    rec = recommend([{"dma_id": "DMA-GUL-014", "priority": 60, "next_action": "acoustic_survey"},
                     {"dma_id": "DMA-MDP-007", "priority": 50, "next_action": "check_feed"}], bundle)
    assert rec["DMA-GUL-014"]["crew_id"] == "CREW-D1"
    assert rec["DMA-MDP-007"]["crew_id"] == "CREW-D1"  # check feed, then acoustic survey (plan 7.5); capacity 2
    night = _bundle(session, "2025-12-02T20:00:00")
    assert {c["crew_id"]: crew_status_at(c, night.as_of) for c in night.crews}["CREW-N2"] == "available"


def test_crew_never_recommends_excavation(session):
    from app.ranking.crew_optimizer import recommend

    rec = recommend([{"dma_id": "DMA-GUL-014", "priority": 99, "next_action": "excavation_repair"}],
                    _bundle(session, "2025-12-01T18:30:00"))
    assert rec["DMA-GUL-014"]["crew_id"] is None and "acoustic confirmation" in rec["DMA-GUL-014"]["label"]


# --------------------------------------------------------------------------- isolation and safety


def test_fault_injection_marks_role_down_only(session, trained_models):
    result = roles_at(session, trained_models, faults={"hydraulic"})
    assert result["roles"]["hydraulic"]["status"] == "down"
    assert result["roles"]["hydraulic"]["reason"] == "fault_injected"
    assert all(out(result, d, "hydraulic")["status"] == "down" for d in DMAS)
    assert result["roles"]["temporal"]["status"] == "ok"
    assert out(result, "DMA-GUL-014", "temporal")["patterns"] == ["physical_loss"]


def test_exception_in_role_is_isolated(session, trained_models, monkeypatch):
    from app.roles import reports_nlp

    def boom(*_a, **_k):
        raise RuntimeError("simulated failure")

    monkeypatch.setattr(reports_nlp, "analyze", boom)
    result = roles_at(session, trained_models)
    assert result["roles"]["reports"]["status"] == "down" and result["roles"]["reports"]["reason"] == "exception"
    assert all(out(result, d, "reports")["status"] == "down" for d in DMAS)
    assert out(result, "DMA-MDP-007", "temporal")["status"] == "ok"
    assert result["reports"] == []


def test_roles_never_read_validation_labels():
    """Trap T9: inference code must not touch ground truth (training reads generated labels only)."""
    banned = re.compile(r"ValidationLabel|validation_labels|ground_truth")
    files = list((APP_DIR / "roles").glob("*.py")) + [APP_DIR / "ml" / "features.py", APP_DIR / "ml" / "text.py",
                                                       APP_DIR / "ranking" / "crew_optimizer.py"]
    offenders = [f.name for f in files if banned.search(f.read_text(encoding="utf-8").split('"""', 2)[-1])]
    assert offenders == []


def test_training_uses_generated_rows_only(trained_models):
    meta = trained_models.meta
    assert meta["temporal_rows"] > 200
    assert meta["temporal_class_counts"]["physical_loss"] >= 5
    assert meta["temporal_class_counts"]["billing_artifact"] >= 5
    assert meta["intent_rows"] >= 120


def test_training_dataset_excludes_real_and_holdout_rows(session):
    from app.ingest.scenarios import replay
    from app.ml.training import temporal_dataset

    replay(session, "holdout", DATA_DIR)
    _, _, meta = temporal_dataset(session)
    days = {(m["dma_id"], m["ts"]) for m in meta}
    assert ("DMA-GUL-014", "2025-12-01T00:00:00Z") not in days  # real tagged row
    assert ("DMA-BRD-005", "2025-12-02T00:00:00Z") not in days  # holdout row
    assert max(ts for _, ts in days) < "2025-12-01"


# --------------------------------------------------------------------------- API and model store


def test_api_roles(seeded_client, models_cached):
    resp = seeded_client.get("/api/roles")
    assert resp.status_code == 200
    body = resp.json()
    assert sorted(body["outputs"]) == DMAS and body["as_of"] == "2025-12-01T18:30:00Z"
    assert {c["crew_id"] for c in body["crews"]} == {"CREW-N1", "CREW-N2", "CREW-D1", "CREW-D2", "CREW-D3"}
    one = seeded_client.get("/api/roles", params={"dma_id": "DMA-GUL-014"}).json()
    assert list(one["outputs"]) == ["DMA-GUL-014"]
    assert all(r["resolved_dma_id"] == "DMA-GUL-014" for r in one["reports"])
    assert seeded_client.get("/api/roles", params={"dma_id": "DMA-XXX-999"}).status_code == 404


def test_model_store_trains_saves_and_reloads(session, app_env):
    from app.config import get_settings
    from app.ml import store
    from app.ml.training import MODEL_VERSION

    store.clear_cache()
    try:
        first = store.get_models(session)
        path = get_settings().model_dir / f"{MODEL_VERSION}.joblib"
        assert path.exists() and first.temporal_lr is not None
        store.clear_cache()
        second = store.get_models(session)
        assert second.trained_at == first.trained_at  # loaded from disk, not retrained
    finally:
        store.clear_cache()
