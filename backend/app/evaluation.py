"""Offline evaluation behind docs/VALIDATION.md (plan §8.3).

This module reads `validation_labels` and hand labels to *score* the system. It is never imported by the roles,
fusion or ranking code, and nothing here feeds inference.

It works on throwaway databases in a temporary folder: the running system is not touched.

    # repo (Windows: ..\\.venv\\Scripts\\python.exe)
    cd backend && ../.venv/bin/python -m app.evaluation --data-dir ../Data_Pack/Data_Pack \\
        --json ../docs/validation/results.json --md ../docs/validation/tables.md
    # docker
    docker compose exec api python -m app.evaluation

Sections:
  R1  pattern precision / recall on the generated history (rules are hand-set, not trained) and on every real
      tagged row (provided samples, Scenarios A and D, holdout); billing artifacts again with the flag removed;
      detection delay for every leak; false alarms.
  R2  AUC of the learned night-flow-share component vs the hand-set formula it replaces.
  R3  language, DMA and intent accuracy on the 15 real reports (hand labels in app/datagen/report_hand_labels.csv);
      duplicate detection with the pack's duplicate_of hidden; incident grouping.
  Ranking  precision@2 and MRR, learned vs fallback, on the real data states (out of sample) and on the
      generated leak days (in sample for the learned ranker).
  Ablation  each role switched off in turn, for every data state: how the ranking and its quality change.
"""
from __future__ import annotations

import argparse
import copy
import csv
import json
import os
import shutil
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROLES = ("temporal", "hydraulic", "reports", "impact")
ROLE_LABEL = {"temporal": "R1 flow", "hydraulic": "R2 pressure+WO", "reports": "R3 reports", "impact": "R4 impact"}
TRUTH_CLASS = {"physical_leak_onset": "physical_loss", "billing_batch_artifact": "billing_artifact",
               "heat_demand_surge": "demand_surge", "ok": "normal"}
PRED_CLASS = {"physical_loss": "physical_loss", "multi_cause": "physical_loss", "billing_artifact": "billing_artifact",
              "demand_surge": "demand_surge", "recovering": "normal", "normal": "normal"}
CLASSES = ("physical_loss", "billing_artifact", "demand_surge", "normal")
HAND_LABELS = Path(__file__).resolve().parent / "datagen" / "report_hand_labels.csv"

# Data states for ranking and ablation. Relevant = DMAs with a suspected physical loss that is still unrepaired at
# that clock, by the pack's tags: GUL-014 (tag 1 Dec, repaired only in E), MDP-007 (tags 30 Nov - 2 Dec, still
# present on 3 Dec per the brief), BRD-005 (holdout tag 2 Dec).
STATES = {
    "baseline": ((), {"DMA-GUL-014", "DMA-MDP-007"}),
    "A billing spike": (("a",), {"DMA-GUL-014", "DMA-MDP-007"}),
    "B report flood": (("b",), {"DMA-GUL-014", "DMA-MDP-007"}),
    "C stale pressure": (("c",), {"DMA-GUL-014", "DMA-MDP-007"}),
    "B + C": (("b", "c"), {"DMA-GUL-014", "DMA-MDP-007"}),
    "D combined stress": (("d",), {"DMA-GUL-014", "DMA-MDP-007"}),
    "E case closure": (("e",), {"DMA-MDP-007"}),
    "holdout": (("holdout",), {"DMA-GUL-014", "DMA-MDP-007", "DMA-BRD-005"}),
}
# Must NOT reach the top 2 in that state (the brief's false-positive traps).
DECOYS = {"A billing spike": "DMA-JTR-002", "B report flood": "DMA-DHN-003", "B + C": "DMA-DHN-003"}
GENERATED_LEAKS = (("DMA-UTT-011", date(2025, 11, 5), date(2025, 11, 11)),
                   ("DMA-MOT-012", date(2025, 11, 18), date(2025, 11, 21)))


# --------------------------------------------------------------------------- setup


def _env(tmp: Path, data_dir: Path) -> None:
    os.environ.update({"DATA_DIR": str(data_dir), "DB_PATH": str(tmp / "template.db"), "MODEL_DIR": str(tmp / "models"),
                       "SEED_ON_START": "false", "LOG_LEVEL": "ERROR", "FAULTS": ""})
    for k in ("AS_OF", "ADMIN_TOKEN"):
        os.environ.pop(k, None)
    from app.config import get_settings
    from app.obs.logging import configure_logging

    get_settings.cache_clear()
    configure_logging("ERROR", stream="stderr")


