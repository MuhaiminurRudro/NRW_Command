"""Phase 1: the frozen queue contract and its guardrails."""
from __future__ import annotations

import copy
import json

import pytest
from pydantic import ValidationError

from app.contracts import QueueResponse, band_for
from tests.conftest import MOCK_QUEUE


@pytest.fixture
def mock_payload() -> dict:
    if not MOCK_QUEUE.exists():
        pytest.skip("frontend mock not present (container run)")
    return json.loads(MOCK_QUEUE.read_text(encoding="utf-8"))


def test_frontend_mock_matches_contract(mock_payload):
    queue = QueueResponse.model_validate(mock_payload)
    assert queue.mock is True
    assert [i.dma_id for i in queue.items] == ["DMA-MDP-007", "DMA-GUL-014", "DMA-DHN-003", "DMA-JTR-002"]
    patterns = {p for item in queue.items for p in item.patterns}
    assert {"physical_loss", "report_driven_suspicion", "billing_artifact"} <= patterns


def test_mock_shows_case_ownership(mock_payload):
    gul = QueueResponse.model_validate(mock_payload).items[1]
    assert gul.case is not None
    assert (gul.case.owner, gul.case.assignee, gul.case.status) == ("Coordinator-A", "CREW-N1", "acknowledged")


@pytest.mark.parametrize("value,band", [(0.9, "high"), (0.75, "high"), (0.74, "medium"), (0.45, "medium"), (0.44, "low"), (0.0, "low")])
def test_band_thresholds(value, band):
    assert band_for(value) == band


def test_band_must_match_value(mock_payload):
    bad = copy.deepcopy(mock_payload)
    bad["items"][0]["confidence"]["band"] = "low"  # value 0.81 is high
    with pytest.raises(ValidationError, match="does not match"):
        QueueResponse.model_validate(bad)


def test_high_confidence_forbidden_when_a_role_is_degraded(mock_payload):
    bad = copy.deepcopy(mock_payload)
    gul = bad["items"][1]  # hydraulic role degraded (stale feed)
    gul["confidence"] = {"value": 0.9, "band": "high", "drivers": []}
    with pytest.raises(ValidationError, match="high confidence is not allowed"):
        QueueResponse.model_validate(bad)


def test_unknown_fields_and_patterns_rejected(mock_payload):
    bad = copy.deepcopy(mock_payload)
    bad["items"][0]["patterns"] = ["theft_confirmed"]
    with pytest.raises(ValidationError):
        QueueResponse.model_validate(bad)
    bad = copy.deepcopy(mock_payload)
    bad["items"][0]["surprise"] = 1
    with pytest.raises(ValidationError):
        QueueResponse.model_validate(bad)


def test_ranks_must_be_sequential(mock_payload):
    bad = copy.deepcopy(mock_payload)
    bad["items"][1]["rank"] = 5
    with pytest.raises(ValidationError, match="ranks must be"):
        QueueResponse.model_validate(bad)


def test_queue_endpoint_serves_latest_snapshot(client, mock_payload):
    """Round trip: a stored snapshot is served by /api/queue in contract shape."""
    from app import db
    from app.models import Snapshot
    from app.timeutil import parse_utc

    with db.new_session() as s:
        s.add(Snapshot(as_of=parse_utc(mock_payload["as_of"]), policy_version="fusion-1.0.0",
                       ranker="learned-hgb-1.0", payload={**mock_payload, "role_status": {"temporal": "ok"}}))
        s.commit()
    body = client.get("/api/queue").json()
    assert body["snapshot_id"] == 1
    assert len(body["items"]) == 4
    status = client.get("/api/system/status").json()
    assert status["ranker"] == "learned-hgb-1.0"
    assert status["roles"]["temporal"] == "ok"
    assert status["roles"]["hydraulic"] == "not_loaded"
