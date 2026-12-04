"""Phase 2: ingest, validation, rejection, provenance, generated history (plan §8.1)."""
from __future__ import annotations

from datetime import date

from sqlalchemy import func, inspect, select

from app.ingest.normalize import coerce_row
from app.ingest.service import ingest_document, ingest_file, ingest_records
from app.models import (
    CitizenReport, Crew, CriticalSite, Dma, DmaMetric, IngestRejection, Landmark, PressureEvent, Sensor,
    ValidationLabel, WorkOrder,
)
from app.obs.metrics import REGISTRY
from app.obs.redact import redact_row, redact_text
from tests.conftest import DATA_DIR


def _count(session, model, *where) -> int:
    return session.scalar(select(func.count()).select_from(model).where(*where)) or 0


# --------------------------------------------------------------------------- baseline


def test_baseline_counts(session):
    assert _count(session, Dma) == 8
    assert _count(session, DmaMetric, DmaMetric.source == "original") == 17
    assert _count(session, CitizenReport) == 5
    assert _count(session, WorkOrder) == 4
    assert _count(session, PressureEvent) == 3
    assert _count(session, CriticalSite) == 5
    assert _count(session, Crew) == 5
    assert _count(session, Landmark) == 8
    assert _count(session, IngestRejection) == 0
    sensors = session.scalars(select(Sensor)).all()
    assert {s.sensor_id for s in sensors} == {"SNS-GUL-14A", "SNS-MDP-07B", "SNS-DHN-03"}
    assert all(s.feed_status == "live" and s.last_live_at is None for s in sensors)


def test_geometry_original_and_generated(session):
    dmas = session.scalars(select(Dma)).all()
    original = {d.dma_id for d in dmas if d.geometry and not d.geometry_generated}
    generated = {d.dma_id for d in dmas if d.geometry and d.geometry_generated}
    assert original == {"DMA-GUL-014", "DMA-MDP-007"}
    assert len(generated) == 6 and not (original & generated)


def test_landmark_aliases_split(session):
    lm = session.get(Landmark, {"landmark_id": "LM-001"})
    assert "বেড়িবাঁধ" in lm.aliases and "Beribadh" in lm.aliases and len(lm.aliases) == 7


# --------------------------------------------------------------------------- traps T1, T2, T9


def test_flags_split_null_and_bangla_digits():
    schema = {"properties": {"data_quality_flags": {"type": "array"}, "night_flow_kl_h": {"type": "number"},
                             "assignee_role": {"type": ["string", "null"]}, "max_jobs_per_shift": {"type": "integer"}}}
    row = coerce_row({"data_quality_flags": "stale|estimated", "night_flow_kl_h": "১২.৫",
                      "assignee_role": "null", "max_jobs_per_shift": "2", "extra": " x "}, schema)
    assert row == {"data_quality_flags": ["stale", "estimated"], "night_flow_kl_h": 12.5,
                   "max_jobs_per_shift": 2, "extra": "x"}
    assert coerce_row({"night_flow_kl_h": "abc"}, schema) == {"night_flow_kl_h": "abc"}  # schema reports the type error


def test_null_assignee_role_stored_as_none(session):
    assert session.get(WorkOrder, {"wo_id": "WO-9100"}).assignee_role is None
    assert session.get(WorkOrder, {"wo_id": "WO-9155"}).assignee_role is None
    assert session.get(WorkOrder, {"wo_id": "WO-8831"}).assignee_role == "crew_lead_night"


def test_ground_truth_never_on_operational_rows(session):
    columns = {c["name"] for c in inspect(session.get_bind()).get_columns("dma_metrics")}
    assert "ground_truth_tag" not in columns
    labels = {(l.entity_key, l.label) for l in session.scalars(
        select(ValidationLabel).where(ValidationLabel.source == "original"))}
    assert labels == {
        ("DMA-GUL-014|2025-12-01T00:00:00Z", "physical_leak_onset"),
        ("DMA-DHN-003|2025-11-30T00:00:00Z", "billing_batch_artifact"),
        ("DMA-MDP-007|2025-11-29T00:00:00Z", "heat_demand_surge"),
        ("DMA-MDP-007|2025-11-30T00:00:00Z", "physical_leak_onset"),
        ("DMA-MDP-007|2025-12-01T00:00:00Z", "physical_leak_onset"),
    }


