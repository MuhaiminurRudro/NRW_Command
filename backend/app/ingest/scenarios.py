"""Scenario replay engine (plan Step 2.5, §6.4).

Each scenario is a manifest of (kind, file) pairs plus the simulated time it moves the clock to.
Replays go through the normal ingest validator, are idempotent, and compose on the same baseline
(e.g. reset -> B -> C). The clock only moves forward; reset moves it back.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.orm import Session

from app.clock import get_as_of, set_as_of
from app.datagen.generate_history import holdout_records
from app.ingest.loaders import read_csv
from app.ingest.service import ingest_file, ingest_records
from app.models import Event
from app.obs.logging import get_logger
from app.state import get_value, set_value
from app.timeutil import iso_z, parse_utc

log = get_logger("scenarios")
_APPLIED_KEY = "scenarios_applied"


@dataclass(frozen=True)
class ScenarioSpec:
    id: str
    title: str
    expected: str
    files: tuple[tuple[str, str], ...]
    clock: str


SCENARIOS: dict[str, ScenarioSpec] = {
    "a": ScenarioSpec("a", "Billing-cycle consumption spike",
                      "Distinguish artifact vs physical loss; adjust confidence",
                      (("dma_metrics", "scenarios/scenario_a_billing_spike/dma_metrics_overlay.csv"),),
                      "2025-12-02T06:00:00Z"),
    "b": ScenarioSpec("b", "Many duplicate reports, stable DMA metrics",
                      "Report-driven suspicion; verification-first; dedup",
                      (("citizen_reports", "scenarios/scenario_b_report_flood/citizen_reports_burst.csv"),
                       ("dma_metrics", "scenarios/scenario_b_report_flood/dma_metrics_overlay.csv")),
                      "2025-12-01T18:30:00Z"),
    "c": ScenarioSpec("c", "Stale / delayed pressure ingest",
                      "Degraded mode; timestamps; no false high certainty",
                      (("pressure_feed_status", "scenarios/scenario_c_stale_pressure/pressure_feed_status.json"),),
                      "2025-12-01T18:30:00Z"),
    "d": ScenarioSpec("d", "Heat demand + real leak in one DMA", "Multi-cause narrative",
                      (("dma_metrics", "scenarios/scenario_d_combined_stress/dma_metrics_overlay.csv"),),
                      "2025-12-03T06:00:00Z"),
    "e": ScenarioSpec("e", "Work order closed; metrics normalize", "Case closed in audit; rank refresh",
                      (("work_order_update", "scenarios/scenario_e_case_closure/work_order_update.json"),
                       ("dma_metrics", "scenarios/scenario_e_case_closure/dma_metrics_normalize.csv")),
                      "2025-12-02T06:00:00Z"),
    "holdout": ScenarioSpec("holdout", "Holdout self-test (BRD-005 leak, UTT-011 control)",
                            "BRD-005 flagged as physical loss; UTT-011 not flagged",
                            (("dma_metrics", "samples/holdout_injection.csv"),),
                            "2025-12-02T06:00:00Z"),
}


def applied_scenarios(session: Session) -> list[str]:
    return json.loads(get_value(session, _APPLIED_KEY, "[]") or "[]")


def replay(session: Session, scenario_id: str, data_dir: Path) -> dict:
    spec = SCENARIOS.get(scenario_id.lower())
    if spec is None:
        raise KeyError(f"unknown scenario '{scenario_id}'; choose from {sorted(SCENARIOS)}")
    source = f"scenario_{spec.id}" if spec.id != "holdout" else "holdout"
    results = []
    for kind, rel in spec.files:
        path = data_dir / rel
        if spec.id == "holdout":
            records = holdout_records(session, read_csv(path))
            results.append(ingest_records(session, kind, records, source=source, filename=path.name))
        else:
            results.append(ingest_file(session, kind, path, source=source))
    clock_before = get_as_of(session)
    clock_after = set_as_of(session, parse_utc(spec.clock))
    applied = applied_scenarios(session)
    if spec.id not in applied:
        applied.append(spec.id)
        set_value(session, _APPLIED_KEY, json.dumps(applied))
    summary = {
        "scenario": spec.id,
        "title": spec.title,
        "expected": spec.expected,
        "clock_before": iso_z(clock_before),
        "clock_after": iso_z(clock_after),
        "batches": [r.to_dict() for r in results],
        "applied": applied,
    }
    session.add(Event(kind="scenario_replay", payload={k: v for k, v in summary.items() if k != "batches"} | {
        "batch_ids": [r.batch_id for r in results]}))
    session.commit()
    log.info("scenario_replay", scenario=spec.id, accepted=sum(r.accepted for r in results),
             rejected=sum(r.rejected for r in results), clock=iso_z(clock_after))
    return summary
