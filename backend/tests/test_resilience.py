"""Phase 7: circuit breakers (7.1), fallbacks (7.2), log redaction (7.3), metrics (7.4), database read-only (7.6)."""
from __future__ import annotations

import io
import json
import time

import pytest


@pytest.fixture
def api(seeded_client, models_cached):
    from app import resilience
    from app.fusion.recompute import cancel_breaker_trial

    resilience.configure(threshold=3, cooldown_s=0.3)  # short cooldown so recovery is testable
    assert seeded_client.post("/api/recompute").status_code == 200
    yield seeded_client
    cancel_breaker_trial()
    resilience.configure(threshold=3, cooldown_s=30.0)


def queue(api):
    return {it["dma_id"]: it for it in api.get("/api/queue").json()["items"]}


def recompute(api):
    """Run a recompute. If the automatic breaker trial is running, ours is folded into a rerun that happens before
    the recompute lock is released, so wait for the lock."""
    from app.fusion import recompute as rc

    r = api.post("/api/recompute")
    assert r.status_code == 200, r.text
    deadline = time.time() + 15
    while r.json().get("coalesced") and rc._lock.locked() and time.time() < deadline:
        time.sleep(0.05)
    return r.json()


# --------------------------------------------------------------------------- breaker unit


def test_breaker_opens_half_opens_and_backs_off():
    from app.resilience import CircuitBreaker

    b = CircuitBreaker("unit", threshold=2, cooldown_s=0.1, max_cooldown_s=0.3)
    assert b.allow()
    b.failure("x")
    assert b.state == "closed" and b.allow()
    b.failure("x")
    assert b.state == "open" and not b.allow() and 0 < b.retry_in_s() <= 0.1
    time.sleep(0.12)
    assert b.allow() and b.state == "half_open"  # one trial
    b.failure("again")
    assert b.state == "open" and b.cooldown_s == 0.2  # failed trial: cooldown doubles
    time.sleep(0.22)
    assert b.allow()
    b.success()
    assert b.state == "closed" and b.failures == 0 and b.cooldown_s == 0.1


# --------------------------------------------------------------------------- roles: error and slow modes


def test_role_errors_open_the_breaker_then_recover(api):
    from app import resilience
    from app.obs.metrics import REGISTRY

    resilience.configure(threshold=3, cooldown_s=1.5)  # long enough that the next run is still inside it

    assert api.post("/api/admin/faults", json={"faults": ["hydraulic:error"]}).status_code == 200  # run 1
    recompute(api)  # run 2
    status = api.get("/api/system/status").json()
    assert status["breakers"]["hydraulic"]["state"] == "closed" and status["breakers"]["hydraulic"]["failures"] == 2
    recompute(api)  # run 3: threshold reached
    br = api.get("/api/system/status").json()["breakers"]["hydraulic"]
    assert br["state"] == "open" and br["last_error"] == "RuntimeError"
    assert REGISTRY.get_sample_value("nrw_circuit_open", {"name": "hydraulic"}) == 1
    gul = queue(api)["DMA-GUL-014"]
    hyd = next(f for f in gul["factors"] if f["role"] == "hydraulic")
    assert hyd["status"] == "down" and "F7" in gul["rules_fired"] and gul["review_required"]
    assert api.get("/api/system/status").json()["roles"]["hydraulic"] == "down"

    recompute(api)  # while open: the role is skipped, not called
    hyd = next(f for f in queue(api)["DMA-GUL-014"]["factors"] if f["role"] == "hydraulic")
    assert "circuit open" in hyd["note"]

    api.post("/api/admin/faults", json={"faults": []})  # fault cleared, but the breaker waits for its cooldown
    assert api.get("/api/system/status").json()["roles"]["hydraulic"] == "down"
    time.sleep(1.6)
    recompute(api)  # half-open trial succeeds
    status = api.get("/api/system/status").json()
    assert status["breakers"]["hydraulic"]["state"] == "closed" and status["roles"]["hydraulic"] == "ok"
    assert "F7" not in queue(api)["DMA-GUL-014"]["rules_fired"]
    assert REGISTRY.get_sample_value("nrw_circuit_open", {"name": "hydraulic"}) == 0


def test_breaker_trial_runs_by_itself(api):
    """After the cooldown a recompute is scheduled automatically, so recovery needs no data change."""
    for _ in range(3):
        api.post("/api/admin/faults", json={"faults": ["reports:error"]})
    assert api.get("/api/system/status").json()["breakers"]["reports"]["state"] == "open"
    from app import faults
    from app.db import new_session

    with new_session() as session:  # clear the fault without triggering a recompute
        faults.set_runtime_faults(session, set())
    deadline = time.time() + 5
    while time.time() < deadline:
        st = api.get("/api/system/status").json()
        if st["breakers"]["reports"]["state"] == "closed" and st["roles"]["reports"] == "ok":
            break
        time.sleep(0.2)
    status = api.get("/api/system/status").json()
    assert status["breakers"]["reports"]["state"] == "closed" and status["roles"]["reports"] == "ok"