def _template(tmp: Path, data_dir: Path):
    from sqlalchemy import text

    from app import db
    from app.ingest.seed import seed_all
    from app.ml.store import get_models

    path = tmp / "template.db"
    engine = db.init_engine(path)
    db.init_db()
    with db.new_session() as s:
        seed_all(s, data_dir)
        models = get_models(s)  # trains on generated labels only, as at first start
    with engine.connect() as conn:
        conn.execute(text("PRAGMA wal_checkpoint(TRUNCATE)"))
    engine.dispose()
    return path, models


def _state(tmp: Path, template: Path, data_dir: Path, name: str, scenarios: tuple[str, ...]):
    from app import db
    from app.ingest.scenarios import replay

    path = tmp / f"state_{abs(hash(name))}.db"
    shutil.copy(template, path)
    db.init_engine(path)
    session = db.new_session()
    for sc in scenarios:
        replay(session, sc, data_dir)
    return session


def _labels(session) -> dict[str, tuple[str, str]]:
    from sqlalchemy import select

    from app.models import ValidationLabel

    return {r.entity_key: (r.label, r.source) for r in session.scalars(
        select(ValidationLabel).where(ValidationLabel.entity == "dma_metrics"))}


# --------------------------------------------------------------------------- metrics helpers


def _prf(pairs: list[tuple[str, str]]) -> dict:
    out = {}
    for c in CLASSES:
        tp = sum(1 for t, p in pairs if t == c and p == c)
        fp = sum(1 for t, p in pairs if t != c and p == c)
        fn = sum(1 for t, p in pairs if t == c and p != c)
        out[c] = {"support": tp + fn, "precision": round(tp / (tp + fp), 3) if tp + fp else None,
                  "recall": round(tp / (tp + fn), 3) if tp + fn else None, "tp": tp, "fp": fp, "fn": fn}
    return out


def _confusion(pairs: list[tuple[str, str]]) -> dict:
    return {t: {p: sum(1 for a, b in pairs if a == t and b == p) for p in CLASSES} for t in CLASSES}


def _auc(y: list[int], s: list[float]) -> float | None:
    from sklearn.metrics import roc_auc_score

    return round(float(roc_auc_score(y, s)), 3) if 0 < sum(y) < len(y) else None


def _ranking_quality(order: list[str], relevant: set[str]) -> dict:
    pos = {d: i + 1 for i, d in enumerate(order)}
    first = min(pos[d] for d in relevant)
    return {"p_at_2": round(len(set(order[:2]) & relevant) / min(2, len(relevant)), 3), "mrr": round(1 / first, 3),
            "relevant_on_top": max(pos[d] for d in relevant) == len(relevant),
            "relevant_ranks": {d: pos[d] for d in sorted(relevant)}}


# --------------------------------------------------------------------------- R1 / R2


