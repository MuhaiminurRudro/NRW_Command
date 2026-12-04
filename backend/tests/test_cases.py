"""Phase 5: case workflow — state machine, auto-open, transitions + audit, WO sync, false positives, export."""
from __future__ import annotations

import csv
import io

import pytest

CO = {"X-Actor": "Coordinator-A", "X-Actor-Role": "coordinator"}
CL = {"X-Actor": "Crew lead N1", "X-Actor-Role": "crew_lead"}
AN = {"X-Actor": "NRW analyst-A", "X-Actor-Role": "nrw_analyst"}


@pytest.fixture
def api(seeded_client, models_cached):
    """Seeded API with the trained models cached and one fusion run done (cases auto-opened)."""
    r = seeded_client.post("/api/recompute")
    assert r.status_code == 200 and "snapshot_id" in r.json(), r.text
    return seeded_client


def case_for(api, dma_id: str) -> dict:
    cases = api.get("/api/cases", params={"dma_id": dma_id}).json()["cases"]
    assert cases, f"no case for {dma_id}"
    return cases[0]


def act(api, case_id, headers, **body):
    return api.post(f"/api/cases/{case_id}/transition", json=body, headers=headers)


def queue_item(api, dma_id):
    return next(it for it in api.get("/api/queue").json()["items"] if it["dma_id"] == dma_id)


# --------------------------------------------------------------------------- state machine (pure)


def test_state_machine_rules():
    from app.cases import state_machine as sm

    assert sm.check("assign", "new", "coordinator", {"assignee": "CREW-N1"}) == "assigned"
    assert sm.check("assign", "escalated", "coordinator", {"assignee": "CREW-N1"}) == "assigned"
    assert sm.check("acknowledge", "assigned", "crew_lead", {}) == "acknowledged"
    assert sm.check("start", "acknowledged", "crew_lead", {}) == "in_progress"
    assert sm.check("resolve", "in_progress", "crew_lead", {"resolution_code": "leak_repaired"}) == "resolved"
    assert sm.check("close", "resolved", "nrw_analyst", {}) == "closed"
    assert sm.check("false_positive", "new", "nrw_analyst", {"reason_code": "report_noise", "note": "x"}) == "closed"
    for status in ("assigned", "acknowledged", "in_progress"):
        assert sm.check("escalate", status, "crew_lead", {"note": "blocked"}) == "escalated"

    def refused(action, status, role, fields, code):
        with pytest.raises(sm.TransitionError) as e:
            sm.check(action, status, role, fields)
        assert e.value.code == code, e.value.message

    refused("assign", "new", "crew_lead", {"assignee": "CREW-N1"}, "role_not_allowed")
    refused("assign", "new", "system", {"assignee": "CREW-N1"}, "role_not_allowed")  # never assigned by the system
    refused("acknowledge", "new", "crew_lead", {}, "invalid_transition")
    refused("close", "assigned", "coordinator", {}, "invalid_transition")
    refused("escalate", "assigned", "coordinator", {"note": "  "}, "missing_fields")
    refused("false_positive", "new", "nrw_analyst", {"reason_code": "bogus", "note": "x"}, "invalid_reason_code")
    refused("false_positive", "assigned", "nrw_analyst", {"reason_code": "other", "note": "x"}, "invalid_transition")
    refused("resolve", "in_progress", "crew_lead", {"resolution_code": "fixed it"}, "invalid_resolution_code")
    assert sm.allowed_actions("new", "coordinator") == ["assign"]
    assert sm.allowed_actions("new", "nrw_analyst") == ["false_positive"]
    assert set(sm.allowed_actions("assigned", "crew_lead")) == {"acknowledge", "escalate"}
    assert sm.allowed_actions("new", None) == []


# --------------------------------------------------------------------------- auto-open (5.2)


def test_auto_open_after_fusion(api):
    cases = {c["dma_id"]: c for c in api.get("/api/cases").json()["cases"]}
    # Priority >= 30 (MDP, GUL) or an open WO (MDP WO-9012, GUL WO-8831, DHN WO-9100, JTR WO-9155).
    assert set(cases) == {"DMA-MDP-007", "DMA-GUL-014", "DMA-DHN-003", "DMA-JTR-002"}
    for c in cases.values():
        assert c["status"] == "new" and c["owner"] is None and c["assignee"] is None  # not a dispatch
    assert cases["DMA-GUL-014"]["linked_wo_ids"] == ["WO-8831"]
    assert cases["DMA-GUL-014"]["linked_report_ids"], "GUL's resolved reports are linked"
    assert cases["DMA-GUL-014"]["next_step"] == "acoustic_survey"
    detail = api.get(f"/api/cases/{cases['DMA-GUL-014']['case_id']}").json()
    (opened,) = detail["audit"]
    assert opened["actor"] == "system:fusion" and opened["actor_role"] == "system"
    assert opened["from_status"] is None and opened["to_status"] == "new" and opened["snapshot_id"]
    assert opened["policy_version"] == "fusion-1.0.0" and "no crew dispatched" in opened["note"]
    assert any(r.startswith("priority") for r in opened["details"]["reasons"])
    # The queue carries the live case reference; a second fusion run opens no duplicates.
    assert queue_item(api, "DMA-GUL-014")["case"] == {"case_id": cases["DMA-GUL-014"]["case_id"], "status": "new",
                                                      "owner": None, "assignee": None}
    assert queue_item(api, "DMA-UTT-011")["case"] is None
    api.post("/api/recompute")
    assert api.get("/api/cases").json()["count"] == 4


