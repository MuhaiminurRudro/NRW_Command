"""Phase 4: fusion, ranking, explanation, recompute — the scenario acceptance tests of plan §6.4 / §8.2."""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from sqlalchemy import func, select

from tests.conftest import DATA_DIR

REPO = Path(__file__).resolve().parents[2]
APP = Path(__file__).resolve().parents[1] / "app"  # works in the repo and in the container (/app/app)
BANNED = re.compile(r"\b(theft|stealing|fraud|illegal use|confirmed leak|definitely|proven|certain|"
                    r"dispatching automatically|auto-dispatch(?:ed|ing)?)\b", re.IGNORECASE)


def queue_after(session, *scenarios, faults=None):
    from app.fusion.recompute import recompute
    from app.ingest.scenarios import replay
    from app.snapshots import latest_snapshot

    for sc in scenarios:
        replay(session, sc, DATA_DIR)
    recompute(session, "test", faults=faults or set())
    payload = latest_snapshot(session).payload
    return payload, {it["dma_id"]: it for it in payload["items"]}


@pytest.fixture
def fsession(session, models_cached):
    return session


# --------------------------------------------------------------------------- baseline and contract


def test_baseline_ranking_and_contract(fsession):
    from app.contracts import QueueResponse

    payload, items = queue_after(fsession)
    QueueResponse.model_validate({k: v for k, v in payload.items() if k in QueueResponse.model_fields})
    assert payload["ranker"] == "learned-hgb-1.0" and len(items) == 8
    assert [it["dma_id"] for it in payload["items"][:2]] == ["DMA-MDP-007", "DMA-GUL-014"]
    gul = items["DMA-GUL-014"]
    assert gul["patterns"] == ["physical_loss", "report_cluster"] and "F1" in gul["rules_fired"]
    assert gul["next_step"]["action"] == "acoustic_survey"
    assert items["DMA-MDP-007"]["next_step"]["crew_recommendation"] == "CREW-N1"
    assert gul["next_step"]["crew_recommendation"] == "CREW-N1"
    assert any("Send CREW-N1 here or to DMA-MDP-007 first" == h for h in gul["human_decides"])
    assert {f["role"] for f in gul["factors"]} == {"temporal", "hydraulic", "reports", "impact"}
    tf = next(f for f in gul["factors"] if f["role"] == "temporal")
    assert tf["weight"] == 0.45 and tf["contribution"] == pytest.approx(0.45 * tf["score"], abs=1e-3)
    assert gul["impact"]["population"] == 42000 and gul["impact"]["suspected_loss_band_kl_day"] is not None
    for dma in ("DMA-BRD-005", "DMA-MOT-012", "DMA-MDP-019", "DMA-UTT-011"):
        assert items[dma]["patterns"] == ["normal"] and items[dma]["next_step"]["action"] == "monitor"


# --------------------------------------------------------------------------- scenarios A–E, holdout, B + C


def test_scenario_a_billing_artifact(fsession):
    _, base = queue_after(fsession)
    _, items = queue_after(fsession, "a")
    jtr = items["DMA-JTR-002"]
    assert jtr["patterns"] == ["billing_artifact"] and "F3" in jtr["rules_fired"]
    assert jtr["next_step"]["action"] == "data_review" and jtr["next_step"]["crew_recommendation"] is None
    assert jtr["review_required"] is True
    assert next(f for f in jtr["factors"] if f["role"] == "temporal")["score"] == 0.0  # loss contribution zeroed
    texts = " ".join(e["text"] for e in jtr["evidence"])
    cons = re.search(r"Metered consumption 612 kL, \+(\d+)% vs baseline", texts)
    assert cons and 35 <= int(cons.group(1)) <= 40  # plan: +37.5% vs the 1 Dec value; we use the 28-day median
    inflow = re.search(r"inflow ([+-]\d+\.\d)%", texts)
    assert inflow and abs(float(inflow.group(1))) < 1.0  # inflow flat
    assert "Apparent loss -150" in texts
    phys = [a["p"] for a in jtr["alternatives_considered"] if a["hypothesis"] == "physical_loss"]
    assert phys and phys[0] <= 0.2
    assert jtr["rank"] >= base["DMA-JTR-002"]["rank"]  # the spike does not raise its rank