def eval_r1_r2(session, models) -> dict:
    from app.ml.features import compute_features
    from app.roles.data import load_bundle
    from app.roles.temporal import classify
    from app.timeutil import iso_z

    labels = _labels(session)
    bundle = load_bundle(session, datetime(2100, 1, 1))  # the app works in naive UTC
    gen, real, skipped, billing_noflag, r2 = [], [], 0, [], []
    per_day: dict[tuple[str, date], dict] = {}
    for dma in bundle.dma_ids:
        df = bundle.metrics_for(dma)
        for idx, row in enumerate(df.itertuples()):
            ts = row.ts.to_pydatetime()
            f = compute_features(df, idx)
            pred_raw = classify(f)[0] if (f is not None and f.n_baseline_days >= 7) else None
            if pred_raw is not None and ts.hour == 0:
                per_day[(dma, ts.date())] = {"pred": pred_raw, "cusum": f.cusum, "nf_ratio": round(f.nf_ratio, 3)}
            lab = labels.get(f"{dma}|{iso_z(ts)}")
            if lab is None:
                continue
            truth, source = TRUTH_CLASS[lab[0]], lab[1]
            if pred_raw is None:
                skipped += 1
                continue
            rec = {"dma": dma, "ts": iso_z(ts), "source": source, "tag": lab[0], "truth": truth,
                   "pred_raw": pred_raw, "pred": PRED_CLASS[pred_raw]}
            (gen if source == "generated" else real).append(rec)
            learned = models.hydraulic_proba(f.share_ratio - 1, f.inflow_ratio - 1) if models else None
            hand = min(1.0, max(0.0, (f.share_ratio - 1) / 0.15))
            r2.append({"source": source, "y": int(truth == "physical_loss"), "learned": learned, "hand": hand})
            if truth == "billing_artifact":
                df2 = df.copy()
                df2.at[df2.index[idx], "flags"] = [x for x in (row.flags or []) if x != "billing_batch"]
                f2 = compute_features(df2, idx)
                billing_noflag.append({"dma": dma, "ts": iso_z(ts), "source": source,
                                       "pred_with_flag": pred_raw, "pred_without_flag": classify(f2)[0]})

    def first_detection(dma: str, start: date, end: date) -> dict:
        day = start
        while day <= end:
            d = per_day.get((dma, day))
            if d and PRED_CLASS[d["pred"]] == "physical_loss":
                return {"dma": dma, "event_start": str(start), "first_flagged": str(day),
                        "delay_days": (day - start).days, "pattern": d["pred"], "nf_ratio": d["nf_ratio"],
                        "cusum_onset": d["cusum"]["onset"], "cusum_alarm": d["cusum"]["alarm_date"]}
            day += timedelta(days=1)
        return {"dma": dma, "event_start": str(start), "first_flagged": None, "delay_days": None}

    delays = [first_detection(d, s, e) | {"data": "generated"} for d, s, e in GENERATED_LEAKS]
    delays.append(first_detection("DMA-MDP-007", date(2025, 11, 30), date(2025, 12, 3)) | {"data": "provided"})
    delays.append(first_detection("DMA-GUL-014", date(2025, 12, 1), date(2025, 12, 1)) | {"data": "provided"})
    gul_early = [{"day": str(d), "pred": v["pred"], "nf_ratio": v["nf_ratio"], "cusum_onset": v["cusum"]["onset"],
                  "cusum_alarm": v["cusum"]["alarm_date"]}
                 for (dma, d), v in sorted(per_day.items()) if dma == "DMA-GUL-014" and d >= date(2025, 11, 28)]
    ok_days = [r for r in gen if r["truth"] == "normal"]
    false_alarms = [r for r in ok_days if r["pred"] == "physical_loss"]

    def auc_rows(rows):
        rows = [r for r in rows if r["learned"] is not None]
        y = [r["y"] for r in rows]
        return {"n": len(rows), "positives": sum(y), "auc_learned": _auc(y, [r["learned"] for r in rows]),
                "auc_hand_set": _auc(y, [r["hand"] for r in rows])}

    return {
        "r1": {
            "generated": {"n": len(gen), "skipped_short_baseline": skipped,
                          "per_class": _prf([(r["truth"], r["pred"]) for r in gen]),
                          "confusion": _confusion([(r["truth"], r["pred"]) for r in gen]),
                          "false_alarms_on_ok_days": {"n_ok_days": len(ok_days), "physical_flags": len(false_alarms),
                                                      "rows": false_alarms}},
            "real": {"n": len(real), "rows": real, "per_class": _prf([(r["truth"], r["pred"]) for r in real]),
                     "correct": sum(r["truth"] == r["pred"] for r in real)},
            "billing_without_flag": billing_noflag,
            "detection_delay": delays,
            "gul_days": gul_early,
        },
        "r2": {"generated_in_sample": auc_rows([r for r in r2 if r["source"] == "generated"]),
               "real_out_of_sample": auc_rows([r for r in r2 if r["source"] != "generated"])},
    }


# --------------------------------------------------------------------------- R3


def _groups(ann: list[dict]) -> dict[str, str]:
    by = {a["report_id"]: a for a in ann}

    def root(rid):
        seen = set()
        while by[rid]["dedup_of"] and rid not in seen:
            seen.add(rid)
            rid = by[rid]["dedup_of"]
        return rid

    return {rid: root(rid) for rid in by}


def _pairs(group_of: dict[str, str | None]) -> set[frozenset]:
    ids = sorted(k for k, g in group_of.items() if g)
    return {frozenset((a, b)) for i, a in enumerate(ids) for b in ids[i + 1:] if group_of[a] == group_of[b]}


