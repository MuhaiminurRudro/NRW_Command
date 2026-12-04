"""Ingest service (plan Steps 2.1–2.2): normalise → validate → reject+log or upsert with provenance.

Every row is checked against the provided JSON schema (with date-time format checking), then
referential rules (dma_id in dma_master, wo_id exists). Rejected rows go to `ingest_rejections`,
a structured log line and a Prometheus counter; accepted rows are upserted by natural key.

Guarantees
- Original Data_Pack rows are never overwritten by generated, scenario or uploaded rows.
- `ground_truth_tag` is moved to `validation_labels` and never stored on operational rows (T9).
- Re-ingesting the same file is idempotent.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.ingest.loaders import read_csv, read_json
from app.ingest.normalize import coerce_row, split_pipe
from app.ingest.validate import RowError, load_schema, schema_errors
from app.models import (
    CitizenReport,
    CriticalSite,
    Crew,
    Dma,
    DmaFlagOverlay,
    DmaMetric,
    Event,
    IngestBatch,
    IngestRejection,
    Landmark,
    PressureEvent,
    Sensor,
    ValidationLabel,
    WorkOrder,
)
from app.obs.logging import get_logger
from app.obs.metrics import INGEST_REJECTIONS, INGEST_ROWS
from app.cases.service import wo_sync
from app.obs.redact import redact_row
from app.state import GLOBAL_INGEST_STATUS, set_value
from app.timeutil import iso_z, parse_utc, utcnow

log = get_logger("ingest")
# Problem types a citizen can pick on the web form (optional `reported_intent` column; anything else is ignored).
REPORTED_INTENTS = {"no_water", "low_pressure", "visible_leak", "dirty_water", "waterlogging", "other"}


class RowConflict(Exception):
    def __init__(self, field: str | None, code: str, message: str):
        super().__init__(message)
        self.error = RowError(field, code, message)


@dataclass
class IngestResult:
    batch_id: int
    kind: str
    source: str
    filename: str | None
    rows_total: int = 0
    accepted: int = 0
    rejected: int = 0
    rejections: list[dict] = field(default_factory=list)
    warnings: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class _Ctx:
    session: Session
    kind: str
    source: str
    batch_id: int
    known_dmas: set[str]
    result: IngestResult
    row_number: int = 0

    def warn(self, code: str, message: str) -> None:
        self.result.warnings.append({"row": self.row_number, "code": code, "message": message})
        log.info("ingest_warning", kind=self.kind, source=self.source, row=self.row_number, code=code, message=message)


# --------------------------------------------------------------------------- helpers


def _upsert(session: Session, model, pk: dict, values: dict):
    obj = session.get(model, pk)
    if obj is None:
        obj = model(**pk, **values)
        session.add(obj)
        return obj, True
    for key, value in values.items():
        setattr(obj, key, value)
    return obj, False


def _opt_ts(value: Any):
    return parse_utc(value) if value else None


def _label(ctx: _Ctx, entity: str, key: str, label: str) -> None:
    existing = ctx.session.scalars(
        select(ValidationLabel).where(
            ValidationLabel.entity == entity, ValidationLabel.entity_key == key, ValidationLabel.source == ctx.source
        )
    ).first()
    if existing is None:
        ctx.session.add(ValidationLabel(entity=entity, entity_key=key, label=label, source=ctx.source))
    else:
        existing.label = label


def _check_dma(row: dict, ctx: _Ctx, fld: str = "dma_id") -> list[RowError]:
    value = row.get(fld)
    if value is not None and value not in ctx.known_dmas:
        return [RowError(fld, "unknown_dma", f"{fld} '{value}' is not in dma_master")]
    return []


# --------------------------------------------------------------------------- per-kind apply functions


def _apply_dma_master(row: dict, ctx: _Ctx) -> None:
    _upsert(ctx.session, Dma, {"dma_id": row["dma_id"]}, {
        "name": row["name"], "zone_code": row["zone_code"],
        "centroid_lat": row["centroid_lat"], "centroid_lon": row["centroid_lon"],
        "population_est": row.get("population_est"), "pipe_km_est": row.get("pipe_km_est"),
        "parent_dma_id": row.get("parent_dma_id"), "source": ctx.source,
    })
    ctx.known_dmas.add(row["dma_id"])


def _apply_metric(row: dict, ctx: _Ctx) -> None:
    dma_id, ts = row["dma_id"], parse_utc(row["ts"])
    existing = ctx.session.get(DmaMetric, {"dma_id": dma_id, "ts": ts})
    if existing is not None and existing.source == "original" and ctx.source != "original":
        raise RowConflict("ts", "would_overwrite_original",
                          f"an original reading exists for {dma_id} at {iso_z(ts)}; original rows are never modified")
    nf, inflow = row["night_flow_kl_h"], row.get("inflow_kl")
    warnings: list[str] = []
    if inflow is not None and nf >= inflow / 24:
        warnings.append("night_flow_not_below_avg_hourly_inflow")
        ctx.warn("night_flow_invariant", f"night_flow_kl_h {nf} >= inflow_kl/24 ({inflow / 24:.2f})")
    _upsert(ctx.session, DmaMetric, {"dma_id": dma_id, "ts": ts}, {
        "metered_consumption_kl": row["metered_consumption_kl"], "night_flow_kl_h": nf, "inflow_kl": inflow,
        "flags": row["data_quality_flags"], "warnings": warnings, "source": ctx.source, "ingest_batch_id": ctx.batch_id,
    })
    if row.get("ground_truth_tag"):
        _label(ctx, "dma_metrics", f"{dma_id}|{iso_z(ts)}", row["ground_truth_tag"])


def _apply_report(row: dict, ctx: _Ctx) -> None:
    hint = row.get("dma_id_hint")
    if hint is not None and hint not in ctx.known_dmas:
        ctx.warn("unknown_dma_hint", f"dma_id_hint '{hint}' is not in dma_master; location will be resolved from text")
        hint = None
    _upsert(ctx.session, CitizenReport, {"report_id": row["report_id"]}, {
        "ts": parse_utc(row["ts"]), "channel": row["channel"], "text": row["text"], "language": row["language"],
        "landmark": row.get("landmark"), "dma_id_hint": hint, "lat": row.get("lat"), "lon": row.get("lon"),
        "duplicate_of": row.get("duplicate_of"), "source": ctx.source, "ingest_batch_id": ctx.batch_id,
        "reported_intent": row.get("reported_intent") if row.get("reported_intent") in REPORTED_INTENTS else None,
    })


def _apply_work_order(row: dict, ctx: _Ctx) -> None:
    _upsert(ctx.session, WorkOrder, {"wo_id": row["wo_id"]}, {
        "dma_id": row["dma_id"], "opened_at": parse_utc(row["opened_at"]), "type": row["type"], "status": row["status"],
        "priority_hint": row.get("priority_hint"), "sla_hours_remaining": row.get("sla_hours_remaining"),
        "assignee_role": row.get("assignee_role"), "closed_at": _opt_ts(row.get("closed_at")),
        "resolution_code": row.get("resolution_code"), "notes": row.get("notes"), "source": ctx.source,
    })


def _apply_pressure_event(row: dict, ctx: _Ctx) -> None:
    _upsert(ctx.session, PressureEvent, {"event_id": row["event_id"]}, {
        "dma_id": row["dma_id"], "ts_start": parse_utc(row["ts_start"]), "ts_end": _opt_ts(row.get("ts_end")),
        "severity": row["severity"], "pressure_kpa": row["pressure_kpa"], "sensor_id": row.get("sensor_id"),
        "feed_status": row.get("feed_status"), "source": ctx.source,
    })
    sensor_id = row.get("sensor_id")
    if sensor_id and ctx.session.get(Sensor, {"sensor_id": sensor_id}) is None:
        # Baseline assumption (documented): a "live" feed in pressure_events is reporting continuously,
        # so last_live_at stays empty until a feed-status file (Scenario C) says otherwise.
        ctx.session.add(Sensor(sensor_id=sensor_id, dma_id=row["dma_id"], feed_status=row.get("feed_status") or "live",
                               last_live_at=None, source=ctx.source))


def _apply_site(row: dict, ctx: _Ctx) -> None:
    _upsert(ctx.session, CriticalSite, {"site_id": row["site_id"]}, {
        "name": row["name"], "site_type": row["site_type"], "dma_id": row["dma_id"],
        "lat": row["lat"], "lon": row["lon"], "source": ctx.source,
    })


def _apply_crew(row: dict, ctx: _Ctx) -> None:
    _upsert(ctx.session, Crew, {"crew_id": row["crew_id"]}, {
        "crew_name": row["crew_name"], "crew_type": row["crew_type"], "assignee_role": row.get("assignee_role"),
        "shift": row["shift"], "shift_start": parse_utc(row["shift_start"]), "shift_end": parse_utc(row["shift_end"]),
        "status": row["status"], "base_zone_code": row.get("base_zone_code"),
        "max_jobs_per_shift": row.get("max_jobs_per_shift"), "source": ctx.source,
    })


def _apply_landmark(row: dict, ctx: _Ctx) -> None:
    _upsert(ctx.session, Landmark, {"landmark_id": row["landmark_id"]}, {
        "landmark": row["landmark"], "aliases": split_pipe(row["aliases"]), "dma_id": row["dma_id"],
        "lat": row["lat"], "lon": row["lon"], "source": ctx.source,
    })


@dataclass(frozen=True)
class KindSpec:
    schema: str
    apply: Callable[[dict, _Ctx], None]
    ref_check: Callable[[dict, _Ctx], list[RowError]] = lambda row, ctx: []


TABULAR_KINDS: dict[str, KindSpec] = {
    "dma_master": KindSpec("dma_master", _apply_dma_master),
    "dma_metrics": KindSpec("dma_metrics", _apply_metric, _check_dma),
    "citizen_reports": KindSpec("citizen_reports", _apply_report),
    "work_orders": KindSpec("work_orders", _apply_work_order, _check_dma),
    "pressure_events": KindSpec("pressure_events", _apply_pressure_event, _check_dma),
    "critical_sites": KindSpec("critical_sites", _apply_site, _check_dma),
    "crews": KindSpec("crews", _apply_crew),
    "landmark_gazetteer": KindSpec("landmark_gazetteer", _apply_landmark, _check_dma),
}
DOCUMENT_KINDS = {"pressure_feed_status", "work_order_update"}
ALL_KINDS = set(TABULAR_KINDS) | DOCUMENT_KINDS


# --------------------------------------------------------------------------- batch machinery


def _start(session: Session, kind: str, source: str, filename: str | None) -> _Ctx:
    batch = IngestBatch(kind=kind, source=source, filename=filename)
    session.add(batch)
    session.flush()
    known = set(session.scalars(select(Dma.dma_id)))
    result = IngestResult(batch_id=batch.id, kind=kind, source=source, filename=filename)
    return _Ctx(session=session, kind=kind, source=source, batch_id=batch.id, known_dmas=known, result=result)


def _reject(ctx: _Ctx, errors: list[RowError], raw: Any) -> None:
    primary = errors[0]
    reason = "; ".join(e.message for e in errors)
    safe_raw = redact_row(raw) if isinstance(raw, dict) else None
    ctx.session.add(IngestRejection(batch_id=ctx.batch_id, row_number=ctx.row_number, field=primary.field,
                                    reason=reason, raw=safe_raw))
    ctx.result.rejected += 1
    ctx.result.rejections.append({"row": ctx.row_number, "field": primary.field, "code": primary.code, "reason": reason})
    INGEST_REJECTIONS.labels(ctx.kind, primary.code).inc()
    log.warning("ingest_reject", kind=ctx.kind, source=ctx.source, file=ctx.result.filename, row=ctx.row_number,
                field=primary.field, code=primary.code, reason=reason)


def _finish(ctx: _Ctx) -> IngestResult:
    batch = ctx.session.get(IngestBatch, ctx.batch_id)
    batch.rows_total = ctx.result.rows_total
    batch.rows_accepted = ctx.result.accepted
    batch.rows_rejected = ctx.result.rejected
    batch.finished_at = utcnow()
    batch.status = "completed"
    ctx.session.commit()
    INGEST_ROWS.labels(ctx.kind, "accepted").inc(ctx.result.accepted)
    INGEST_ROWS.labels(ctx.kind, "rejected").inc(ctx.result.rejected)
    log.info("ingest_batch", batch_id=ctx.batch_id, kind=ctx.kind, source=ctx.source, file=ctx.result.filename,
             rows=ctx.result.rows_total, accepted=ctx.result.accepted, rejected=ctx.result.rejected,
             warnings=len(ctx.result.warnings))
    return ctx.result


def _fail(session: Session, ctx: _Ctx, exc: Exception) -> None:
    session.rollback()
    session.add(IngestBatch(kind=ctx.kind, source=ctx.source, filename=ctx.result.filename, status="failed",
                            rows_total=ctx.result.rows_total, finished_at=utcnow()))
    session.commit()
    log.error("ingest_batch_failed", kind=ctx.kind, source=ctx.source, file=ctx.result.filename, error=str(exc))


def _schemas_dir() -> Path:
    return get_settings().data_dir / "schemas"


def ingest_records(session: Session, kind: str, records: list[dict], *, source: str,
                   filename: str | None = None) -> IngestResult:
    """Ingest tabular rows (CSV-style dicts). Values may be strings or already typed."""
    if kind not in TABULAR_KINDS:
        raise ValueError(f"unknown tabular kind '{kind}'")
    spec = TABULAR_KINDS[kind]
    schema, validator = load_schema(_schemas_dir(), spec.schema)
    ctx = _start(session, kind, source, filename)
    ctx.result.rows_total = len(records)
    try:
        for number, raw in enumerate(records, start=1):
            ctx.row_number = number
            row = coerce_row(raw, schema)
            errors = schema_errors(validator, row) or spec.ref_check(row, ctx)
            if errors:
                _reject(ctx, errors, raw)
                continue
            try:
                spec.apply(row, ctx)
                ctx.result.accepted += 1
            except RowConflict as conflict:
                _reject(ctx, [conflict.error], raw)
    except Exception as exc:  # noqa: BLE001
        _fail(session, ctx, exc)
        raise
    return _finish(ctx)


def ingest_document(session: Session, kind: str, doc: Any, *, source: str, filename: str | None = None) -> IngestResult:
    """Ingest a JSON document kind (pressure_feed_status, work_order_update)."""
    if kind not in DOCUMENT_KINDS:
        raise ValueError(f"unknown document kind '{kind}'")
    _, validator = load_schema(_schemas_dir(), kind)
    ctx = _start(session, kind, source, filename)
    try:
        if not isinstance(doc, dict):
            ctx.result.rows_total, ctx.row_number = 1, 1
            _reject(ctx, [RowError(None, "invalid_type", f"{kind} must be a JSON object")], None)
            return _finish(ctx)
        errors = schema_errors(validator, doc)
        if errors:
            ctx.result.rows_total, ctx.row_number = 1, 1
            _reject(ctx, errors, doc if kind == "work_order_update" else None)
            return _finish(ctx)
        if kind == "pressure_feed_status":
            _apply_feed_status(doc, ctx)
        else:
            _apply_wo_update(doc, ctx)
    except Exception as exc:  # noqa: BLE001
        _fail(session, ctx, exc)
        raise
    return _finish(ctx)


def ingest_payload(session: Session, kind: str, payload: Any, *, source: str, filename: str | None = None) -> IngestResult:
    if kind in DOCUMENT_KINDS:
        return ingest_document(session, kind, payload, source=source, filename=filename)
    if isinstance(payload, dict):
        payload = [payload]
    return ingest_records(session, kind, list(payload), source=source, filename=filename)


def ingest_file(session: Session, kind: str, path: Path, *, source: str) -> IngestResult:
    payload = read_json(path) if kind in DOCUMENT_KINDS else read_csv(path)
    return ingest_payload(session, kind, payload, source=source, filename=path.name)


# --------------------------------------------------------------------------- document kinds


def _apply_feed_status(doc: dict, ctx: _Ctx) -> None:
    """Scenario C: per-sensor feed state plus flag-only overlays (readings keep their original ts; T7)."""
    sensors, overlays = doc.get("sensors", []), doc.get("dma_metric_overlay", [])
    ctx.result.rows_total = len(sensors) + len(overlays)
    for item in sensors:
        ctx.row_number += 1
        errors = _check_dma(item, ctx)
        if errors:
            _reject(ctx, errors, item)
            continue
        _upsert(ctx.session, Sensor, {"sensor_id": item["sensor_id"]}, {
            "dma_id": item["dma_id"], "feed_status": item["feed_status"],
            "last_live_at": parse_utc(item["last_live_at"]), "source": ctx.source,
        })
        ctx.result.accepted += 1
    for item in overlays:
        ctx.row_number += 1
        errors = _check_dma(item, ctx)
        if errors:
            _reject(ctx, errors, item)
            continue
        applies_at = parse_utc(item["ts"])
        existing = ctx.session.scalars(select(DmaFlagOverlay).where(
            DmaFlagOverlay.dma_id == item["dma_id"], DmaFlagOverlay.applies_at == applies_at,
            DmaFlagOverlay.source == ctx.source)).first()
        if existing is None:
            ctx.session.add(DmaFlagOverlay(dma_id=item["dma_id"], applies_at=applies_at,
                                           flags=list(item["data_quality_flags"]), source=ctx.source,
                                           ingest_batch_id=ctx.batch_id))
        else:
            existing.flags = list(item["data_quality_flags"])
        ctx.result.accepted += 1
    set_value(ctx.session, GLOBAL_INGEST_STATUS, doc["global_ingest_status"], commit=False)


def _apply_wo_update(doc: dict, ctx: _Ctx) -> None:
    """Scenario E: merge a partial work-order update by wo_id, keeping unchanged fields (owner)."""
    ctx.result.rows_total, ctx.row_number = 1, 1
    wo = ctx.session.get(WorkOrder, {"wo_id": doc["wo_id"]})
    if wo is None:
        _reject(ctx, [RowError("wo_id", "unknown_wo", f"wo_id '{doc['wo_id']}' does not exist")], doc)
        return
    changes: dict[str, list] = {}
    updates = {"status": doc["status"]}
    if "closed_at" in doc:
        updates["closed_at"] = _opt_ts(doc["closed_at"])
    for key in ("resolution_code", "notes"):
        if key in doc:
            updates[key] = doc[key]
    for key, new in updates.items():
        old = getattr(wo, key)
        if old != new:
            changes[key] = [iso_z(old) if key == "closed_at" else old, iso_z(new) if key == "closed_at" else new]
            setattr(wo, key, new)
    if changes:
        ctx.session.add(Event(kind="wo_update", dma_id=wo.dma_id, payload={
            "wo_id": wo.wo_id, "changes": changes, "preserved": {"assignee_role": wo.assignee_role},
            "source": ctx.source, "batch_id": ctx.batch_id,
        }))
        # Step 5.4: audit the update on the linked case; a WO closure closes the case (actor system:wo_sync).
        case_id = wo_sync(ctx.session, wo, changes, source=ctx.source, batch_id=ctx.batch_id)
        log.info("wo_update", wo_id=wo.wo_id, changes=list(changes), assignee_role_preserved=wo.assignee_role,
                 case_id=case_id)
    else:
        ctx.warn("no_change", f"{wo.wo_id} already matches the update")
    ctx.result.accepted += 1