def test_scenario_b_report_flood_verify_first(fsession):
    _, items = queue_after(fsession, "b")
    dhn = items["DMA-DHN-003"]
    assert dhn["patterns"][0] == "report_driven_suspicion" and "F2" in dhn["rules_fired"]
    assert dhn["next_step"]["action"] == "verify_reports" and "call-back" in dhn["next_step"]["text"]
    assert dhn["next_step"]["crew_recommendation"] is None
    assert dhn["confidence"]["value"] <= 0.5 and dhn["review_required"] is True
    assert dhn["rank"] > items["DMA-GUL-014"]["rank"] and dhn["rank"] > items["DMA-MDP-007"]["rank"]
    assert dhn["disagreements"] and "flat" in dhn["disagreements"][0]
    assert {a["hypothesis"] for a in dhn["alternatives_considered"]} >= {"report_noise", "supply_interruption",
                                                                         "physical_loss"}
    reports_factor = next(f for f in dhn["factors"] if f["role"] == "reports")
    assert reports_factor["score"] == 0.5 and "adjusted" in reports_factor["note"]  # R3 contribution capped
    assert all(it["next_step"]["action"] != "excavation_repair" for it in items.values())


def test_scenario_c_stale_and_offline(fsession):
    _, base = queue_after(fsession)
    payload, items = queue_after(fsession, "c")
    assert payload["global_ingest_status"] == "degraded"
    gul = items["DMA-GUL-014"]
    assert "F4" in gul["rules_fired"] and gul["confidence"]["band"] in ("medium", "low")
    assert gul["review_required"] is True
    assert any("14:32Z" in c and "20:32 Dhaka" in c for c in gul["caveats"])
    hyd = next(f for f in gul["factors"] if f["role"] == "hydraulic")
    assert hyd["status"] == "degraded" and hyd["frozen_at"] == "2025-12-01T14:32:00Z"
    assert gul["data_as_of"]["metrics"] == "2025-12-01T00:00:00Z"
    assert gul["data_as_of"]["pressure"] == "2025-12-01T14:32:00Z"
    assert any("stale" in d for d in gul["confidence"]["drivers"])
    mdp = items["DMA-MDP-007"]
    assert "F5" in mdp["rules_fired"] and mdp["confidence"]["band"] == "low" and mdp["review_required"] is True
    assert next(f for f in mdp["factors"] if f["role"] == "hydraulic")["status"] == "down"
    assert any("offline since 10:05Z" in c for c in mdp["caveats"])
    dhn, dhn0 = items["DMA-DHN-003"], base["DMA-DHN-003"]
    assert dhn["rules_fired"] == dhn0["rules_fired"] and dhn["confidence"] == dhn0["confidence"]
    assert payload["role_status"]["hydraulic"] == "degraded"


def test_scenario_d_multi_cause(fsession):
    payload, items = queue_after(fsession, "d")
    mdp = items["DMA-MDP-007"]
    assert mdp["rank"] == 1 and mdp["patterns"][0] == "multi_cause" and "F6" in mdp["rules_fired"]
    assert mdp["next_step"]["action"] == "acoustic_survey" and "demand" in mdp["next_step"]["text"]
    narrative = next(c for c in mdp["caveats"] if c.startswith("Consumption"))
    nums = [int(x) for x in re.findall(r"([+-]\d+)(?:%| kL)", narrative)]
    cons_pct, nf_pct, loss = nums[:3]  # plan (vs 28 Nov): +17%, +62%, +157; we use the 28-day median
    assert 13 <= cons_pct <= 19 and 57 <= nf_pct <= 65 and 150 <= loss <= 162
    assert "not counted in the loss band" in narrative
    lo, hi = mdp["impact"]["suspected_loss_band_kl_day"]
    assert 145 <= lo < hi <= 170


def test_scenario_e_rank_drops(fsession):
    _, base = queue_after(fsession)
    _, items = queue_after(fsession, "e")
    gul = items["DMA-GUL-014"]
    assert gul["patterns"][0] == "recovering" and "F8" in gul["rules_fired"]
    assert gul["next_step"]["action"] == "monitor" and "48 h" in gul["next_step"]["text"]
    assert gul["priority_score"] < base["DMA-GUL-014"]["priority_score"] * 0.2
    assert gul["rank"] > items["DMA-MDP-007"]["rank"]
    assert gul["review_required"] is False


def test_holdout_brd_rises_utt_not(fsession):
    _, base = queue_after(fsession)
    _, items = queue_after(fsession, "holdout")
    assert items["DMA-BRD-005"]["patterns"][0] == "physical_loss"
    assert items["DMA-BRD-005"]["rank"] < base["DMA-BRD-005"]["rank"]
    assert items["DMA-UTT-011"]["patterns"] == ["normal"]


