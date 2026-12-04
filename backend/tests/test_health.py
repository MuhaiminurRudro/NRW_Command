"""Phase 1: API shell, health, metrics, system status, empty queue."""
from __future__ import annotations

from app.versions import POLICY_VERSION


def test_healthz(client):
    r = client.get("/healthz")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
    assert r.headers["X-Policy-Version"] == POLICY_VERSION


def test_readyz_checks_db_and_data_pack(client):
    r = client.get("/readyz")
    assert r.status_code == 200, r.json()
    body = r.json()
    assert body["checks"] == {"database": "ok", "data_pack": "ok"}
    assert body["snapshot"] == {"id": None, "created_at": None, "age_seconds": None}


def test_readyz_fails_without_data_pack(app_env, monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from app.config import get_settings
    from app.main import create_app

    monkeypatch.setenv("DATA_DIR", str(tmp_path / "missing"))
    get_settings.cache_clear()
    with TestClient(create_app()) as c:
        r = c.get("/readyz")
    assert r.status_code == 503
    assert r.json()["checks"]["data_pack"] == "missing"


def test_metrics_exposes_http_and_nrw_series(client):
    client.get("/healthz")
    text = client.get("/metrics").text
    assert "http_request_duration_seconds_bucket" in text
    assert 'route="/healthz"' in text
    for name in ("nrw_ingest_rows_total", "nrw_fusion_duration_seconds", "nrw_snapshot_age_seconds"):
        assert name in text


def test_system_status_defaults(client):
    body = client.get("/api/system/status").json()
    assert body["as_of"] == "2025-12-01T18:30:00Z"
    assert body["as_of_dhaka"] == "2025-12-02 00:30"
    assert body["global_ingest_status"] == "unknown"
    assert body["roles"] == {r: "not_loaded" for r in ("temporal", "hydraulic", "reports", "impact")}
    assert body["ranker"] == "none"
    assert body["policy_version"] == POLICY_VERSION
    assert body["admin_protected"] is False
    assert body["scenarios_applied"] == []


def test_empty_queue_before_any_snapshot(client):
    r = client.get("/api/queue")
    assert r.status_code == 200
    body = r.json()
    assert body["snapshot_id"] is None
    assert body["items"] == []
    assert body["mock"] is False
    assert body["as_of"] == "2025-12-01T18:30:00Z"


def test_bad_settings_are_rejected(monkeypatch):
    import pytest
    from pydantic import ValidationError

    from app.config import Settings

    with pytest.raises(ValidationError):
        Settings(as_of="not-a-timestamp")
    with pytest.raises(ValidationError):
        Settings(faults="hydraulic,teleport")
    assert Settings(faults="Hydraulic, ranker").fault_set == {"hydraulic", "ranker"}
