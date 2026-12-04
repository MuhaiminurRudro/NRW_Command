"""Temporal features for one DMA at one point in time (used by R1, R2, training and validation).

Baseline (plan 3.1): daily rows in the 28 days before the evaluated day, excluding rows flagged
billing_batch / stale / estimated and rows with negative apparent loss. Robust centre = median,
robust spread = 1.4826 * MAD with floors so a very quiet history cannot produce huge z-scores.

This module only sees metric rows. It never reads validation labels or ground_truth_tag.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import timedelta

import numpy as np
import pandas as pd

BASELINE_DAYS = 28
MIN_BASELINE_DAYS = 7
EXCLUDE_FLAGS = {"billing_batch", "stale", "estimated"}
CUSUM_DAYS = 14
CUSUM_K = 0.5  # allowance, in sigma units
CUSUM_H = 4.0  # alarm threshold, in sigma units
RECENT_ALARM_DAYS = 7
FEATURE_NAMES = ["nf_dev", "loss_z_scaled", "cons_dev", "inflow_dev", "excess_frac", "share_dev", "neg_loss"]


@dataclass
class Features:
    target_ts: pd.Timestamp
    n_baseline_days: int
    nf: float
    cons: float
    inflow: float | None
    loss: float | None
    med_nf: float
    sig_nf: float
    med_cons: float
    med_inflow: float
    med_loss: float
    sig_loss: float
    med_share: float
    nf_ratio: float
    cons_ratio: float
    inflow_ratio: float
    loss_delta: float
    loss_z: float
    excess_frac: float
    share: float | None
    share_ratio: float
    flags: list[str]
    cusum: dict

    def vector(self) -> list[float]:
        return [
            self.nf_ratio - 1.0,
            float(np.clip(self.loss_z, -10, 30)) / 10.0,
            self.cons_ratio - 1.0,
            self.inflow_ratio - 1.0,
            self.excess_frac,
            self.share_ratio - 1.0,
            1.0 if (self.loss is not None and self.loss < 0) else 0.0,
        ]

    def to_dict(self) -> dict:
        out = asdict(self)
        out["target_ts"] = self.target_ts.strftime("%Y-%m-%dT%H:%M:%SZ")
        return {k: (round(v, 4) if isinstance(v, float) else v) for k, v in out.items()}


def _is_daily(ts: pd.Series) -> pd.Series:
    return (ts.dt.hour == 0) & (ts.dt.minute == 0)


def _mad(values: np.ndarray) -> float:
    med = float(np.median(values))
    return float(np.median(np.abs(values - med)))


def baseline_rows(df: pd.DataFrame, target_ts: pd.Timestamp) -> pd.DataFrame:
    day0 = target_ts.normalize()
    window = df[(df["ts"] < day0) & (df["ts"] >= day0 - timedelta(days=BASELINE_DAYS)) & _is_daily(df["ts"])]
    if window.empty:
        return window
    mask = window["flags"].apply(lambda fl: not (set(fl or []) & EXCLUDE_FLAGS)).astype(bool)
    clean = window[mask]
    clean = clean[clean["inflow"].notna()]
    return clean[(clean["inflow"] - clean["cons"]) >= 0]


def cusum(df: pd.DataFrame, target_idx: int, med_nf: float, sig_nf: float) -> dict:
    """One-sided CUSUM on daily night flow over the last 14 days (resets when NF falls below the median)."""
    target = df.iloc[target_idx]
    day0 = target["ts"].normalize()
    days = df[(df["ts"] <= day0) & (df["ts"] > day0 - timedelta(days=CUSUM_DAYS)) & _is_daily(df["ts"])]
    series = {row.ts.normalize(): row.nf for row in days.itertuples()}
    series[day0] = target["nf"]  # an intraday row carries the same day's night flow (trap T14)
    s, s_max, run_start, run_alarmed = 0.0, 0.0, None, False
    onset = alarm_first = None
    recent = alarm_now = False
    for day in sorted(series):
        x = (series[day] - med_nf) / sig_nf
        if x <= 0:
            s, run_start, run_alarmed = 0.0, None, False
        else:
            if s == 0.0:
                run_start = day
            s = max(0.0, s + x - CUSUM_K)
        alarm_now = s > CUSUM_H and x > CUSUM_K
        if alarm_now:
            if not run_alarmed:  # first alarm of this drift run
                alarm_first, onset, run_alarmed = day, run_start, True
            if (day0 - day).days < RECENT_ALARM_DAYS:
                recent = True
        s_max = max(s_max, s)
    fmt = (lambda d: d.strftime("%Y-%m-%d") if d is not None else None)
    return {"s": round(s, 2), "s_max": round(s_max, 2), "alarm_now": bool(alarm_now), "recent_alarm": recent,
            "onset": fmt(onset), "alarm_date": fmt(alarm_first), "h": CUSUM_H, "k": CUSUM_K}


def compute_features(df: pd.DataFrame, target_idx: int, extra_flags: list[str] | None = None) -> Features | None:
    """Features for row `target_idx` of one DMA's metrics (sorted by ts). None when the baseline is empty."""
    target = df.iloc[target_idx]
    base = baseline_rows(df.iloc[: target_idx + 1], target["ts"])
    if base.empty:
        return None
    nf_b, cons_b, inflow_b = base["nf"].to_numpy(float), base["cons"].to_numpy(float), base["inflow"].to_numpy(float)
    loss_b = inflow_b - cons_b
    share_b = nf_b * 24.0 / inflow_b
    med_nf, med_cons, med_inflow = float(np.median(nf_b)), float(np.median(cons_b)), float(np.median(inflow_b))
    med_loss, med_share = float(np.median(loss_b)), float(np.median(share_b))
    sig_nf = max(1.4826 * _mad(nf_b), 0.02 * med_nf)
    sig_loss = max(1.4826 * _mad(loss_b), 0.05 * abs(med_loss), 1.0)

    nf, cons = float(target["nf"]), float(target["cons"])
    inflow = None if pd.isna(target["inflow"]) else float(target["inflow"])
    loss = None if inflow is None else inflow - cons
    loss_delta = 0.0 if loss is None else loss - med_loss
    share = None if not inflow else nf * 24.0 / inflow
    flags = sorted(set(target["flags"] or []) | set(extra_flags or []))
    return Features(
        target_ts=target["ts"], n_baseline_days=len(base), nf=nf, cons=cons, inflow=inflow, loss=loss,
        med_nf=med_nf, sig_nf=sig_nf, med_cons=med_cons, med_inflow=med_inflow, med_loss=med_loss,
        sig_loss=sig_loss, med_share=med_share,
        nf_ratio=nf / med_nf if med_nf else 1.0,
        cons_ratio=cons / med_cons if med_cons else 1.0,
        inflow_ratio=(inflow / med_inflow) if (inflow is not None and med_inflow) else 1.0,
        loss_delta=loss_delta, loss_z=loss_delta / sig_loss,
        excess_frac=loss_delta / med_inflow if med_inflow else 0.0,
        share=share, share_ratio=(share / med_share) if (share is not None and med_share) else 1.0,
        flags=flags, cusum=cusum(df, target_idx, med_nf, sig_nf),
    )


def latest_features(df: pd.DataFrame, extra_flags: list[str] | None = None) -> Features | None:
    if df.empty:
        return None
    return compute_features(df, len(df) - 1, extra_flags)
