"""Learned ranker (plan 4.2): HistGradientBoostingClassifier -> P(actionable physical loss).

priority = 100 * fused evidence * impact * (GATE_FLOOR + (1 - GATE_FLOOR) * P(actionable))
(D24; the plan had 100 * P * impact, but P saturates near 1 for every clear leak on this small history)

Training data (D22): the generated, labelled DMA-days (label: physical_leak_onset -> actionable).
The generated history only has metrics, so the co-signals the ranker sees at inference (pressure
events, work orders, citizen reports, missing roles) are simulated per day with a fixed seed:
leak days get supporting signals more often, ordinary days occasionally get noise (including report
floods with no physical cause). Each day is replicated K times with fresh draws. Monotonic
constraints keep the model sensible: more R1/R2/R3 evidence never lowers P; an artifact, demand or
recovery pattern never raises it. Real tagged rows and the holdout are never used for training.
"""
from __future__ import annotations

import math

import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import roc_auc_score

RANKER_NAME = "learned-hgb-1.0"
FALLBACK_NAME = "fallback-mcda-1.0"
FEATURES = ["r1_score", "r1_conf", "r1_artifact", "r1_demand", "r1_recovering", "r2_score", "r3_score"]
MONOTONIC = [1, 0, -1, -1, -1, 1, 1]
REPLICAS = 8
SEED = 2026
NAN = float("nan")
GATE_FLOOR = 0.15


def feature_row(r1_score: float | None, r1_conf: float | None, primary: str | None, r2: float | None,
                r3: float | None) -> list[float]:
    def v(x):
        return NAN if x is None else float(x)

    return [v(r1_score), v(r1_conf), 1.0 if primary == "billing_artifact" else 0.0,
            1.0 if primary == "demand_surge" else 0.0, 1.0 if primary == "recovering" else 0.0, v(r2), v(r3)]


def _simulate(base: list[dict], rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:
    xs, ys = [], []
    for row in base:
        phys = row["label"] == "physical_loss"
        for _ in range(REPLICAS):
            p = (rng.random() < (0.6 if phys else 0.1)) * rng.uniform(*((0.3, 0.7) if phys else (0.05, 0.45)))
            wo = (rng.random() < (0.5 if phys else 0.12)) * rng.uniform(*((0.5, 0.95) if phys else (0.2, 0.75)))
            learned = row["r2_learned"]
            r2 = (0.45 * p + 0.30 * wo + 0.25 * learned) if rng.random() < 0.4 else (0.30 * wo + 0.25 * learned) / 0.55
            r3 = (rng.random() < (0.4 if phys else 0.08)) * rng.uniform(*((0.15, 0.7) if phys else (0.2, 0.8)))
            r1 = 0.0 if row["primary"] == "billing_artifact" else row["r1_score"]
            if r3 >= 0.5 and r1 < 0.3 and r2 < 0.3:  # mirror fusion rule F2
                r3 = 0.5
            conf = row["r1_conf"] * (rng.uniform(0.5, 1.0) if rng.random() < 0.3 else 1.0)
            r1_v, conf_v = (None, None) if rng.random() < 0.03 else (r1, conf)
            xs.append(feature_row(r1_v, conf_v, row["primary"], None if rng.random() < 0.08 else r2,
                                  None if rng.random() < 0.05 else r3))
            ys.append(int(phys))
    return np.asarray(xs, dtype=float), np.asarray(ys)


def train_ranker(base: list[dict]) -> tuple[HistGradientBoostingClassifier | None, dict]:
    """base rows: {r1_score, r1_conf, primary, r2_learned, label}."""
    if not base or sum(r["label"] == "physical_loss" for r in base) < 3:
        return None, {"ranker_note": "not enough generated leak days; fallback ranker only"}
    rng = np.random.default_rng(SEED)
    x, y = _simulate(base, rng)
    model = HistGradientBoostingClassifier(
        max_depth=3, learning_rate=0.08, max_iter=150, l2_regularization=1.0, min_samples_leaf=20,
        monotonic_cst=MONOTONIC, random_state=SEED,
    ).fit(x, y)
    clean = np.asarray([feature_row(0.0 if r["primary"] == "billing_artifact" else r["r1_score"], r["r1_conf"],
                                    r["primary"], r["r2_learned"], 0.0) for r in base])
    clean_y = np.asarray([int(r["label"] == "physical_loss") for r in base])
    meta = {"ranker": RANKER_NAME, "ranker_rows": int(len(y)), "ranker_positive": int(y.sum()),
            "ranker_auc_in_sample_clean": round(float(roc_auc_score(clean_y, model.predict_proba(clean)[:, 1])), 4)}
    return model, meta


def predict(model: HistGradientBoostingClassifier, rows: list[list[float]]) -> list[float]:
    proba = model.predict_proba(np.asarray(rows, dtype=float))[:, 1]
    return [0.0 if math.isnan(p) else float(p) for p in proba]


def priority(p_actionable: float, evidence: float, impact: float) -> float:
    return round(100 * evidence * impact * (GATE_FLOOR + (1 - GATE_FLOOR) * p_actionable), 2)