def _pair_prf(pred: set, truth: set) -> dict:
    tp = len(pred & truth)
    return {"truth_pairs": len(truth), "predicted_pairs": len(pred), "tp": tp,
            "precision": round(tp / len(pred), 3) if pred else None,
            "recall": round(tp / len(truth), 3) if truth else None}


def eval_r3(session, models) -> dict:
    from app.clock import get_as_of
    from app.roles.data import load_bundle
    from app.roles.reports_nlp import annotate

    hand = {r["report_id"]: r for r in csv.DictReader(HAND_LABELS.open(encoding="utf-8"))}
    bundle = load_bundle(session, get_as_of(session))
    ann = {a["report_id"]: a for a in annotate(bundle, models)}
    rows = []
    for rid, h in hand.items():
        a = ann[rid]
        rows.append({"report_id": rid, "pack_language": a["language"], "detected": a["detected_language"],
                     "true_language": h["language"], "resolved_dma": a["resolved_dma_id"], "method": a["resolution_method"],
                     "true_dma": h["dma_id"], "intent": a["intent"], "true_intent": h["intent"]})

    def acc(key_pred, key_true):
        return {"correct": sum(r[key_pred] == r[key_true] for r in rows), "n": len(rows)}

    pack_lang = sum(r["pack_language"] == r["true_language"] for r in rows)
    truth_dups = _pairs({k: (h["dup_group"] or None) for k, h in hand.items()})
    truth_incidents = _pairs({k: h["incident"] for k, h in hand.items()})

    blind = copy.deepcopy(bundle)
    for r in blind.reports:
        r["duplicate_of"] = None
    ann_blind = annotate(blind, models)
    # Reports sharing a dedup root are one duplicate group; a report alone in its group forms no pair.
    pred_dups = _pairs({k: g for k, g in _groups(ann_blind).items() if k in hand})
    pred_dups_with = _pairs({k: g for k, g in _groups(list(ann.values())).items() if k in hand})
    inc_blind = {a["report_id"]: a["cluster_id"] for a in ann_blind if a["report_id"] in hand}
    inc_with = {k: a["cluster_id"] for k, a in ann.items() if k in hand}
    return {
        "rows": rows,
        "language": acc("detected", "true_language") | {"pack_labels_correct": pack_lang},
        "dma": acc("resolved_dma", "true_dma"),
        "intent": acc("intent", "true_intent"),
        "dedup_with_pack_labels": _pair_prf(pred_dups_with, truth_dups),
        "dedup_labels_hidden": _pair_prf(pred_dups, truth_dups),
        "incidents_with_pack_labels": _pair_prf(_pairs(inc_with), truth_incidents),
        "incidents_labels_hidden": _pair_prf(_pairs(inc_blind), truth_incidents),
        "incident_count_hidden": len({v for v in inc_blind.values() if v}),
        "incident_count_truth": len({h["incident"] for h in hand.values()}),
        "dup_type_hidden": {a["report_id"]: a["dup_type"] for a in ann_blind if a["dup_type"]},
    }


# --------------------------------------------------------------------------- ranking and ablation


def rank(session, models, faults: set[str], as_of: datetime | None = None) -> tuple[str, list[dict]]:
    from app.clock import get_as_of
    from app.fusion.policy import fuse
    from app.fusion.recompute import _rank
    from app.roles.pipeline import run_roles

    as_of = as_of or get_as_of(session)
    run = run_roles(session, as_of, set(faults), models=models)
    bundle, outputs = run.pop("bundle"), run["outputs"]
    decisions = {d: fuse(d, outputs[d], as_of=as_of, work_orders=bundle.work_orders) for d in bundle.dma_ids}
    # A role that is down for every DMA without being switched off means a broken run, not a result.
    broken = [r for r in ROLES if r not in faults and all(outputs[d][r]["status"] == "down" for d in bundle.dma_ids)]
    if broken:
        raise RuntimeError(f"roles failed at {as_of}: {broken}: {[outputs[bundle.dma_ids[0]][r]['note'] for r in broken]}")
    ranker, pr, _ = _rank(decisions, outputs, models, set(faults))
    order = sorted(decisions, key=lambda d: (-pr[d][0], -decisions[d].evidence_score, d))
    return ranker, [{"dma": d, "priority": round(pr[d][0], 2), "band": decisions[d].band,
                     "review": decisions[d].review_required, "pattern": decisions[d].patterns[0],
                     "next": decisions[d].next_action} for d in order]


