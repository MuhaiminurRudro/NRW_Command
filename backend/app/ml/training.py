"""Train the small CPU models (about 1–2 s).

Training data
- Temporal LR + IsolationForest + hydraulic LR: generated history rows only (`validation_labels.source
  == "generated"`). Real tagged rows and the holdout are kept for evaluation and are never trained on.
  This module is the only place outside validation scripts that reads validation labels; the roles do not.
- Intent model: app/datagen/intent_seed.csv (hand-written BN / EN / Banglish lines). The 15 real
  reports are not in the seed, so intent accuracy on them is an honest check.
"""
from __future__ import annotations

import csv
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
from sklearn.ensemble import IsolationForest
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline, make_pipeline
from sklearn.preprocessing import StandardScaler
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ml.features import compute_features
from app.ml.text import intent_text
from app.models import ValidationLabel
from app.timeutil import iso_z, utcnow

MODEL_VERSION = "models-1.1"  # 1.1 adds the learned ranker
RANDOM_STATE = 2026
INTENT_SEED = Path(__file__).resolve().parents[1] / "datagen" / "intent_seed.csv"
LABEL_MAP = {
    "physical_leak_onset": "physical_loss",
    "billing_batch_artifact": "billing_artifact",
    "heat_demand_surge": "demand_surge",
    "ok": "normal",
}
TEMPORAL_CLASSES = ["physical_loss", "billing_artifact", "demand_surge", "normal"]
INTENT_CLASSES = ["no_water", "low_pressure", "visible_leak", "dirty_water", "waterlogging", "other"]


@dataclass
class ModelBundle:
    version: str
    trained_at: str
    temporal_lr: Pipeline | None = None
    iforest: IsolationForest | None = None
    if_p50: float = 0.0
    if_p99: float = 1.0
    hydraulic_lr: Pipeline | None = None
    intent: Pipeline | None = None
    ranker: Any = None  # HistGradientBoostingClassifier (app.ranking.learned)
    meta: dict = field(default_factory=dict)

    def anomaly_score(self, vector: list[float]) -> float | None:
        if self.iforest is None:
            return None
        raw = -float(self.iforest.score_samples(np.asarray([vector]))[0])
        span = max(self.if_p99 - self.if_p50, 1e-6)
        return float(np.clip((raw - self.if_p50) / span, 0.0, 1.0))

    def temporal_proba(self, vector: list[float]) -> dict[str, float] | None:
        if self.temporal_lr is None:
            return None
        proba = self.temporal_lr.predict_proba(np.asarray([vector]))[0]
        return {str(cls): round(float(p), 4) for cls, p in zip(self.temporal_lr.classes_, proba)}

    def hydraulic_proba(self, share_dev: float, inflow_dev: float) -> float | None:
        if self.hydraulic_lr is None:
            return None
        return float(self.hydraulic_lr.predict_proba(np.asarray([[share_dev, inflow_dev]]))[0][1])

    def intent_proba(self, text: str) -> dict[str, float] | None:
        if self.intent is None:
            return None
        proba = self.intent.predict_proba([intent_text(text)])[0]
        return {str(cls): float(p) for cls, p in zip(self.intent.classes_, proba)}


def temporal_dataset(session: Session) -> tuple[np.ndarray, np.ndarray, list[dict]]:
    """Feature vectors and labels for every generated, labelled DMA-day with a usable baseline."""
    from app.roles.data import load_bundle  # local import: roles depend on ml, not the other way round

    labels = {
        row.entity_key: LABEL_MAP.get(row.label)
        for row in session.scalars(
            select(ValidationLabel).where(ValidationLabel.entity == "dma_metrics", ValidationLabel.source == "generated")
        )
    }
    bundle = load_bundle(session, datetime(2100, 1, 1))
    xs, ys, meta = [], [], []
    for dma_id in bundle.dma_ids:
        df = bundle.metrics_for(dma_id)
        for idx, row in enumerate(df.itertuples()):
            if row.source != "generated":
                continue
            label = labels.get(f"{dma_id}|{iso_z(row.ts.to_pydatetime())}")
            if label is None:
                continue
            feats = compute_features(df, idx)
            if feats is None or feats.n_baseline_days < 7:
                continue
            xs.append(feats.vector())
            ys.append(label)
            meta.append({"dma_id": dma_id, "ts": iso_z(row.ts.to_pydatetime()), "share_dev": feats.share_ratio - 1,
                         "inflow_dev": feats.inflow_ratio - 1, "features": feats})
    return np.asarray(xs, dtype=float), np.asarray(ys), meta


