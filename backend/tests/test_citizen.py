"""Citizen complaint form (app/citizen.py): anonymous, through the normal ingest path, honest status."""
from __future__ import annotations

import re

import pytest

GUL, BRD, MOT, DHN = "DMA-GUL-014", "DMA-BRD-005", "DMA-MOT-012", "DMA-DHN-003"
CO = {"X-Actor": "Coordinator-A", "X-Actor-Role": "coordinator"}


@pytest.fixture
def api(seeded_client, models_cached):
    from app import citizen

    citizen.LIMITER.clear()
    assert seeded_client.post("/api/recompute").status_code == 200
    yield seeded_client
    citizen.LIMITER.clear()


def send(api, ip: str = "10.0.0.1", **body):
    body.setdefault("problem", "no_water")
    return api.post("/api/citizen/reports", json=body, headers={"X-Forwarded-For": ip})


def _row(ref: str):
    from app import db
    from app.models import CitizenReport

    with db.new_session() as s:
        return s.get(CitizenReport, ref)


def _reports(api, dma: str) -> list[dict]:
    return api.get(f"/api/dma/{dma}").json()["reports"]


def test_areas_have_english_and_bangla_names(api):
    body = api.get("/api/citizen/areas").json()
    assert len(body["areas"]) == 8 and body["details_max"] == 500 and body["landmark_max"] == 80
    gul = next(a for a in body["areas"] if a["dma_id"] == GUL)
    assert gul == {"dma_id": GUL, "name_en": "Mohammadpur Beribadh", "name_bn": "মোহাম্মদপুর বেড়িবাঁধ"}
    assert all(a["name_bn"] != a["name_en"] for a in body["areas"])


def test_a_report_goes_through_ingest_and_reaches_the_queue(api):
    before = api.get("/api/queue").json()
    r = send(api, area=MOT, problem="low_pressure", details="kal raat theke pani khub kom ashe", lang="bn")
    assert r.status_code == 201, r.text
    body = r.json()
    assert re.fullmatch(r"RPT-W-[A-HJ-NP-Z2-9]{6}", body["reference"])
    assert body["area"] == {"dma_id": MOT, "name_en": "Motijheel Commercial", "name_bn": "মতিঝিল বাণিজ্যিক এলাকা"}
    assert body["area_from"] == "hint" and body["problem"] == "low_pressure" and body["repeat_of_earlier"] is False
    assert body["stage"] in {"recorded", "under_review"}
    assert body["received_at"] == before["as_of"]  # the report is stamped with the system clock

    row = _row(body["reference"])
    assert row.channel == "app" and row.source == "citizen_web" and row.reported_intent == "low_pressure"
    assert row.text == "পানির চাপ খুব কম. Kal raat theke pani khub kom ashe"
    assert row.language == "mixed" and row.dma_id_hint == MOT and row.lat is None and row.lon is None

    after = api.get("/api/queue").json()
    assert after["snapshot_id"] > before["snapshot_id"]  # recomputed straight away
    mine = next(x for x in _reports(api, MOT) if x["report_id"] == body["reference"])
    assert mine["intent"] == "low_pressure" and mine["reported_intent"] == "low_pressure"
    assert mine["source"] == "citizen_web" and mine["dedup_of"] is None

    batches = api.get("/api/ingest/batches?limit=1").json()
    assert batches[0]["kind"] == "citizen_reports" and batches[0]["source"] == "citizen_web"


def test_the_citizens_choice_beats_the_text_model(api):
    """The intent model reads "dirty water ... kal theke" as no water; the person said dirty water, so that wins."""
    ref = send(api, area=DHN, problem="dirty_water", details="kal theke", lang="bn").json()["reference"]
    mine = next(x for x in _reports(api, DHN) if x["report_id"] == ref)
    assert mine["intent"] == "dirty_water"


def test_form_reports_are_not_counted_as_copies_of_each_other(api):
    refs = [send(api, ip=f"10.0.1.{i}", area=MOT, problem="no_water", lang="en").json()["reference"] for i in range(3)]
    mine = {x["report_id"]: x for x in _reports(api, MOT) if x["report_id"] in refs}
    assert len(mine) == 3
    assert all(x["dedup_of"] is None for x in mine.values())  # same form wording, three different people
    assert len({x["cluster_id"] for x in mine.values()}) == 1  # still one incident
    details = api.get(f"/api/roles?dma_id={MOT}").json()["outputs"][MOT]["reports"]["details"]
    assert details["raw"] == 3 and details["unique"] == 3 and details["channels"] == {"app": 3}


def test_unsure_area_is_placed_from_the_landmark(api):
    body = send(api, area=None, landmark="Johnson Road, near the bus stop", problem="visible_leak", lang="en").json()
    assert body["area"]["dma_id"] == BRD and body["area_from"] == "gazetteer"


def test_unsure_area_with_no_place_waits_for_a_person(api):
    body = send(api, area=None, problem="no_water", details="building 4, second floor", lang="en").json()
    assert body["area"] is None and body["stage"] == "unplaced"
    unresolved = api.get("/api/reports/unresolved").json()
    ids = [u["report_id"] for u in (unresolved["reports"] if isinstance(unresolved, dict) else unresolved)]
    assert body["reference"] in ids