def test_slow_role_times_out(api):
    from app.config import get_settings

    get_settings().role_timeout_s = 0.3
    try:
        api.post("/api/admin/faults", json={"faults": ["impact:slow"]})
        st = api.get("/api/system/status").json()
        assert st["roles"]["impact"] == "down" and st["breakers"]["impact"]["last_error"] == "timeout after 0.3s"
        imp = next(f for f in queue(api)["DMA-GUL-014"]["factors"] if f["role"] == "impact")
        assert imp["status"] == "down" and "timed out" in (imp["note"] or "")
    finally:
        get_settings().role_timeout_s = 5.0


def test_ranker_error_falls_back_and_logs(api, capsys):
    api.post("/api/admin/faults", json={"faults": ["ranker:error"]})
    q = api.get("/api/queue").json()
    assert q["ranker"] == "fallback-mcda-1.0" and all(it["review_required"] for it in q["items"])
    assert all("F10" in it["rules_fired"] for it in q["items"])
    assert all(it["confidence"]["value"] <= 0.74 for it in q["items"])
    out = capsys.readouterr().out
    events = [json.loads(line) for line in out.splitlines() if line.startswith("{")]
    fb = [e for e in events if e.get("event") == "ranker_fallback"]
    assert fb and fb[-1]["reason"] == "error: RuntimeError" and fb[-1]["level"] == "warning"


def test_fault_mode_validation(api, monkeypatch):
    for bad in (["hydraulic:error", "hydraulic"], ["hydraulic:boom"], ["db"], ["db:slow"]):
        assert api.post("/api/admin/faults", json={"faults": bad}).status_code == 422, bad
    r = api.post("/api/admin/faults", json={"faults": ["temporal:slow", "ranker"]})
    assert r.status_code == 200 and r.json()["by_component"]["temporal"] == "slow"
    assert r.json()["by_component"]["ranker"] == "down"

    from pydantic import ValidationError

    from app.config import Settings

    monkeypatch.setenv("FAULTS", "hydraulic:slow,ranker,db")
    assert Settings().fault_set == {"hydraulic:slow", "ranker", "db"}
    for bad in ("db:error", "foo", "hydraulic:fast"):
        monkeypatch.setenv("FAULTS", bad)
        with pytest.raises(ValidationError):
            Settings()


# --------------------------------------------------------------------------- database read-only (7.6)


def test_db_fault_serves_cached_reads_and_refuses_writes(api):
    from app.obs.metrics import REGISTRY

    case_id = api.get("/api/cases").json()["cases"][0]["case_id"]
    coord = {"X-Actor": "Coordinator-A", "X-Actor-Role": "coordinator"}
    live_case = api.get(f"/api/cases/{case_id}", headers=coord).json()
    assert live_case["allowed_actions"] == ["assign"]
    live_queue = api.get("/api/queue").json()
    assert "read_only" not in live_queue

    assert api.post("/api/admin/db-fault", json={"enabled": True}).json()["injected"] is True
    q = api.get("/api/queue")
    assert q.status_code == 200 and q.headers["X-NRW-Read-Only"]
    body = q.json()
    assert body["read_only"]["reason"].startswith("database unavailable") and body["read_only"]["cached_at"]
    assert [i["dma_id"] for i in body["items"]] == [i["dma_id"] for i in live_queue["items"]]
    cached_case = api.get(f"/api/cases/{case_id}", headers=coord).json()
    assert cached_case["allowed_actions"] == [] and cached_case["read_only"]
    st = api.get("/api/system/status").json()
    assert st["read_only"] and st["db"]["state"] == "ok"  # the cached body predates the outage; read_only says so

    r = api.post(f"/api/cases/{case_id}/transition", headers=coord, json={"action": "assign", "assignee": "CREW-N1"})
    assert r.status_code == 503 and r.json()["detail"]["code"] == "read_only"
    assert api.post("/api/scenarios/b/replay").status_code == 503
    assert api.get("/api/dma/DMA-UTT-011").status_code == 503  # never fetched before: nothing to serve
    assert api.get("/api/admin/db-fault").json()["state"] == "read_only"
    assert REGISTRY.get_sample_value("nrw_db_read_only") == 1
    assert api.get("/healthz").status_code == 200 and api.get("/readyz").status_code == 503
    assert api.get("/metrics").status_code == 200
    # Answers the guard gives itself are counted under their route template, not "unmatched".
    sample = REGISTRY.get_sample_value
    assert sample("http_requests_total", {"method": "POST", "route": "/api/cases/{case_id}/transition", "status": "503"}) >= 1
    assert sample("http_requests_total", {"method": "GET", "route": "/api/queue", "status": "200"}) >= 1
    assert sample("http_requests_total", {"method": "GET", "route": "/api/dma/{dma_id}", "status": "503"}) >= 1

    api.post("/api/admin/db-fault", json={"enabled": False})
    q = api.get("/api/queue").json()
    assert "read_only" not in q
    assert api.get(f"/api/cases/{case_id}", headers=coord).json()["allowed_actions"] == ["assign"]
    assert REGISTRY.get_sample_value("nrw_db_read_only") == 0
    # the refused assign wrote nothing
    assert api.get(f"/api/cases/{case_id}").json()["status"] == "new"