def load_intent_seed(path: Path = INTENT_SEED) -> tuple[list[str], list[str]]:
    with path.open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    return [intent_text(r["text"]) for r in rows], [r["intent"] for r in rows]


def train_intent(path: Path = INTENT_SEED) -> Pipeline:
    texts, labels = load_intent_seed(path)
    model = make_pipeline(
        TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), sublinear_tf=True, min_df=1),
        LogisticRegression(C=10.0, max_iter=3000, class_weight="balanced", random_state=RANDOM_STATE),
    )
    model.fit(texts, labels)
    return model


def train_all(session: Session | None) -> ModelBundle:
    start = time.perf_counter()
    bundle = ModelBundle(version=MODEL_VERSION, trained_at=iso_z(utcnow().replace(microsecond=0)))
    bundle.intent = train_intent()
    bundle.meta["intent_rows"] = len(load_intent_seed()[0])
    if session is not None:
        x, y, meta = temporal_dataset(session)
        counts = {cls: int((y == cls).sum()) for cls in TEMPORAL_CLASSES}
        bundle.meta.update({"temporal_rows": int(len(y)), "temporal_class_counts": counts})
        if len(y) and min(counts.values()) >= 2:
            bundle.temporal_lr = make_pipeline(
                StandardScaler(),
                LogisticRegression(C=1.0, max_iter=3000, class_weight="balanced", random_state=RANDOM_STATE),
            ).fit(x, y)
            normal = x[y == "normal"]
            bundle.iforest = IsolationForest(n_estimators=200, random_state=RANDOM_STATE).fit(normal)
            raw = -bundle.iforest.score_samples(normal)
            bundle.if_p50, bundle.if_p99 = float(np.percentile(raw, 50)), float(np.percentile(raw, 99))
            hx = np.asarray([[m["share_dev"], m["inflow_dev"]] for m in meta])
            hy = (y == "physical_loss").astype(int)
            bundle.hydraulic_lr = make_pipeline(
                StandardScaler(), LogisticRegression(max_iter=3000, class_weight="balanced", random_state=RANDOM_STATE)
            ).fit(hx, hy)
            bundle.meta["temporal_train_accuracy"] = round(float(bundle.temporal_lr.score(x, y)), 4)
            bundle.ranker, ranker_meta = _train_ranker(bundle, y, meta)
            bundle.meta.update(ranker_meta)
        else:
            bundle.meta["temporal_note"] = "not enough generated labels; R1 runs rule-only"
    bundle.meta["train_seconds"] = round(time.perf_counter() - start, 3)
    return bundle


def _train_ranker(bundle: ModelBundle, y: np.ndarray, meta: list[dict]):
    """Base rows for the learned ranker: R1 score/confidence/pattern and the R2 learned part per day."""
    from app.ranking.learned import train_ranker
    from app.roles import temporal  # local import avoids a cycle (roles import this module)

    base = []
    for label, m in zip(y, meta):
        f = m["features"]
        patterns = temporal.classify(f)
        anomaly = bundle.anomaly_score(f.vector())
        base.append({
            "label": str(label), "primary": patterns[0], "r1_score": temporal.score(f, patterns, anomaly),
            "r1_conf": temporal.BASE_CONF * min(1.0, f.n_baseline_days / 28),
            "r2_learned": bundle.hydraulic_proba(m["share_dev"], m["inflow_dev"]) or 0.0,
        })
    return train_ranker(base)