def test_b_plus_c_compose(fsession):
    payload, items = queue_after(fsession, "b", "c")
    assert "F2" in items["DMA-DHN-003"]["rules_fired"]
    assert "F4" in items["DMA-GUL-014"]["rules_fired"] and "F5" in items["DMA-MDP-007"]["rules_fired"]
    assert payload["global_ingest_status"] == "degraded"
    assert items["DMA-DHN-003"]["rank"] > max(items["DMA-GUL-014"]["rank"], items["DMA-MDP-007"]["rank"])


# --------------------------------------------------------------------------- resilience (F7, F10)


def test_role_down_f7(fsession):
    payload, items = queue_after(fsession, faults={"hydraulic"})
    assert payload["role_status"]["hydraulic"] == "down"
    for it in items.values():
        assert "F7" in it["rules_fired"] and it["review_required"] is True
        assert it["confidence"]["value"] <= 0.74
        assert any("R2 hydraulic unavailable" in c for c in it["caveats"])
    assert [it["dma_id"] for it in payload["items"][:2]] == ["DMA-MDP-007", "DMA-GUL-014"]


def test_fallback_ranker_f10(fsession):
    payload, items = queue_after(fsession, faults={"ranker"})
    assert payload["ranker"] == "fallback-mcda-1.0" and payload["ranker_fallback_reason"] == "fault_injected"
    for it in items.values():
        assert "F10" in it["rules_fired"] and it["review_required"] is True and it["confidence"]["value"] <= 0.74
    assert {it["dma_id"] for it in payload["items"][:2]} == {"DMA-MDP-007", "DMA-GUL-014"}


def test_fallback_ranker_on_model_error(fsession, models_cached, monkeypatch):
    from app.ranking import learned

    def broken(*_a, **_k):
        raise RuntimeError("simulated ranker failure")

    monkeypatch.setattr(learned, "predict", broken)
    payload, _ = queue_after(fsession)
    assert payload["ranker"] == "fallback-mcda-1.0" and payload["ranker_fallback_reason"].startswith("error")


# --------------------------------------------------------------------------- safety


@pytest.mark.parametrize("scenarios,faults", [((), None), (("b",), None), (("c",), None), (("b", "c"), None),
                                              (("d",), None), (("holdout",), None), ((), {"reports"})])
def test_never_high_confidence_on_degraded_inputs(fsession, scenarios, faults):
    _, items = queue_after(fsession, *scenarios, faults=faults)
    for it in items.values():
        if any(f["status"] != "ok" for f in it["factors"]):
            assert it["confidence"]["band"] != "high", it["dma_id"]
        assert it["next_step"]["action"] != "excavation_repair"


def test_no_banned_words_in_templates_and_ui():
    files = [*(APP / "explain").glob("*.py"), *(APP / "fusion").glob("*.py"), *(APP / "roles").glob("*.py"),
             APP / "ranking" / "crew_optimizer.py"]
    files += [p for p in (REPO / "frontend" / "src").rglob("*") if p.suffix in {".ts", ".tsx", ".json"}] \
        if (REPO / "frontend" / "src").is_dir() else []
    hits = {p.name: BANNED.findall(p.read_text(encoding="utf-8")) for p in files}
    assert {k: v for k, v in hits.items() if v} == {}


def test_generated_text_has_no_banned_words(fsession):
    payload, _ = queue_after(fsession, "b", "c")
    for dma, exp in payload["explanations"].items():
        for text in (exp["card_en"], exp["alert_en"], exp["alert_banglish"]):
            assert not BANNED.search(text), (dma, BANNED.search(text))


# --------------------------------------------------------------------------- explanations


def test_gul_card_under_c_reads_like_the_pdf_example(fsession):
    payload, items = queue_after(fsession, "c")
    exp = payload["explanations"]["DMA-GUL-014"]
    card = exp["card_en"]
    assert card.startswith("PRIORITY CASE: DMA-GUL-014 | Rank #2 | Confidence: MEDIUM | REVIEW REQUIRED")
    for needle in ("[ev-nf-GUL-014-20251201]", "[ev-loss-GUL-014-20251201]", "+18%", "Suspected loss ~",
                   "clinic 147 m", "pop 42,000", "CREW-N1", "20:32 Dhaka", "Humans decide:",
                   "Excavate only after acoustic confirmation"):
        assert needle in card, needle
    cited = set(re.findall(r"\[(ev-[^\]]+)\]", card))
    assert cited and cited <= {e["id"] for e in items["DMA-GUL-014"]["evidence"]}
    bn = exp["alert_bn"]
    assert "বেড়িবাঁধ" in bn and "১৮%" in bn and "৩ ঘণ্টা ৫৮ মিনিট" in bn and "আস্থা মাঝারি" in bn
    assert "শব্দ শনাক্তকারী" in bn
    assert re.search(r"[0-9]", bn.replace("DMA-GUL-014", "")) is None  # Bangla digits only
    assert "astha majhari" in exp["alert_banglish"] and "18% beshi" in exp["alert_banglish"]
    en = exp["alert_en"]  # the same facts as the Bangla alert, in plain English
    for needle in ("Beribadh", "18% above normal", "3 h 58 min late", "Confidence in this assessment is medium",
                   "acoustic leak detector", "must review"):
        assert needle in en, (needle, en)


