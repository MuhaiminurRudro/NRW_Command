"""Baseline load, generated history, reset (plan Steps 2.3–2.5)."""
from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import db
from app.clock import reset_as_of
from app.datagen.generate_history import GENERATOR_VERSION, SEED, generate_geometry, generate_history
from app.db import Base
from app.ingest.service import IngestResult, ingest_file, ingest_records
from app.models import Dma, Event
from app.obs.logging import get_logger
from app.state import GLOBAL_INGEST_STATUS, set_value

log = get_logger("seed")

# Order matters: dma_master first (referential checks), then everything that points at it.
BASELINE_FILES: tuple[tuple[str, str], ...] = (
    ("dma_master", "samples/dma_master.csv"),
    ("critical_sites", "samples/critical_sites.csv"),
    ("crews", "samples/crews.csv"),
    ("landmark_gazetteer", "samples/landmark_gazetteer.csv"),
    ("dma_metrics", "samples/dma_metrics.csv"),
    ("pressure_events", "samples/pressure_events.csv"),
    ("work_orders", "samples/work_orders.csv"),
    ("citizen_reports", "samples/citizen_reports.csv"),
)
INVALID_FILE = "samples/invalid_ingest.csv"
BOUNDARIES_FILE = "samples/dma_boundaries.geojson"


def database_is_empty(session: Session) -> bool:
    return (session.scalar(select(func.count()).select_from(Dma)) or 0) == 0


def load_boundaries(session: Session, path: Path) -> dict:
    """Attach the provided GeoJSON polygons to their DMAs (unknown dma_id -> skipped and logged)."""
    doc = json.loads(path.read_text(encoding="utf-8-sig"))
    applied, skipped = [], []
    for feature in doc.get("features", []):
        dma_id = (feature.get("properties") or {}).get("dma_id")
        dma = session.get(Dma, {"dma_id": dma_id}) if dma_id else None
        if dma is None or not feature.get("geometry"):
            skipped.append(dma_id)
            log.warning("boundary_skipped", dma_id=dma_id, reason="unknown dma_id or empty geometry")
            continue
        dma.geometry = feature["geometry"]
        dma.geometry_generated = False
        applied.append(dma_id)
    session.commit()
    return {"applied": applied, "skipped": skipped}


def load_baseline(session: Session, data_dir: Path) -> list[IngestResult]:
    results = [ingest_file(session, kind, data_dir / rel, source="original") for kind, rel in BASELINE_FILES]
    set_value(session, GLOBAL_INGEST_STATUS, "ok")
    return results


def seed_all(session: Session, data_dir: Path) -> dict:
    """Load the baseline files, provided boundaries, generated history and generated geometry."""
    baseline = load_baseline(session, data_dir)
    boundaries = load_boundaries(session, data_dir / BOUNDARIES_FILE)
    history = ingest_records(session, "dma_metrics", generate_history(session), source="generated",
                             filename=f"{GENERATOR_VERSION} seed={SEED}")
    generated_geometry = generate_geometry(session)
    summary = {
        "baseline": [{"kind": r.kind, "accepted": r.accepted, "rejected": r.rejected} for r in baseline],
        "boundaries": boundaries,
        "generated_history": {"accepted": history.accepted, "rejected": history.rejected,
                              "generator": GENERATOR_VERSION, "seed": SEED},
        "generated_geometry": generated_geometry,
    }
    session.add(Event(kind="seed", payload=summary))
    session.commit()
    log.info("seed_complete", baseline_rows=sum(r.accepted for r in baseline),
             baseline_rejected=sum(r.rejected for r in baseline), generated_rows=history.accepted,
             boundaries=len(boundaries["applied"]), generated_geometry=len(generated_geometry))
    return summary


def seed_if_empty(data_dir: Path) -> dict | None:
    with db.new_session() as session:
        if not database_is_empty(session):
            return None
        return seed_all(session, data_dir)


def reset_and_seed(data_dir: Path) -> dict:
    """Clear every table, reset the clock and reload baseline + generated history.

    Rows are deleted in one transaction instead of dropping the tables: requests that arrive during a reset
    (the UI polls every 5 s) then see an empty database ("no snapshot yet"), never "no such table" (HTTP 500).
    """
    engine = db.get_engine()
    Base.metadata.create_all(engine)  # no-op unless a table is missing
    with engine.begin() as conn:
        for table in reversed(Base.metadata.sorted_tables):  # children before parents
            conn.execute(table.delete())
    with db.new_session() as session:
        reset_as_of(session)
        summary = seed_all(session, data_dir)
    log.info("reset_complete")
    return summary