# --------------------------------------------------------------------------- done-when flow (5.1, 5.3, 5.6)


def test_gul_flow_assign_acknowledge_and_export(api):
    cid = case_for(api, "DMA-GUL-014")["case_id"]
    r = act(api, cid, CO, action="assign", assignee="CREW-N1", note="Night acoustic survey")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "assigned" and body["owner"] == "Coordinator-A" and body["owner_role"] == "coordinator"
    assert body["assignee"] == "CREW-N1" and body["assignee_role"] == "crew_lead_night"
    assert body["next_step"] == "acoustic_survey" and body["warnings"] == []
    assert body["allowed_actions"] == ["escalate"]  # next move is the crew lead's; escalation is open to all roles

    r = act(api, cid, CL, action="acknowledge")
    assert r.status_code == 200 and r.json()["status"] == "acknowledged"
    detail = api.get(f"/api/cases/{cid}", headers=CL).json()
    assert [a["action"] for a in detail["audit"]] == ["open", "assign", "acknowledge"]
    assert [(a["from_status"], a["to_status"]) for a in detail["audit"]] == [
        (None, "new"), ("new", "assigned"), ("assigned", "acknowledged")]
    assign = detail["audit"][1]
    assert assign["actor"] == "Coordinator-A" and assign["override"] is False and assign["snapshot_id"]
    assert assign["details"]["recommended_crew"] == "CREW-N1"
    assert set(detail["allowed_actions"]) == {"start", "escalate"}
    assert queue_item(api, "DMA-GUL-014")["case"]["status"] == "acknowledged"

    r = api.get("/api/audit/export", params={"format": "csv"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    rows = list(csv.DictReader(io.StringIO(r.text)))
    gul = [row for row in rows if row["case_id"] == cid]
    assert [row["action"] for row in gul] == ["open", "assign", "acknowledge"]
    assert gul[1]["dma_id"] == "DMA-GUL-014" and gul[1]["policy_version"] == "fusion-1.0.0"
    j = api.get("/api/audit/export", params={"format": "json", "case_id": cid}).json()
    assert j["count"] == 3 and j["audit"][2]["actor_role"] == "crew_lead"


def test_full_lifecycle_and_escalation(api):
    cid = case_for(api, "DMA-MDP-007")["case_id"]
    assert act(api, cid, CO, action="assign", assignee="CREW-N1").status_code == 200
    r = act(api, cid, CL, action="escalate")
    assert r.status_code == 422 and r.json()["detail"]["code"] == "missing_fields"
    assert act(api, cid, CL, action="escalate", note="Valve chamber flooded; needs day team").json()["status"] == "escalated"
    r = act(api, cid, CO, action="assign", assignee="CREW-N1", note="Re-sent after pumping")
    assert r.json()["status"] == "assigned"
    for step, who, extra in (("acknowledge", CL, {}), ("start", CL, {}),
                             ("resolve", CL, {"resolution_code": "leak_repaired"}), ("close", CO, {})):
        r = act(api, cid, who, action=step, **extra)
        assert r.status_code == 200, (step, r.text)
    final = r.json()
    assert final["status"] == "closed" and final["resolution_code"] == "leak_repaired" and final["closed_at"]
    assert [a["action"] for a in final["audit"]] == ["open", "assign", "escalate", "assign", "acknowledge", "start",
                                                     "resolve", "close"]


# --------------------------------------------------------------------------- guards


def test_role_and_header_guards(api):
    cid = case_for(api, "DMA-GUL-014")["case_id"]
    r = act(api, cid, CL, action="assign", assignee="CREW-N1")
    assert r.status_code == 403 and r.json()["detail"]["code"] == "role_not_allowed"
    assert act(api, cid, CO, action="acknowledge").status_code == 403
    assert act(api, cid, CL, action="acknowledge").status_code == 409  # still new
    assert act(api, cid, {}, action="assign", assignee="CREW-N1").status_code == 400
    assert act(api, cid, {"X-Actor": "bot", "X-Actor-Role": "system"}, action="assign",
               assignee="CREW-N1").status_code == 403
    assert act(api, cid, CO, action="assign", assignee="CREW-X9").status_code == 422
    assert act(api, "CASE-9999", CO, action="assign", assignee="CREW-N1").status_code == 404
    assert api.post(f"/api/cases/{cid}/transition", json={"action": "teleport"}, headers=CO).status_code == 422
    # Refused attempts change nothing and write no audit rows.
    detail = api.get(f"/api/cases/{cid}").json()
    assert detail["status"] == "new" and len(detail["audit"]) == 1


def test_override_required_for_review_items_and_other_crews(api):
    api.post("/api/scenarios/c/replay")
    mdp = queue_item(api, "DMA-MDP-007")
    assert mdp["review_required"]
    cid = mdp["case"]["case_id"]
    r = act(api, cid, CO, action="assign", assignee=mdp["next_step"]["crew_recommendation"])
    assert r.status_code == 422 and r.json()["detail"]["code"] == "override_reason_required"
    msg = r.json()["detail"]["message"]
    assert "human review required" in msg and "will not dispatch automatically" in msg
    r = act(api, cid, CO, action="assign", assignee="CREW-N1", override_reason="Feed offline; check on site")
    assert r.status_code == 200
    assign = r.json()["audit"][-1]
    assert assign["override"] is True and "Override: Feed offline" in assign["note"]

    # A crew other than the recommendation is also an override; an unsuitable crew draws a warning.
    gul = case_for(api, "DMA-GUL-014")["case_id"]
    r = act(api, gul, CO, action="assign", assignee="CREW-D3", override_reason="Testing warning")
    assert r.status_code == 200 and r.json()["audit"][-1]["override"] is True
    assert any("meter_audit crew" in w for w in r.json()["warnings"])
    assert any("off_shift" in w for w in r.json()["warnings"])


def test_no_assignment_without_a_human(api):
    from app import db
    from app.cases.state_machine import HUMAN_ROLES
    from app.models import CaseAudit

    cid = case_for(api, "DMA-GUL-014")["case_id"]
    act(api, cid, CO, action="assign", assignee="CREW-N1")
    api.post("/api/scenarios/c/replay")
    api.post("/api/scenarios/d/replay")
    with db.new_session() as s:
        rows = s.query(CaseAudit).all()
        assert rows and all(r.actor_role in HUMAN_ROLES for r in rows if r.to_status == "assigned")
        assert all(r.actor.startswith("system:") for r in rows if r.actor_role == "system")


# --------------------------------------------------------------------------- false positive (5.5) and reopen rule


def test_false_positive_feedback_and_no_reopen(api):
    cid = case_for(api, "DMA-JTR-002")["case_id"]
    r = act(api, cid, AN, action="false_positive", reason_code="billing_artifact")
    assert r.status_code == 422  # note required
    r = act(api, cid, AN, action="false_positive", reason_code="billing_artifact",
            note="Billing batch, not field loss")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "closed" and body["resolution_code"] == "false_positive:billing_artifact"
    assert body["audit"][-1]["details"]["reason_code"] == "billing_artifact"
    stats = api.get("/api/cases/stats").json()
    assert stats["false_positive_reasons"]["billing_artifact"] == 1 and stats["by_status"]["closed"] == 1
    api.post("/api/recompute")  # JTR still has open WO-9155, but it is already linked to the closed case
    assert [c["case_id"] for c in api.get("/api/cases", params={"dma_id": "DMA-JTR-002"}).json()["cases"]] == [cid]


def test_manual_open(api):
    r = api.post("/api/cases", json={"dma_id": "DMA-UTT-011", "note": "Ward councillor call"}, headers=AN)
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "new" and r.json()["audit"][0]["actor"] == "NRW analyst-A"
    assert api.post("/api/cases", json={"dma_id": "DMA-UTT-011"}, headers=AN).status_code == 409
    assert api.post("/api/cases", json={"dma_id": "DMA-BRD-005"}, headers=CL).status_code == 403


# --------------------------------------------------------------------------- WO sync, Scenario E (5.4)


def test_scenario_e_closes_linked_case_via_wo_sync(api):
    from app import db
    from app.models import WorkOrder

    cid = case_for(api, "DMA-GUL-014")["case_id"]
    act(api, cid, CO, action="assign", assignee="CREW-N1")
    act(api, cid, CL, action="acknowledge")
    r = api.post("/api/scenarios/e/replay")
    assert r.status_code == 200, r.text

    detail = api.get(f"/api/cases/{cid}").json()
    assert detail["status"] == "closed" and detail["resolution_code"] == "leak_repaired"
    assert detail["closed_at"] == "2025-12-01T20:15:00Z"
    assert detail["owner"] == "Coordinator-A" and detail["assignee"] == "CREW-N1"  # owner kept
    wo = detail["audit"][-1]
    assert wo["actor"] == "system:wo_sync" and wo["action"] == "wo_closed"
    assert (wo["from_status"], wo["to_status"]) == ("acknowledged", "closed")
    assert wo["details"]["wo_id"] == "WO-8831" and wo["details"]["source"] == "scenario_e"
    assert set(wo["details"]["changes"]) == {"status", "closed_at", "resolution_code", "notes"}
    assert "leak_repaired" in wo["note"] and "clamped" in wo["note"]
    with db.new_session() as s:
        assert s.get(WorkOrder, "WO-8831").assignee_role == "crew_lead_night"
    # GUL is recovering and its WO is closed: no new case is opened for it.
    assert len(api.get("/api/cases", params={"dma_id": "DMA-GUL-014"}).json()["cases"]) == 1
    assert queue_item(api, "DMA-GUL-014")["case"]["status"] == "closed"


# --------------------------------------------------------------------------- crew capacity respects commitments


def test_assigned_cases_hold_crew_slots(api):
    from app.ranking.crew_optimizer import recommend
    from app.roles.data import load_bundle
    from app import db
    from app.clock import get_as_of

    assert queue_item(api, "DMA-MDP-007")["next_step"]["crew_recommendation"] == "CREW-N1"
    gul = case_for(api, "DMA-GUL-014")["case_id"]
    act(api, gul, CO, action="assign", assignee="CREW-N1")
    # GUL keeps CREW-N1 (committed) and MDP still gets CREW-N1's second slot (capacity 2).
    snap = api.get("/api/queue").json()
    items = {it["dma_id"]: it for it in snap["items"]}
    assert items["DMA-GUL-014"]["next_step"]["crew_recommendation"] == "CREW-N1"
    assert items["DMA-MDP-007"]["next_step"]["crew_recommendation"] == "CREW-N1"

    with db.new_session() as s:
        bundle = load_bundle(s, get_as_of(s))
    rows = [{"dma_id": "DMA-MDP-007", "priority": 100.0, "next_action": "acoustic_survey"}]
    full = recommend(rows, bundle, committed={"DMA-JTR-002": "CREW-N1", "DMA-DHN-003": "CREW-N1"})
    assert full["DMA-MDP-007"]["status"] == "queued" and "capacity full" in full["DMA-MDP-007"]["label"]
    free = recommend(rows, bundle, committed={"DMA-JTR-002": "CREW-N1"})
    assert free["DMA-MDP-007"]["crew_id"] == "CREW-N1"


# --------------------------------------------------------------------------- reopen rule (D28)


def _close_as_repaired(api, cid):
    for who, body in ((CO, {"action": "assign", "assignee": "CREW-N1"}), (CL, {"action": "acknowledge"}),
                      (CL, {"action": "start"}), (CL, {"action": "resolve", "resolution_code": "leak_repaired"}),
                      (CO, {"action": "close"})):
        r = act(api, cid, who, **body)
        assert r.status_code == 200, r.text


def test_repair_that_did_not_hold_reopens_on_new_data(api):
    cid = case_for(api, "DMA-MDP-007")["case_id"]
    _close_as_repaired(api, cid)
    api.post("/api/recompute")
    assert len(api.get("/api/cases", params={"dma_id": "DMA-MDP-007"}).json()["cases"]) == 1  # no new data yet
    api.post("/api/scenarios/d/replay")  # new MDP metrics after the close: night flow still +60%
    cases = api.get("/api/cases", params={"dma_id": "DMA-MDP-007"}).json()["cases"]
    assert len(cases) == 2 and cases[0]["status"] == "new" and cases[0]["case_id"] != cid
    (opened,) = api.get(f"/api/cases/{cases[0]['case_id']}").json()["audit"]
    assert any(f"reopened after {cid} was closed: priority" in r and "after the case was closed (leak_repaired)" in r
               for r in opened["details"]["reasons"]), opened["details"]["reasons"]


def test_false_positive_is_not_reopened_by_the_same_signal_level(api):
    cid = case_for(api, "DMA-MDP-007")["case_id"]
    r = act(api, cid, AN, action="false_positive", reason_code="demand_surge", note="Heat-driven demand")
    assert r.status_code == 200
    api.post("/api/scenarios/d/replay")  # newer data, similar priority (< 1.25 x at close), WO-9012 already linked
    assert len(api.get("/api/cases", params={"dma_id": "DMA-MDP-007"}).json()["cases"]) == 1