def test_english_alert_is_plain_language_for_every_area_and_scenario(fsession):
    """The EN alert tab must read like the Bangla one: no evidence IDs, rule codes, model names or raw codes."""
    from app.ingest.seed import reset_and_seed

    seen_notes: set[str] = set()
    for scenarios in ((), ("a",), ("b",), ("c",), ("b", "c"), ("d",), ("e",), ("holdout",)):
        reset_and_seed(DATA_DIR)  # each state starts from the baseline
        fsession.expire_all()
        payload, items = queue_after(fsession, *scenarios)
        for dma, exp in payload["explanations"].items():
            en = exp["alert_en"]
            assert re.search(r"\[ev-|F\d+|CUSUM|policy|ranker|hgb|kL/h|\(s\)|_", en) is None, (scenarios, dma, en)
            assert f"Confidence in this assessment is {items[dma]['confidence']['band']}." in en, (scenarios, dma, en)
            assert ("must review" in en) == items[dma]["review_required"], (scenarios, dma, en)
            assert ("পর্যালোচনা প্রয়োজন" in exp["alert_bn"]) == items[dma]["review_required"], (scenarios, dma)
            # a doubt about the flow data (old or flagged reading) is said in every language, never silently dropped
            t_note = next(f["note"] or "" for f in items[dma]["factors"] if f["role"] == "temporal")
            if (m := re.search(r"latest reading is (\d+) h old", t_note)):
                assert f"The latest flow reading is {m.group(1)} hours old." in en, (scenarios, dma, en)
                assert "ঘণ্টা পুরোনো" in exp["alert_bn"] and "ghonta purono" in exp["alert_banglish"], (scenarios, dma)
            if "latest reading flagged" in t_note:
                assert "The latest flow reading is marked" in en, (scenarios, dma, en)
                assert "হিসেবে চিহ্নিত" in exp["alert_bn"] and "hishebe chinhito" in exp["alert_banglish"], (scenarios, dma)
            if "latest reading" not in t_note:
                assert "flow reading" not in en, (scenarios, dma, en)
            assert ". tai" not in exp["alert_banglish"] and "  " not in en, (scenarios, dma, exp["alert_banglish"])
            seen_notes.add(t_note)
    assert any("h old" in n for n in seen_notes) and any("flagged" in n for n in seen_notes)  # both cases exercised


def test_report_only_alert_under_b(fsession):
    payload, _ = queue_after(fsession, "b")
    exp = payload["explanations"]["DMA-DHN-003"]
    assert "ধানমন্ডি ২৭" in exp["alert_bn"] and "১০টি অভিযোগ" in exp["alert_bn"] and "স্বতন্ত্র ৬টি" in exp["alert_bn"]
    assert "যাচাই" in exp["alert_bn"]
    assert "REVIEW REQUIRED" in exp["card_en"] and "Conflict:" in exp["card_en"]
    assert "10 reports came in from the Dhanmondi 27 area" in exp["alert_en"] and "6 unique" in exp["alert_en"]
    assert "needs verification" in exp["alert_en"] and "no digging yet" in exp["alert_en"]


def test_artifact_alert_mentions_no_field_dispatch(fsession):
    payload, _ = queue_after(fsession, "a")
    exp = payload["explanations"]["DMA-JTR-002"]
    assert "বিলিং" in exp["alert_bn"] and "মাঠে দল পাঠানোর দরকার নেই" in exp["alert_bn"]
    assert "no field dispatch" in exp["card_en"]
    assert "billing-data effect, not evidence of water loss" in exp["alert_en"]
    assert "no field team is needed" in exp["alert_en"]


# --------------------------------------------------------------------------- persistence and events


