"""Guards for the offline evaluation (docs/VALIDATION.md). The full run (`python -m app.evaluation`) takes about a minute and
is not part of the suite; these checks keep its inputs honest and its label access out of inference."""
from __future__ import annotations

import csv
import re
from pathlib import Path

from tests.conftest import DATA_DIR
from tests.test_roles import INTENT_LABELS

APP = Path(__file__).resolve().parents[1] / "app"


def test_hand_labels_cover_exactly_the_real_reports():
    hand = list(csv.DictReader((APP / "datagen" / "report_hand_labels.csv").open(encoding="utf-8")))
    ids = set()
    for f in ("samples/citizen_reports.csv", "scenarios/scenario_b_report_flood/citizen_reports_burst.csv"):
        ids |= {r["report_id"] for r in csv.DictReader((DATA_DIR / f).open(encoding="utf-8"))}
    assert len(hand) == 15 and {h["report_id"] for h in hand} == ids
    assert {h["report_id"]: h["intent"] for h in hand} == INTENT_LABELS  # one set of intent labels, not two
    assert all(h["language"] in {"bn", "en", "mixed"} and h["why"] for h in hand)


def test_hand_labels_are_not_training_data():
    seed = (APP / "datagen" / "intent_seed.csv").read_text(encoding="utf-8")
    for f in ("samples/citizen_reports.csv", "scenarios/scenario_b_report_flood/citizen_reports_burst.csv"):
        for r in csv.DictReader((DATA_DIR / f).open(encoding="utf-8")):
            assert r["text"] not in seed, r["report_id"]


def test_evaluation_module_is_never_imported_by_inference():
    pattern = re.compile(r"\bapp\.evaluation\b|from app import evaluation|report_hand_labels")
    offenders = [str(p.relative_to(APP)) for p in APP.rglob("*.py")
                 if p.name != "evaluation.py" and pattern.search(p.read_text(encoding="utf-8"))]
    assert offenders == []