# --------------------------------------------------------------------------- rejection (T10, T12, T13)


def _rejection_total() -> float:
    return sum(s.value for m in REGISTRY.collect() if m.name == "nrw_ingest_rejections"
               for s in m.samples if s.name.endswith("_total") and s.labels.get("kind") == "dma_metrics")


def test_invalid_ingest_rejects_all_six_with_reasons(session):
    before_rows = _count(session, DmaMetric)
    before_metric = _rejection_total()
    result = ingest_file(session, "dma_metrics", DATA_DIR / "samples" / "invalid_ingest.csv", source="invalid_test")
    assert (result.rows_total, result.accepted, result.rejected) == (6, 0, 6)
    assert [(r["row"], r["field"], r["code"]) for r in result.rejections] == [
        (1, "metered_consumption_kl", "below_minimum"),
        (2, "ts", "invalid_format"),
        (3, "dma_id", "unknown_dma"),
        (4, "data_quality_flags", "invalid_enum"),
        (5, "metered_consumption_kl", "invalid_type"),
        (6, "dma_id", "missing_required"),
    ]
    assert _count(session, DmaMetric) == before_rows  # nothing stored
    assert _count(session, IngestRejection, IngestRejection.batch_id == result.batch_id) == 6
    assert _rejection_total() - before_metric == 6


def test_reingest_is_idempotent(session):
    before = _count(session, DmaMetric)
    value_before = session.get(DmaMetric, {"dma_id": "DMA-GUL-014", "ts": _d(2025, 12, 1)}).night_flow_kl_h
    result = ingest_file(session, "dma_metrics", DATA_DIR / "samples" / "dma_metrics.csv", source="original")
    assert (result.accepted, result.rejected) == (17, 0)
    assert _count(session, DmaMetric) == before
    assert session.get(DmaMetric, {"dma_id": "DMA-GUL-014", "ts": _d(2025, 12, 1)}).night_flow_kl_h == value_before


def test_original_rows_never_overwritten(session):
    row = {"dma_id": "DMA-GUL-014", "ts": "2025-12-01T00:00:00Z", "metered_consumption_kl": "1",
           "night_flow_kl_h": "1", "inflow_kl": "2", "data_quality_flags": "ok"}
    result = ingest_records(session, "dma_metrics", [row], source="upload")
    assert result.rejected == 1 and result.rejections[0]["code"] == "would_overwrite_original"
    assert session.get(DmaMetric, {"dma_id": "DMA-GUL-014", "ts": _d(2025, 12, 1)}).night_flow_kl_h == 21.5


def test_unknown_report_hint_is_warning_not_rejection(session):
    row = {"report_id": "RPT-T1", "ts": "2025-12-01T10:00:00Z", "channel": "app", "text": "pani nai",
           "language": "mixed", "dma_id_hint": "DMA-XXX-999"}
    result = ingest_records(session, "citizen_reports", [row], source="upload")
    assert (result.accepted, result.rejected) == (1, 0)
    assert result.warnings[0]["code"] == "unknown_dma_hint"
    assert session.get(CitizenReport, {"report_id": "RPT-T1"}).dma_id_hint is None


def test_feed_status_rejects_unknown_dma_element_only(session):
    doc = {"global_ingest_status": "degraded",
           "sensors": [{"sensor_id": "SNS-X", "dma_id": "DMA-XXX-999", "feed_status": "stale",
                        "last_live_at": "2025-12-01T10:00:00Z"},
                       {"sensor_id": "SNS-DHN-03", "dma_id": "DMA-DHN-003", "feed_status": "live",
                        "last_live_at": "2025-12-01T18:00:00Z"}],
           "dma_metric_overlay": []}
    result = ingest_document(session, "pressure_feed_status", doc, source="upload")
    assert (result.rows_total, result.accepted, result.rejected) == (2, 1, 1)
    assert result.rejections[0]["code"] == "unknown_dma"


def test_wo_update_for_unknown_wo_is_rejected(session):
    result = ingest_document(session, "work_order_update", {"wo_id": "WO-0000", "status": "closed"}, source="upload")
    assert result.rejected == 1 and result.rejections[0]["code"] == "unknown_wo"