def eval_ranking_and_ablation(tmp: Path, template: Path, data_dir: Path, models) -> dict:
    states = {}
    for name, (scenarios, relevant) in STATES.items():
        session = _state(tmp, template, data_dir, name, scenarios)
        try:
            runs = {}
            for label, faults in [("full", set()), ("fallback", {"ranker"})] + [(f"no_{r}", {r}) for r in ROLES]:
                ranker, items = rank(session, models, faults)
                order = [i["dma"] for i in items]
                q = _ranking_quality(order, relevant)
                decoy = DECOYS.get(name)
                prio = {i["dma"]: i["priority"] for i in items}
                q["lowest_relevant_priority"] = min(prio[d] for d in relevant)
                q["highest_other_priority"] = max(v for d, v in prio.items() if d not in relevant)
                runs[label] = {"ranker": ranker, "order": order, "items": items, **q,
                               "decoy": decoy, "decoy_rank": order.index(decoy) + 1 if decoy else None}
            full = runs["full"]["order"]
            for label, r in runs.items():
                r["rank_changes"] = sum(1 for i, d in enumerate(r["order"]) if full[i] != d)
                r["top2_changed"] = r["order"][:2] != full[:2]
            states[name] = {"scenarios": list(scenarios), "relevant": sorted(relevant), "runs": runs}
        finally:
            session.close()

    # Generated leak days: in sample for the learned ranker (trained on these days), not for the R1 rules.
    session = _state(tmp, template, data_dir, "generated-days", ())
    gen_days = []
    try:
        for dma, start, end in GENERATED_LEAKS:
            day = start
            while day <= end:
                as_of = datetime(day.year, day.month, day.day, 18, 30)  # naive UTC, like the app
                row = {"day": str(day), "leak_dma": dma}
                for label, faults in (("learned", set()), ("fallback", {"ranker"})):
                    _, items = rank(session, models, faults, as_of)
                    order = [i["dma"] for i in items]
                    row[label] = order.index(dma) + 1
                gen_days.append(row)
                day += timedelta(days=1)
    finally:
        session.close()

    def summary(key: str) -> dict:
        rr = [1 / r[key] for r in gen_days]
        return {"days": len(gen_days), "mrr": round(sum(rr) / len(rr), 3),
                "hit_at_1": sum(r[key] == 1 for r in gen_days), "hit_at_2": sum(r[key] <= 2 for r in gen_days)}

    return {"states": states, "generated_leak_days": {"rows": gen_days, "learned": summary("learned"),
                                                      "fallback": summary("fallback")}}


# --------------------------------------------------------------------------- markdown


def _short(d: str) -> str:
    return d.removeprefix("DMA-")