def test_bad_input_is_refused(api):
    assert send(api, area="DMA-XXX-999").status_code == 422
    assert send(api, problem="flood").status_code == 422
    assert send(api, area=MOT, name="Rahim").status_code == 422  # no personal fields accepted
    assert send(api, area=MOT, details="x" * 501).status_code == 422
    assert send(api, area=MOT, landmark="y" * 81).status_code == 422
    assert send(api, area=MOT, lang="fr").status_code == 422
    ok = send(api, area=MOT, details="  pani\x00 nai \n\n  ", landmark="   ").json()
    row = _row(ok["reference"])
    assert row.text == "আমাদের এলাকায় কলে পানি নেই. Pani nai" and row.landmark is None


def test_rate_limit_per_device_and_reset_clears_it(api):
    for _ in range(5):
        assert send(api, ip="10.9.9.9", area=MOT).status_code == 201
    r = send(api, ip="10.9.9.9", area=MOT)
    assert r.status_code == 429 and int(r.headers["Retry-After"]) > 0
    assert r.json()["detail"]["code"] == "rate_limited"
    assert send(api, ip="10.9.9.10", area=MOT).status_code == 201  # another device is not affected
    assert send(api, ip="10.9.9.11", area="DMA-NOPE-1").status_code == 422
    for _ in range(5):  # refused reports were not stored, so they do not use up the limit
        assert send(api, ip="10.9.9.11", area=MOT).status_code == 201
    assert api.post("/api/admin/reset").status_code == 200
    assert send(api, ip="10.9.9.9", area=MOT).status_code == 201


def test_nothing_about_the_person_is_stored(api, caplog):
    ref = send(api, ip="203.0.113.77", area=MOT, details="my number is 01711000000").json()["reference"]
    from app import db
    from sqlalchemy import text

    with db.new_session() as s:
        dump = " ".join(str(v) for row in s.execute(text("SELECT * FROM citizen_reports")).all() for v in row)
        dump += " ".join(str(v) for row in s.execute(text("SELECT * FROM ingest_batches")).all() for v in row)
    assert "203.0.113.77" not in dump
    assert ref in dump


def test_status_lookup(api):
    assert api.get("/api/citizen/reports/RPT-W-ZZZZZZ").status_code == 404
    assert api.get("/api/citizen/reports/RPT-1001").status_code == 404  # only web-form reports can be looked up
    ref = send(api, area=GUL, problem="low_pressure").json()["reference"]
    st = api.get(f"/api/citizen/reports/{ref.lower()}").json()
    assert st["reference"] == ref and st["stage"] == "under_review"  # GUL already has an open case

    case = next(c for c in api.get("/api/cases").json()["cases"] if c["dma_id"] == GUL)
    r = api.post(f"/api/cases/{case['case_id']}/transition", json={"action": "assign", "assignee": "CREW-N1"},
                 headers=CO)
    assert r.status_code == 200, r.text
    st = api.get(f"/api/citizen/reports/{ref}").json()
    assert st["stage"] == "crew_assigned" and st["updated_at_dhaka"]


def test_reports_alone_never_skip_human_review(api):
    for i in range(5):
        assert send(api, ip=f"10.0.2.{i}", area=MOT, problem="visible_leak").status_code == 201
    item = next(i for i in api.get("/api/queue").json()["items"] if i["dma_id"] == MOT)
    assert "physical_loss" not in item["patterns"]
    assert item["review_required"] is True


def test_added_column_is_migrated_on_an_old_database(tmp_path):
    import sqlite3

    from app import db

    path = tmp_path / "old.db"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE citizen_reports (report_id VARCHAR(24) PRIMARY KEY, text TEXT)")
    con.execute("INSERT INTO citizen_reports VALUES ('RPT-1', 'kept')")
    con.commit()
    con.close()
    db.init_engine(path)
    db._add_missing_columns()
    db._add_missing_columns()  # idempotent
    con = sqlite3.connect(path)
    cols = [r[1] for r in con.execute("PRAGMA table_info(citizen_reports)")]
    assert "reported_intent" in cols and con.execute("SELECT text FROM citizen_reports").fetchone() == ("kept",)
    con.close()


def test_a_case_opened_by_hand_links_the_citizen_reports(api):
    refs = [send(api, ip=f"10.0.3.{i}", area=MOT, problem="no_water").json()["reference"] for i in range(3)]
    assert all(api.get(f"/api/citizen/reports/{r}").json()["stage"] == "recorded" for r in refs)
    r = api.post("/api/cases", json={"dma_id": MOT, "note": "citizen reports"}, headers=CO)
    assert r.status_code in (200, 201), r.text
    assert set(refs) <= set(r.json()["linked_report_ids"])
    assert all(api.get(f"/api/citizen/reports/{ref}").json()["stage"] == "under_review" for ref in refs)