def test_db_fault_switch_off_always_logs_recovery(api, capsys):
    """Regression: switching the fault off reset the breaker, so `db_recovered` was logged only by luck."""
    from app.obs.metrics import REGISTRY

    api.get("/api/queue")
    capsys.readouterr()
    api.post("/api/admin/db-fault", json={"enabled": True})
    api.get("/api/queue")  # cached answer
    api.post("/api/admin/db-fault", json={"enabled": False})
    events = [json.loads(l) for l in capsys.readouterr().out.splitlines() if l.startswith("{")]
    names = [e["event"] for e in events]
    assert "db_fault" in names and "db_recovered" in names
    assert any(e["event"] == "db_recovered" and e.get("reason") == "fault switched off" for e in events)
    # cached answers are counted by route template, not raw path
    assert REGISTRY.get_sample_value("nrw_cached_responses_total", {"route": "/api/queue"}) >= 1
    # switching off twice does not log a second recovery
    api.post("/api/admin/db-fault", json={"enabled": False})
    again = [json.loads(l) for l in capsys.readouterr().out.splitlines() if l.startswith("{")]
    assert not any(e["event"] == "db_recovered" for e in again)


def test_db_fault_uses_snapshot_file_after_restart(api, app_env):
    """The last snapshot is also kept in a JSON file, so a restart while the database is broken still has a queue."""
    from app import dbguard

    snap_file = app_env / "last_snapshot.json"
    assert snap_file.exists()
    saved = json.loads(snap_file.read_text(encoding="utf-8"))
    assert saved["queue"]["snapshot_id"] and saved["status"]["as_of"]
    dbguard.clear_cache()  # memory gone, as after a restart; the file stays
    from app import db

    dbguard.install(db.get_engine(), snap_file)
    dbguard.set_injected(True)
    q = api.get("/api/queue")
    assert q.status_code == 200 and q.json()["read_only"] and len(q.json()["items"]) == 8
    st = api.get("/api/system/status")
    assert st.status_code == 200 and st.json()["read_only"] and st.json()["ranker"] == "learned-hgb-1.0"
    dbguard.set_injected(False)


def test_real_database_error_backs_off_then_recovers(api):
    """A real OperationalError (not the switch) also gives read-only mode, retried with backoff."""
    from sqlalchemy import event

    from app import db, dbguard

    api.get("/api/queue")
    state = {"fail": True}

    def broken(*_a, **_k):
        if state["fail"]:
            import sqlite3

            raise sqlite3.OperationalError("disk I/O error")

    event.listen(db.get_engine(), "before_cursor_execute", broken)
    try:
        assert api.get("/api/queue").json()["read_only"]["reason"] == "database unavailable"
        assert dbguard.BREAKER.state == "open"
        # inside the backoff window the database is not touched at all
        assert api.get("/api/queue").json()["read_only"]["reason"].startswith("database unavailable; retrying")
        state["fail"] = False
        time.sleep(1.1)  # first backoff is 1 s
        assert "read_only" not in api.get("/api/queue").json()
        assert dbguard.BREAKER.state == "closed"
    finally:
        event.remove(db.get_engine(), "before_cursor_execute", broken)


# --------------------------------------------------------------------------- log redaction (7.3)


def test_logs_are_redacted():
    import structlog

    from app.obs.logging import configure_logging, get_logger

    buf = io.StringIO()
    configure_logging("INFO")
    structlog.configure(logger_factory=structlog.PrintLoggerFactory(file=buf))
    try:
        get_logger("test").info("probe", text="Leak near my house call 01712345678", lat=23.756789, lon=90.368123,
                                error="contact ops@example.org or +8801812345678",
                                nested={"note": "secret note", "who": "01912 345678"}, report_id="RPT-1")
        line = json.loads(buf.getvalue().strip().splitlines()[-1])
    finally:
        configure_logging("INFO")
    assert line["text"] == "[redacted 35 chars]"
    assert line["lat"] == 23.757 and line["lon"] == 90.368
    assert "01812345678" not in line["error"] and "[phone]" in line["error"] and "[email]" in line["error"]
    assert line["nested"] == {"note": "[redacted 11 chars]", "who": "[phone]"}
    assert line["report_id"] == "RPT-1"


# --------------------------------------------------------------------------- metrics (7.4)


def test_metrics_exposed(api):
    api.get("/api/queue")
    text = api.get("/metrics").text
    for name in ("http_request_duration_seconds_bucket", "http_requests_total", "nrw_ingest_rows_total",
                 "nrw_fusion_runs_total", "nrw_fusion_duration_seconds_bucket", "nrw_role_up",
                 "nrw_ranker_fallback", "nrw_review_required_items", "nrw_dma_data_age_seconds",
                 "nrw_snapshot_age_seconds", "nrw_circuit_open", "nrw_db_read_only"):
        assert f"\n{name}" in text, name