def test_recompute_persists_annotations_and_events(fsession):
    from app.models import CitizenReport, Event

    queue_after(fsession, "b")
    rep = fsession.get(CitizenReport, "RPT-B-0005")
    assert rep.resolved_dma_id == "DMA-DHN-003" and rep.resolution_method == "gazetteer" and rep.intent == "no_water"
    assert rep.text == "WASA line dry Dhanmondi 27" and rep.language == "en"  # original columns untouched
    assert fsession.get(CitizenReport, "RPT-1010").detected_language == "mixed"
    assert fsession.get(CitizenReport, "RPT-B-0002").dedup_of == "RPT-B-0001"
    runs = fsession.scalars(select(Event).where(Event.kind == "fusion_run")).all()
    assert runs and runs[-1].payload["rules"]["DMA-DHN-003"] == ["F2"]
    n = fsession.scalar(select(func.count()).select_from(Event).where(Event.kind == "fusion_decision"))
    assert n >= 8


# --------------------------------------------------------------------------- API and triggers


def test_api_replay_triggers_recompute_and_serves_queue(seeded_client, models_cached):
    assert seeded_client.get("/api/queue").json()["snapshot_id"] is None  # no startup recompute in tests
    r = seeded_client.post("/api/scenarios/b/replay").json()
    assert r["recompute"]["snapshot_id"] is not None
    q = seeded_client.get("/api/queue").json()
    assert q["snapshot_id"] == r["recompute"]["snapshot_id"] and q["mock"] is False
    assert [it["rank"] for it in q["items"]] == list(range(1, 9))
    exp = seeded_client.get("/api/queue/DMA-DHN-003/explanation").json()
    assert exp["fusion"]["rules_fired"] == ["F2"] and exp["card_en"].startswith("PRIORITY CASE: DMA-DHN-003")
    assert seeded_client.get("/api/queue/DMA-XXX-999/explanation").status_code == 404
    status = seeded_client.get("/api/system/status").json()
    assert status["roles"] == {"temporal": "ok", "hydraulic": "ok", "reports": "ok", "impact": "ok"}
    assert status["ranker"] == "learned-hgb-1.0"
    unresolved = seeded_client.get("/api/reports/unresolved").json()
    assert unresolved["rule"] == "F9" and unresolved["count"] == 0


def test_api_reset_clock_and_manual_recompute(seeded_client, models_cached):
    first = seeded_client.post("/api/recompute").json()["snapshot_id"]
    moved = seeded_client.post("/api/admin/clock", json={"as_of": "2025-12-01T20:00:00Z"}).json()
    assert moved["moved"] and moved["recompute"]["snapshot_id"] > first
    reset = seeded_client.post("/api/admin/reset").json()
    assert reset["recompute"]["as_of"] == "2025-12-01T18:30:00Z"


def test_upload_triggers_recompute_but_rejected_file_does_not(seeded_client, models_cached):
    bad = (DATA_DIR / "samples" / "invalid_ingest.csv").read_bytes()
    r = seeded_client.post("/api/ingest/dma_metrics", files={"file": ("invalid_ingest.csv", bad, "text/csv")}).json()
    assert r["rejected"] == 6 and "recompute" not in r  # database unchanged, nothing to recompute
    good = (DATA_DIR / "scenarios" / "scenario_b_report_flood" / "citizen_reports_burst.csv").read_bytes()
    r = seeded_client.post("/api/ingest/citizen_reports", files={"file": ("burst.csv", good, "text/csv")}).json()
    assert r["accepted"] == 10 and r["recompute"]["snapshot_id"] is not None


def test_fusion_metrics_exposed(seeded_client, models_cached):
    seeded_client.post("/api/recompute")
    text = seeded_client.get("/metrics").text
    for name in ("nrw_fusion_runs_total", "nrw_fusion_duration_seconds", "nrw_ranker_fallback",
                 "nrw_review_required_items", 'nrw_dma_data_age_seconds{dma_id="DMA-GUL-014",source="metrics"}'):
        assert name in text, name


def test_ranker_meta_and_gate(trained_models):
    meta = trained_models.meta
    assert meta["ranker"] == "learned-hgb-1.0" and meta["ranker_rows"] > 1000
    from app.ranking.learned import feature_row, predict

    p_leak, p_flood, p_artifact = predict(trained_models.ranker, [
        feature_row(0.65, 0.9, "physical_loss", 0.7, 0.3),
        feature_row(0.0, 0.84, "normal", 0.03, 0.5),
        feature_row(0.0, 0.84, "billing_artifact", 0.37, 0.0),
    ])
    assert p_leak > 0.9 and p_flood < 0.1 and p_artifact < 0.1
