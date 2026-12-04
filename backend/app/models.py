"""Database tables (Step 1.4).

Conventions
- Datetimes are naive UTC (see app.timeutil).
- `source` records provenance: original | generated | scenario_a..scenario_e | holdout | public | manual.
- Original rows are never modified by scenarios. Scenario C flag-only overlays go to `dma_flag_overlays`
  so the last known readings keep their original timestamps (trap T7).
- `ground_truth_tag` never lands on operational rows; it goes to `validation_labels`, which the
  intelligence roles must not read (trap T9, enforced by tests/test_safety.py later).
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.timeutil import utcnow

# --------------------------------------------------------------------------- reference data


class Dma(Base):
    __tablename__ = "dma"
    dma_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    zone_code: Mapped[str] = mapped_column(String(8))
    centroid_lat: Mapped[float] = mapped_column(Float)
    centroid_lon: Mapped[float] = mapped_column(Float)
    population_est: Mapped[int | None] = mapped_column(Integer)
    pipe_km_est: Mapped[float | None] = mapped_column(Float)
    parent_dma_id: Mapped[str | None] = mapped_column(String(16))
    geometry: Mapped[dict | None] = mapped_column(JSON)  # GeoJSON geometry
    geometry_generated: Mapped[bool] = mapped_column(Boolean, default=False)
    source: Mapped[str] = mapped_column(String(24), default="original")


class CriticalSite(Base):
    __tablename__ = "critical_sites"
    site_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    name: Mapped[str] = mapped_column(String(160))
    site_type: Mapped[str] = mapped_column(String(16))
    dma_id: Mapped[str] = mapped_column(ForeignKey("dma.dma_id"))
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String(24), default="original")


class Crew(Base):
    __tablename__ = "crews"
    crew_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    crew_name: Mapped[str] = mapped_column(String(120))
    crew_type: Mapped[str] = mapped_column(String(24))
    assignee_role: Mapped[str | None] = mapped_column(String(48))
    shift: Mapped[str] = mapped_column(String(8))
    shift_start: Mapped[datetime] = mapped_column(DateTime)
    shift_end: Mapped[datetime] = mapped_column(DateTime)
    status: Mapped[str] = mapped_column(String(16))
    base_zone_code: Mapped[str | None] = mapped_column(String(8))
    max_jobs_per_shift: Mapped[int | None] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String(24), default="original")


class Landmark(Base):
    __tablename__ = "landmarks"
    landmark_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    landmark: Mapped[str] = mapped_column(String(120))
    aliases: Mapped[list] = mapped_column(JSON, default=list)
    dma_id: Mapped[str] = mapped_column(ForeignKey("dma.dma_id"))
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String(24), default="original")


# --------------------------------------------------------------------------- signals


class DmaMetric(Base):
    __tablename__ = "dma_metrics"
    dma_id: Mapped[str] = mapped_column(ForeignKey("dma.dma_id"), primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime, primary_key=True)
    metered_consumption_kl: Mapped[float] = mapped_column(Float)
    night_flow_kl_h: Mapped[float] = mapped_column(Float)
    inflow_kl: Mapped[float | None] = mapped_column(Float)
    flags: Mapped[list] = mapped_column(JSON, default=list)
    warnings: Mapped[list] = mapped_column(JSON, default=list)  # soft checks, e.g. night-flow invariant
    source: Mapped[str] = mapped_column(String(24), default="original")
    ingest_batch_id: Mapped[int | None] = mapped_column(ForeignKey("ingest_batches.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class DmaFlagOverlay(Base):
    """Flag-only overlays (Scenario C): flags apply from `applies_at`; readings stay as last known."""

    __tablename__ = "dma_flag_overlays"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    dma_id: Mapped[str] = mapped_column(ForeignKey("dma.dma_id"))
    applies_at: Mapped[datetime] = mapped_column(DateTime)
    flags: Mapped[list] = mapped_column(JSON, default=list)
    source: Mapped[str] = mapped_column(String(24))
    ingest_batch_id: Mapped[int | None] = mapped_column(ForeignKey("ingest_batches.id"))
    __table_args__ = (UniqueConstraint("dma_id", "applies_at", "source"),)


class CitizenReport(Base):
    __tablename__ = "citizen_reports"
    report_id: Mapped[str] = mapped_column(String(24), primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime)
    channel: Mapped[str] = mapped_column(String(16))
    text: Mapped[str] = mapped_column(Text)
    language: Mapped[str] = mapped_column(String(8))  # as labelled in the source
    landmark: Mapped[str | None] = mapped_column(String(120))
    dma_id_hint: Mapped[str | None] = mapped_column(String(16))
    lat: Mapped[float | None] = mapped_column(Float)
    lon: Mapped[float | None] = mapped_column(Float)
    duplicate_of: Mapped[str | None] = mapped_column(String(24))
    # Problem type the citizen picked on the web form (no_water, low_pressure, ...). When set, R3 uses it as the
    # intent instead of guessing from the text: the person's own choice is better information than a classifier.
    reported_intent: Mapped[str | None] = mapped_column(String(24))
    # Derived by R3 (citizen reports role)
    detected_language: Mapped[str | None] = mapped_column(String(8))
    resolved_dma_id: Mapped[str | None] = mapped_column(String(16))
    resolution_method: Mapped[str | None] = mapped_column(String(24))
    needs_review: Mapped[bool] = mapped_column(Boolean, default=False)
    intent: Mapped[str | None] = mapped_column(String(24))
    dedup_of: Mapped[str | None] = mapped_column(String(24))
    cluster_id: Mapped[str | None] = mapped_column(String(32))
    source: Mapped[str] = mapped_column(String(24), default="original")
    ingest_batch_id: Mapped[int | None] = mapped_column(ForeignKey("ingest_batches.id"))


class WorkOrder(Base):
    __tablename__ = "work_orders"
    wo_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    dma_id: Mapped[str] = mapped_column(ForeignKey("dma.dma_id"))
    opened_at: Mapped[datetime] = mapped_column(DateTime)
    type: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16))
    priority_hint: Mapped[str | None] = mapped_column(String(8))
    sla_hours_remaining: Mapped[float | None] = mapped_column(Float)
    assignee_role: Mapped[str | None] = mapped_column(String(48))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime)
    resolution_code: Mapped[str | None] = mapped_column(String(48))
    notes: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(24), default="original")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class PressureEvent(Base):
    __tablename__ = "pressure_events"
    event_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    dma_id: Mapped[str] = mapped_column(ForeignKey("dma.dma_id"))
    ts_start: Mapped[datetime] = mapped_column(DateTime)
    ts_end: Mapped[datetime | None] = mapped_column(DateTime)
    severity: Mapped[str] = mapped_column(String(8))
    pressure_kpa: Mapped[float] = mapped_column(Float)
    sensor_id: Mapped[str | None] = mapped_column(String(24))
    feed_status: Mapped[str | None] = mapped_column(String(8))
    source: Mapped[str] = mapped_column(String(24), default="original")


class Sensor(Base):
    """Pressure feed state per sensor (Scenario C)."""

    __tablename__ = "sensors"
    sensor_id: Mapped[str] = mapped_column(String(24), primary_key=True)
    dma_id: Mapped[str] = mapped_column(ForeignKey("dma.dma_id"))
    feed_status: Mapped[str] = mapped_column(String(8))
    last_live_at: Mapped[datetime | None] = mapped_column(DateTime)
    source: Mapped[str] = mapped_column(String(24), default="original")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class ValidationLabel(Base):
    """Offline-validation labels only. Intelligence roles must never read this table."""

    __tablename__ = "validation_labels"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    entity: Mapped[str] = mapped_column(String(24))  # e.g. dma_metrics
    entity_key: Mapped[str] = mapped_column(String(64))  # e.g. DMA-GUL-014|2025-12-01T00:00:00Z
    label: Mapped[str] = mapped_column(String(48))
    source: Mapped[str] = mapped_column(String(24))
    __table_args__ = (UniqueConstraint("entity", "entity_key", "source"),)


# --------------------------------------------------------------------------- ingest bookkeeping


class IngestBatch(Base):
    __tablename__ = "ingest_batches"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(32))
    source: Mapped[str] = mapped_column(String(24))
    filename: Mapped[str | None] = mapped_column(String(200))
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    rows_total: Mapped[int] = mapped_column(Integer, default=0)
    rows_accepted: Mapped[int] = mapped_column(Integer, default=0)
    rows_rejected: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(16), default="running")


class IngestRejection(Base):
    __tablename__ = "ingest_rejections"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("ingest_batches.id"))
    row_number: Mapped[int] = mapped_column(Integer)  # 1-based data row (header excluded)
    field: Mapped[str | None] = mapped_column(String(48))
    reason: Mapped[str] = mapped_column(Text)
    raw: Mapped[dict | None] = mapped_column(JSON)  # redacted copy of the row
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


# --------------------------------------------------------------------------- cases


class Case(Base):
    __tablename__ = "cases"
    case_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    dma_id: Mapped[str] = mapped_column(ForeignKey("dma.dma_id"))
    status: Mapped[str] = mapped_column(String(16), default="new")
    owner: Mapped[str | None] = mapped_column(String(64))
    owner_role: Mapped[str | None] = mapped_column(String(32))
    assignee: Mapped[str | None] = mapped_column(String(64))  # crew_id
    assignee_role: Mapped[str | None] = mapped_column(String(48))
    next_step: Mapped[str | None] = mapped_column(String(32))
    priority_at_open: Mapped[float | None] = mapped_column(Float)
    review_required_at_open: Mapped[bool] = mapped_column(Boolean, default=False)
    linked_wo_ids: Mapped[list] = mapped_column(JSON, default=list)
    linked_report_ids: Mapped[list] = mapped_column(JSON, default=list)
    resolution_code: Mapped[str | None] = mapped_column(String(48))
    opened_at: Mapped[datetime] = mapped_column(DateTime)  # simulated clock (AS_OF)
    updated_at: Mapped[datetime] = mapped_column(DateTime)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime)


class CaseAudit(Base):
    """Append-only audit trail. Rows are never updated or deleted."""

    __tablename__ = "case_audit"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.case_id"))
    at: Mapped[datetime] = mapped_column(DateTime)  # simulated clock (AS_OF)
    recorded_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)  # wall clock
    actor: Mapped[str] = mapped_column(String(64))
    actor_role: Mapped[str] = mapped_column(String(32))
    action: Mapped[str] = mapped_column(String(32))
    from_status: Mapped[str | None] = mapped_column(String(16))
    to_status: Mapped[str | None] = mapped_column(String(16))
    note: Mapped[str | None] = mapped_column(Text)
    override: Mapped[bool] = mapped_column(Boolean, default=False)
    snapshot_id: Mapped[int | None] = mapped_column(Integer)
    policy_version: Mapped[str | None] = mapped_column(String(24))
    details: Mapped[dict | None] = mapped_column(JSON)


# --------------------------------------------------------------------------- outputs and state


class Snapshot(Base):
    """One fused, ranked queue. GET /api/queue serves the latest row only."""

    __tablename__ = "snapshots"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    as_of: Mapped[datetime] = mapped_column(DateTime)
    policy_version: Mapped[str] = mapped_column(String(24))
    ranker: Mapped[str] = mapped_column(String(32))
    payload: Mapped[dict] = mapped_column(JSON)  # QueueResponse as JSON


class Event(Base):
    """Operational event log (fusion decisions, case events, ingest) for audit and debugging."""

    __tablename__ = "events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    kind: Mapped[str] = mapped_column(String(32))
    dma_id: Mapped[str | None] = mapped_column(String(16))
    payload: Mapped[dict | None] = mapped_column(JSON)


class AppState(Base):
    """Small key/value store: simulated clock, global ingest status, active faults."""

    __tablename__ = "app_state"
    key: Mapped[str] = mapped_column(String(48), primary_key=True)
    value: Mapped[str] = mapped_column(Text)


EXPECTED_TABLES = {
    "dma", "critical_sites", "crews", "landmarks", "dma_metrics", "dma_flag_overlays", "citizen_reports",
    "work_orders", "pressure_events", "sensors", "validation_labels", "ingest_batches", "ingest_rejections",
    "cases", "case_audit", "snapshots", "events", "app_state",
}