def test_invalid_document_rejected(session):
    result = ingest_document(session, "work_order_update", {"wo_id": "WO-8831", "status": "done"}, source="upload")
    assert result.rejected == 1 and result.rejections[0]["code"] == "invalid_enum"


# --------------------------------------------------------------------------- generated history (Step 2.4)


def test_generated_history_shape(session):
    gen = session.scalars(select(DmaMetric).where(DmaMetric.source == "generated")).all()
    assert len(gen) == 3 * 35 + 5 * 38
    for dma_id in session.scalars(select(Dma.dma_id)):
        days = _count(session, DmaMetric, DmaMetric.dma_id == dma_id)
        first_original = session.scalar(select(func.min(DmaMetric.ts)).where(
            DmaMetric.dma_id == dma_id, DmaMetric.source == "original"))
        before = _count(session, DmaMetric, DmaMetric.dma_id == dma_id, DmaMetric.ts < first_original)
        assert days >= 36 and before >= 28, dma_id
    assert all(m.night_flow_kl_h < m.inflow_kl / 24 for m in gen)
    assert _count(session, ValidationLabel, ValidationLabel.source == "generated") == len(gen)


def test_generated_billing_event_has_artifact_signature(session):
    rows = session.scalars(select(DmaMetric).where(DmaMetric.ts == _d(2025, 10, 31))).all()
    assert len(rows) == 8
    for m in rows:
        assert m.flags == ["billing_batch"]
        assert m.metered_consumption_kl > m.inflow_kl  # negative apparent loss


def test_generated_leak_raises_night_flow(session):
    def nf(day):
        return session.get(DmaMetric, {"dma_id": "DMA-UTT-011", "ts": day}).night_flow_kl_h

    assert nf(_d(2025, 11, 8)) > 1.15 * nf(_d(2025, 11, 2))
    assert nf(_d(2025, 11, 14)) < 1.08 * nf(_d(2025, 11, 2))  # repaired


def test_generator_is_deterministic_and_never_overwrites(client):
    from app import db
    from app.datagen.generate_history import generate_history
    from app.ingest.seed import load_baseline

    with db.new_session() as s:
        load_baseline(s, DATA_DIR)
        first, second = generate_history(s), generate_history(s)
        assert first == second and len(first) == 295
        original_days = {(m.dma_id, m.ts.date()) for m in s.scalars(select(DmaMetric))}
        assert not {(r["dma_id"], date.fromisoformat(r["ts"][:10])) for r in first} & original_days


# --------------------------------------------------------------------------- redaction


def test_redaction():
    assert redact_text("call me 01712345678 now") == "call me [phone] now"
    assert redact_text("x" * 60).endswith("…") and len(redact_text("x" * 60)) == 41
    assert redact_row({"text": "mail a@b.com", "lat": 23.756812, "dma_id": "DMA-GUL-014"}) == {
        "text": "mail [email]", "lat": 23.757, "dma_id": "DMA-GUL-014"}


# --------------------------------------------------------------------------- HTTP ingest


def test_upload_api_rejects_and_lists(seeded_client):
    content = (DATA_DIR / "samples" / "invalid_ingest.csv").read_bytes()
    r = seeded_client.post("/api/ingest/dma_metrics", files={"file": ("invalid_ingest.csv", content, "text/csv")})
    assert r.status_code == 200
    body = r.json()
    assert (body["accepted"], body["rejected"], body["source"]) == (0, 6, "upload")
    rej = seeded_client.get(f"/api/ingest/rejections?batch_id={body['batch_id']}").json()
    assert len(rej) == 6 and {x["row"] for x in rej} == {1, 2, 3, 4, 5, 6}
    batches = seeded_client.get("/api/ingest/batches").json()
    assert batches[0]["id"] == body["batch_id"] and batches[0]["rejected"] == 6


def test_upload_api_errors(seeded_client):
    assert seeded_client.post("/api/ingest/teleport", files={"file": ("x.csv", b"a\n1", "text/csv")}).status_code == 404
    r = seeded_client.post("/api/ingest/work_order_update", files={"file": ("x.csv", b"wo_id\nWO-1", "text/csv")})
    assert r.status_code == 400
    r = seeded_client.post("/api/ingest/work_order_update", files={"file": ("x.json", b"{bad", "application/json")})
    assert r.status_code == 400


def _d(y, m, d):
    from datetime import datetime

    return datetime(y, m, d)