def markdown(res: dict) -> str:
    out = []
    r1 = res["r1"]
    g = r1["generated"]
    out.append(f"### R1 on the generated history ({g['n']} labelled days with a 7+ day baseline; "
               f"{g['skipped_short_baseline']} early days skipped)\n")
    out.append("| Pattern | Days | Precision | Recall |\n|---|---|---|---|")
    for c in CLASSES:
        m = g["per_class"][c]
        out.append(f"| {c} | {m['support']} | {m['precision']} | {m['recall']} |")
    out.append("\nConfusion (rows = tag, columns = R1 pattern):\n")
    out.append("| tag \\ R1 | " + " | ".join(CLASSES) + " |\n|---|" + "---|" * len(CLASSES))
    for t in CLASSES:
        out.append(f"| {t} | " + " | ".join(str(g["confusion"][t][p]) for p in CLASSES) + " |")
    fa = g["false_alarms_on_ok_days"]
    out.append(f"\nFalse physical-loss flags on ordinary generated days: **{fa['physical_flags']} of {fa['n_ok_days']}**.\n")
    rl = r1["real"]
    out.append(f"### R1 on every real tagged row ({rl['correct']} of {rl['n']} match the tag)\n")
    out.append("| DMA | Day | Source | Tag | R1 pattern | Match |\n|---|---|---|---|---|---|")
    for r in rl["rows"]:
        out.append(f"| {_short(r['dma'])} | {r['ts'][:10]} | {r['source']} | {r['tag']} | {r['pred_raw']} | "
                   f"{'yes' if r['truth'] == r['pred'] else '**no**'} |")
    out.append("\n### Billing artifacts with the `billing_batch` flag removed\n")
    out.append("| DMA | Day | Source | With flag | Without flag |\n|---|---|---|---|---|")
    for r in r1["billing_without_flag"]:
        out.append(f"| {_short(r['dma'])} | {r['ts'][:10]} | {r['source']} | {r['pred_with_flag']} | {r['pred_without_flag']} |")
    out.append("\n### Detection delay\n")
    out.append("| DMA | Data | Leak starts (tag) | First flagged | Delay | Pattern | NF vs baseline | CUSUM onset / alarm |\n|---|---|---|---|---|---|---|---|")
    for d in r1["detection_delay"]:
        out.append(f"| {_short(d['dma'])} | {d['data']} | {d['event_start']} | {d.get('first_flagged')} | "
                   f"{d.get('delay_days')} d | {d.get('pattern')} | {d.get('nf_ratio')} | "
                   f"{d.get('cusum_onset')} / {d.get('cusum_alarm')} |")
    out.append("\nGUL-014 day by day (provided rows):\n")
    out.append("| Day | R1 pattern | NF vs baseline | CUSUM onset / alarm |\n|---|---|---|---|")
    for d in r1["gul_days"]:
        out.append(f"| {d['day']} | {d['pred']} | {d['nf_ratio']} | {d['cusum_onset']} / {d['cusum_alarm']} |")
    r2 = res["r2"]
    out.append("\n### R2 night-flow-share component: learned vs hand-set (AUC for physical loss)\n")
    out.append("| Rows | n | Leak rows | AUC learned | AUC hand-set |\n|---|---|---|---|---|")
    for k, lab in (("generated_in_sample", "generated (in sample for the learned model)"),
                   ("real_out_of_sample", "real tagged rows (out of sample)")):
        m = r2[k]
        out.append(f"| {lab} | {m['n']} | {m['positives']} | {m['auc_learned']} | {m['auc_hand_set']} |")
    r3 = res["r3"]
    out.append("\n### R3 on the 15 real reports\n")
    out.append("| Check | Result |\n|---|---|")
    out.append(f"| Language (detected vs hand label) | {r3['language']['correct']} / {r3['language']['n']} "
               f"(the pack's own labels: {r3['language']['pack_labels_correct']} / {r3['language']['n']}) |")
    out.append(f"| DMA resolution | {r3['dma']['correct']} / {r3['dma']['n']} |")
    out.append(f"| Intent | {r3['intent']['correct']} / {r3['intent']['n']} |")
    for k, lab in (("dedup_with_pack_labels", "Duplicate pairs, pack's duplicate_of used"),
                   ("dedup_labels_hidden", "Duplicate pairs, duplicate_of **hidden**"),
                   ("incidents_with_pack_labels", "Same-incident pairs, duplicate_of used"),
                   ("incidents_labels_hidden", "Same-incident pairs, duplicate_of **hidden**")):
        m = r3[k]
        out.append(f"| {lab} | precision {m['precision']}, recall {m['recall']} ({m['tp']} of {m['truth_pairs']} true pairs, "
                   f"{m['predicted_pairs']} predicted) |")
    out.append(f"| Incidents found with duplicate_of hidden | {r3['incident_count_hidden']} (hand label: {r3['incident_count_truth']}) |")
    out.append("\n| Report | Pack lang | Detected | True | DMA (method) | True DMA | Intent | True intent |\n|---|---|---|---|---|---|---|---|")
    for r in r3["rows"]:
        out.append(f"| {r['report_id']} | {r['pack_language']} | {r['detected']} | {r['true_language']} | "
                   f"{_short(r['resolved_dma'] or '-')} ({r['method']}) | {_short(r['true_dma'])} | {r['intent']} | {r['true_intent']} |")
    rk = res["ranking"]
    out.append("\n### Ranking quality on the real data states (out of sample)\n")
    out.append("P@2 = share of the top 2 that is relevant (out of 1 when only one DMA is relevant). Gap = lowest priority of a "
               "relevant DMA vs highest priority of any other DMA (learned ranker).\n")
    out.append("| State | Relevant | Learned: top 3 | P@2 | MRR | Gap | Fallback: top 3 | P@2 | MRR | Trap DMA rank (learned / fallback) |\n"
               "|---|---|---|---|---|---|---|---|---|---|")
    for name, s in rk["states"].items():
        L, F = s["runs"]["full"], s["runs"]["fallback"]
        decoy = f"{_short(L['decoy'])} #{L['decoy_rank']} / #{F['decoy_rank']}" if L["decoy"] else "-"
        out.append(f"| {name} | {', '.join(_short(d) for d in s['relevant'])} | {', '.join(_short(d) for d in L['order'][:3])} | "
                   f"{L['p_at_2']} | {L['mrr']} | {L['lowest_relevant_priority']} vs {L['highest_other_priority']} | "
                   f"{', '.join(_short(d) for d in F['order'][:3])} | {F['p_at_2']} | {F['mrr']} | {decoy} |")
    gd = rk["generated_leak_days"]
    out.append(f"\nGenerated leak days ({gd['learned']['days']} days, UTT-011 and MOT-012; in sample for the learned ranker): "
               f"learned MRR {gd['learned']['mrr']}, top-1 {gd['learned']['hit_at_1']}, top-2 {gd['learned']['hit_at_2']}; "
               f"fallback MRR {gd['fallback']['mrr']}, top-1 {gd['fallback']['hit_at_1']}, top-2 {gd['fallback']['hit_at_2']}.\n")
    out.append("| Day | Leak DMA | Rank (learned) | Rank (fallback) |\n|---|---|---|---|")
    for r in gd["rows"]:
        out.append(f"| {r['day']} | {_short(r['leak_dma'])} | {r['learned']} | {r['fallback']} |")
    out.append("\n### Ablation: each role switched off in turn\n")
    out.append("Cell = top 3 (P@2 / MRR); **bold** when the top 2 changed; Δ = DMAs whose rank changed (of 8).\n")
    out.append("| State | All roles | " + " | ".join(f"without {ROLE_LABEL[r]}" for r in ROLES) + " |\n|---|---|" + "---|" * len(ROLES))
    for name, s in rk["states"].items():
        cells = []
        for label in ["full"] + [f"no_{r}" for r in ROLES]:
            r = s["runs"][label]
            txt = f"{', '.join(_short(d) for d in r['order'][:3])} ({r['p_at_2']} / {r['mrr']})"
            if label != "full":
                txt = (f"**{txt}**" if r["top2_changed"] else txt) + f" Δ{r['rank_changes']}"
            cells.append(txt)
        out.append(f"| {name} | " + " | ".join(cells) + " |")
    return "\n".join(out) + "\n"


