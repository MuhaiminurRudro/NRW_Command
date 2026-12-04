"""Command-line ingest (plan Step 2.3).

Examples (inside the api container: `docker compose exec api python -m app.cli ...`):
  python -m app.cli ingest samples                 # baseline + generated history (if the DB is empty)
  python -m app.cli ingest invalid                 # samples/invalid_ingest.csv -> all rows rejected + logged
  python -m app.cli ingest file dma_metrics path/to/file.csv
  python -m app.cli scenario b                     # replay a..e or holdout
  python -m app.cli reset                          # drop everything, reload baseline + history
  python -m app.cli status                         # row counts and clock
  python -m app.cli train                          # retrain the CPU models and save them to MODEL_DIR
  python -m app.cli roles [--full]                 # run R1-R4 at the current clock
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from sqlalchemy import func, select

from app import db
from app.clock import get_as_of
from app.config import get_settings
from app.fusion.recompute import trigger_recompute
from app.ingest.scenarios import SCENARIOS, applied_scenarios, replay
from app.ingest.seed import INVALID_FILE, database_is_empty, reset_and_seed, seed_all
from app.db import Base
from app.ingest.service import ALL_KINDS, ingest_file
from app.obs.logging import configure_logging
from app.state import GLOBAL_INGEST_STATUS, get_value
from app.timeutil import iso_z


def _print(obj) -> None:
    sys.stdout.write(json.dumps(obj, indent=2, ensure_ascii=False, default=str) + "\n")


def _counts(session) -> dict:
    return {name: session.scalar(select(func.count()).select_from(table))
            for name, table in sorted(Base.metadata.tables.items())}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description="NRW platform ingest CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)
    ing = sub.add_parser("ingest", help="ingest data")
    ing_sub = ing.add_subparsers(dest="what", required=True)
    s = ing_sub.add_parser("samples", help="baseline files + generated history")
    s.add_argument("--force", action="store_true", help="load even if the database is not empty")
    ing_sub.add_parser("invalid", help="samples/invalid_ingest.csv (expect every row rejected)")
    f = ing_sub.add_parser("file", help="any file of a known kind")
    f.add_argument("kind", choices=sorted(ALL_KINDS))
    f.add_argument("path", type=Path)
    f.add_argument("--source", default="manual")
    sc = sub.add_parser("scenario", help="replay a scenario")
    sc.add_argument("id", choices=sorted(SCENARIOS))
    sub.add_parser("reset", help="drop all data and reload baseline + history")
    sub.add_parser("status", help="row counts, clock, applied scenarios")
    sub.add_parser("train", help="(re)train the CPU models and save them to MODEL_DIR")
    ro = sub.add_parser("roles", help="run R1-R4 at the current clock and print a summary")
    ro.add_argument("--full", action="store_true", help="print every role output")
    args = parser.parse_args(argv)

    settings = get_settings()
    configure_logging(settings.log_level, stream="stderr")
    db.init_engine(settings.db_path)
    db.init_db()
    data_dir = settings.data_dir

    with db.new_session() as session:
        if args.cmd == "ingest" and args.what == "samples":
            if not database_is_empty(session) and not args.force:
                _print({"skipped": "database already seeded; use `reset` or --force"})
                return 0
            _print(seed_all(session, data_dir))
        elif args.cmd == "ingest" and args.what == "invalid":
            result = ingest_file(session, "dma_metrics", data_dir / INVALID_FILE, source="invalid_test")
            _print(result.to_dict())
        elif args.cmd == "ingest" and args.what == "file":
            result = ingest_file(session, args.kind, args.path, source=args.source).to_dict()
            session.close()
            result["recompute"] = trigger_recompute(f"cli:ingest:{args.kind}")
            _print(result)
        elif args.cmd == "scenario":
            result = replay(session, args.id, data_dir)
            session.close()
            result["recompute"] = trigger_recompute(f"cli:scenario:{args.id}")
            _print(result)
        elif args.cmd == "reset":
            session.close()
            result = reset_and_seed(data_dir)
            result["recompute"] = trigger_recompute("cli:reset")
            _print(result)
        elif args.cmd == "status":
            _print({
                "as_of": iso_z(get_as_of(session)),
                "global_ingest_status": get_value(session, GLOBAL_INGEST_STATUS, "unknown"),
                "scenarios_applied": applied_scenarios(session),
                "rows": _counts(session),
            })
        elif args.cmd == "train":
            from app.ml.store import get_models

            bundle = get_models(session, retrain=True)
            _print({"version": bundle.version, "trained_at": bundle.trained_at, **bundle.meta})
        elif args.cmd == "roles":
            from app.roles.pipeline import run_roles

            result = run_roles(session)
            result.pop("bundle")
            if not args.full:
                result["outputs"] = {
                    dma: {role: {"score": o["score"], "confidence": o["confidence"], "status": o["status"],
                                 "patterns": o["patterns"]} for role, o in roles.items()}
                    for dma, roles in result["outputs"].items()
                }
                result.pop("reports")
            _print(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