# --------------------------------------------------------------------------- main


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--data-dir", type=Path, default=None, help="Data_Pack/Data_Pack (default: DATA_DIR setting)")
    p.add_argument("--json", type=Path, default=None, help="write full results as JSON")
    p.add_argument("--md", type=Path, default=None, help="write the markdown tables")
    args = p.parse_args(argv)
    if args.data_dir is None:
        from app.config import get_settings

        args.data_dir = Path(get_settings().data_dir)
    data_dir = args.data_dir.resolve()
    tmp = Path(tempfile.mkdtemp(prefix="nrw-eval-"))
    try:
        _env(tmp, data_dir)
        template, models = _template(tmp, data_dir)
        # Every real tagged row: provided samples, A (JTR), holdout (BRD, UTT), D (MDP). A copy, not the template.
        session = _state(tmp, template, data_dir, "r1-all-tags", ("a", "holdout", "d"))
        try:
            res = eval_r1_r2(session, models)
        finally:
            session.close()
        session = _state(tmp, template, data_dir, "b-for-r3", ("b",))
        try:
            res["r3"] = eval_r3(session, models)
        finally:
            session.close()
        res["ranking"] = eval_ranking_and_ablation(tmp, template, data_dir, models)
        from app.ml.training import MODEL_VERSION

        res["meta"] = {"generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                       "models": MODEL_VERSION,
                       "train_rows": models.meta.get("temporal_rows") if models else None}
        md = markdown(res)
        if args.json:
            args.json.parent.mkdir(parents=True, exist_ok=True)
            args.json.write_text(json.dumps(res, indent=1, default=str), encoding="utf-8")
        if args.md:
            args.md.parent.mkdir(parents=True, exist_ok=True)
            args.md.write_text(md, encoding="utf-8")
        sys.stdout.buffer.write(md.encode("utf-8"))  # the Windows console code page cannot print every character
        sys.stdout.flush()
        return 0
    finally:
        from app import db

        try:
            db.get_engine().dispose()
        except Exception:  # noqa: BLE001
            pass
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
