"""R3 Citizen reports NLP role (plan 3.3).

Pipeline per report: normalise -> detect language (fix wrong labels, T3) -> resolve DMA (hint ->
gazetteer -> point-in-polygon -> needs_review; ambiguous places such as a bare "Mirpur" are never
guessed, T5) -> intent (char n-gram TF-IDF + LogisticRegression, negation-aware, T19) -> dedup
(explicit duplicate_of, or char n-gram cosine >= 0.8 within 30 min in the same DMA, T6) -> incident
clustering (same DMA, compatible intent, 2 h window; catches cross-language duplicates).

Scoring uses a credibility-weighted, viral-discounted count: duplicates add little, social-only
floods are discounted, and confidence drops when only one channel reports.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import numpy as np
from rapidfuzz import fuzz
from sklearn.feature_extraction.text import TfidfVectorizer

from app.ml.text import detect_language, intent_text, normalize, normalize_place
from app.ml.training import ModelBundle
from app.roles.base import RoleOutput, evidence
from app.roles.data import DataBundle
from app.roles.geo import point_in_polygon
from app.timeutil import iso_z

ROLE = "reports"
VERSION = "reports-1.0"
WINDOW_H = 48.0
RECENCY_TAU_H = 12.0
DEDUP_COSINE = 0.80
DEDUP_WINDOW = timedelta(minutes=30)
INCIDENT_WINDOW = timedelta(hours=2)
FUZZY_MIN = 92
INTENT_MIN_PROBA = 0.30  # below this the model is unsure: call it "other" rather than guess
CHANNEL_W = {"call_center": 1.0, "ward_booth": 1.0, "app": 0.9, "social": 0.5}
INTENT_W = {"visible_leak": 1.2, "no_water": 1.0, "low_pressure": 0.9, "dirty_water": 0.5, "waterlogging": 0.2,
            "other": 0.2}
INTENT_GROUP = {"no_water": "supply", "low_pressure": "supply", "visible_leak": "supply", "dirty_water": "quality",
                "waterlogging": "drainage", "other": "any"}
DUP_WEIGHT = 0.1
_KEYWORDS = {  # fallback only, when the intent model is unavailable
    "no_water": ("পানি নেই", "পানি নাই", "আসে না", "no water", "dry", "pani nai", "pani nei", "ashe na"),
    "low_pressure": ("চাপ", "pressure", "trickle", "chap", "kom"),
    "visible_leak": ("leak", "burst", "লিক", "ফেটে", "futa"),
    "dirty_water": ("ময়লা", "dirty", "moyla", "smell"),
    "waterlogging": ("জলাবদ্ধ", "waterlog", "drain"),
}


@dataclass
class GazEntry:
    alias: str
    dma_id: str
    landmark: str
    lat: float
    lon: float


@dataclass
class ReportAnalysis:
    outputs: dict[str, RoleOutput]
    annotations: list[dict] = field(default_factory=list)
    unresolved: list[dict] = field(default_factory=list)


class Gazetteer:
    def __init__(self, landmarks: list[dict]):
        self.entries: list[GazEntry] = []
        for lm in landmarks:
            names = {lm["landmark"], *(lm["aliases"] or [])}
            for name in names:
                alias = normalize_place(name)
                if alias:
                    self.entries.append(GazEntry(alias, lm["dma_id"], lm["landmark"], lm["lat"], lm["lon"]))
        heads: dict[str, set[str]] = defaultdict(set)
        for e in self.entries:
            heads[e.alias.split()[0]].add(e.dma_id)
        self.ambiguous_heads = {h: d for h, d in heads.items() if len(d) > 1}

    def exact(self, text: str) -> list[GazEntry]:
        padded = " " + normalize_place(text)
        return [e for e in self.entries if (" " + e.alias) in padded]  # token-start match keeps Bangla suffixes

    def fuzzy(self, text: str) -> list[GazEntry]:
        norm = normalize_place(text)
        return [e for e in self.entries
                if len(e.alias) >= 5 and len(e.alias) <= len(norm) and fuzz.partial_ratio(e.alias, norm) >= FUZZY_MIN]

    def strip_places(self, text: str) -> str:
        """Remove place names so they cannot sway the intent model (longest alias first)."""
        padded = " " + normalize_place(text) + " "
        for alias in sorted({e.alias for e in self.entries}, key=len, reverse=True):
            padded = padded.replace(" " + alias, " ")
        return " ".join(padded.split())

    def ambiguous(self, text: str) -> dict[str, set[str]]:
        return {t: self.ambiguous_heads[t] for t in normalize_place(text).split() if t in self.ambiguous_heads}


def resolve(report: dict, gaz: Gazetteer, dmas: dict[str, dict]) -> dict:
    """Return {dma_id, method, needs_review, reason, point}."""
    hint = report.get("dma_id_hint")
    sources = [s for s in (report.get("landmark"), report.get("text")) if s]
    matches = [e for s in sources for e in gaz.exact(s)]
    found = {e.dma_id for e in matches}
    point = (report["lat"], report["lon"]) if report.get("lat") is not None and report.get("lon") is not None else None
    if hint and hint in dmas:
        conflict = len(found) == 1 and hint not in found
        return {"dma_id": hint, "method": "hint", "needs_review": conflict,
                "reason": f"hint {hint} conflicts with place name ({next(iter(found))})" if conflict else None,
                "point": point or _entry_point(matches, hint)}
    if len(found) == 1:
        dma_id = next(iter(found))
        return {"dma_id": dma_id, "method": "gazetteer", "needs_review": False, "reason": None,
                "point": point or _entry_point(matches, dma_id)}
    if not found:
        fuzzy = [e for s in sources for e in gaz.fuzzy(s)]
        f_found = {e.dma_id for e in fuzzy}
        if len(f_found) == 1:
            dma_id = next(iter(f_found))
            return {"dma_id": dma_id, "method": "gazetteer_fuzzy", "needs_review": False, "reason": None,
                    "point": point or _entry_point(fuzzy, dma_id)}
    if point is not None:
        inside = [d for d, info in dmas.items() if point_in_polygon(point[0], point[1], info.get("geometry"))]
        if len(inside) == 1:
            return {"dma_id": inside[0], "method": "polygon", "needs_review": False, "reason": None, "point": point}
    if len(found) > 1:
        reason = f"ambiguous place: matches {', '.join(sorted(found))}"
    else:
        amb = {t: d for s in sources for t, d in gaz.ambiguous(s).items()}
        reason = ("ambiguous place: " + "; ".join(f"'{t}' could be {' or '.join(sorted(d))}" for t, d in amb.items())
                  if amb else "no location match")
    return {"dma_id": None, "method": "unresolved", "needs_review": True, "reason": reason, "point": point}


def _entry_point(entries: list[GazEntry], dma_id: str) -> tuple[float, float] | None:
    for e in entries:
        if e.dma_id == dma_id:
            return (e.lat, e.lon)
    return None


def classify_intent(text: str, models: ModelBundle | None) -> tuple[str, float]:
    proba = models.intent_proba(text) if models else None
    if proba:
        best = max(proba, key=proba.get)
        if proba[best] < INTENT_MIN_PROBA:
            return "other", round(proba[best], 4)
        return best, round(proba[best], 4)
    norm = intent_text(text)
    for intent, words in _KEYWORDS.items():
        if any(normalize(w) in norm for w in words):
            return intent, 0.5
    return "other", 0.3


def _compatible(a: str, b: str) -> bool:
    ga, gb = INTENT_GROUP.get(a, "any"), INTENT_GROUP.get(b, "any")
    return ga == gb or "any" in (ga, gb)


def _root(rid: str, by_id: dict[str, dict]) -> str:
    seen = set()
    while by_id[rid].get("duplicate_of") in by_id and rid not in seen:
        seen.add(rid)
        rid = by_id[rid]["duplicate_of"]
    return rid


def annotate(bundle: DataBundle, models: ModelBundle | None) -> list[dict]:
    """Per-report annotations (language, DMA, intent, dedup, incident) for every report up to AS_OF."""
    gaz = Gazetteer(bundle.landmarks)
    reports = sorted(bundle.reports, key=lambda r: (r["ts"], r["report_id"]))
    by_id = {r["report_id"]: r for r in reports}
    ann: dict[str, dict] = {}
    for r in reports:
        loc = resolve(r, gaz, bundle.dmas)
        if r.get("reported_intent") in INTENT_W:  # the citizen picked the problem type on the web form
            intent, intent_conf, intent_source = r["reported_intent"], 1.0, "citizen"
        else:
            intent, intent_conf = classify_intent(gaz.strip_places(r["text"]), models)
            intent_source = "model"
        detected = detect_language(r["text"])
        age_h = (bundle.as_of - r["ts"]).total_seconds() / 3600
        ann[r["report_id"]] = {
            "report_id": r["report_id"], "ts": iso_z(r["ts"]), "channel": r["channel"], "text": r["text"],
            "landmark": r.get("landmark"), "language": r["language"], "detected_language": detected,
            "language_corrected": detected != r["language"], "resolved_dma_id": loc["dma_id"],
            "resolution_method": loc["method"], "needs_review": loc["needs_review"], "review_reason": loc["reason"],
            "point": list(loc["point"]) if loc["point"] else None, "intent": intent, "intent_confidence": intent_conf,
            "intent_source": intent_source,
            "dedup_of": None, "dup_type": None, "cluster_id": None, "age_h": round(age_h, 2),
            "in_window": 0 <= age_h <= WINDOW_H,
        }

    # Level 1: explicit duplicate_of (followed to the root), then text similarity in the same DMA.
    for r in reports:
        a = ann[r["report_id"]]
        if r.get("duplicate_of") in by_id:
            a["dedup_of"], a["dup_type"] = _root(r["report_id"], by_id), "explicit"
    texts = [normalize(r["text"]) for r in reports]
    if len(texts) >= 2:
        vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5)).fit(texts)
        matrix = vec.transform(texts)
        sims = (matrix @ matrix.T).toarray()
        for i, r in enumerate(reports):
            a = ann[r["report_id"]]
            if a["dedup_of"] or a["resolved_dma_id"] is None:
                continue
            for j in range(i - 1, -1, -1):
                prev = reports[j]
                p = ann[prev["report_id"]]
                if r["ts"] - prev["ts"] > DEDUP_WINDOW:
                    break
                # Two web-form reports share the form's wording for the problem type, so similar text does not mean
                # one copied the other; they are still grouped into the same incident below.
                if r.get("reported_intent") and prev.get("reported_intent"):
                    continue
                if p["dedup_of"] is None and p["resolved_dma_id"] == a["resolved_dma_id"] and sims[i, j] >= DEDUP_COSINE:
                    a["dedup_of"], a["dup_type"] = prev["report_id"], "similar"
                    a["similarity"] = round(float(sims[i, j]), 3)
                    break

    # Level 2: incident clustering (same DMA, compatible intent, 2 h window).
    incidents: dict[str, list[dict]] = defaultdict(list)  # dma -> [{id, start, group, intents}]
    for r in reports:
        a = ann[r["report_id"]]
        dma_id = a["resolved_dma_id"]
        if dma_id is None:
            continue
        if a["dedup_of"]:
            a["cluster_id"] = ann[a["dedup_of"]]["cluster_id"]
            if a["cluster_id"]:
                continue
        target = None
        for inc in incidents[dma_id]:
            if r["ts"] - inc["start"] <= INCIDENT_WINDOW and any(_compatible(a["intent"], i) for i in inc["intents"]):
                target = inc
                break
        if target is None:
            target = {"id": f"INC-{dma_id.removeprefix('DMA-')}-{r['ts']:%Y%m%d%H%M}", "start": r["ts"], "intents": set()}
            incidents[dma_id].append(target)
        target["intents"].add(a["intent"])
        a["cluster_id"] = target["id"]
    return [ann[r["report_id"]] for r in reports]


def _span_text(start: datetime, end: datetime) -> str:
    minutes = (end - start).total_seconds() / 60
    return f"{minutes:.0f} min" if minutes < 90 else f"{minutes / 60:.1f} h"


def analyze(bundle: DataBundle, models: ModelBundle | None) -> ReportAnalysis:
    annotations = annotate(bundle, models)
    outputs: dict[str, RoleOutput] = {}
    for dma_id in bundle.dma_ids:
        mine = [a for a in annotations if a["resolved_dma_id"] == dma_id and a["in_window"]]
        if not mine:
            outputs[dma_id] = RoleOutput(role=ROLE, dma_id=dma_id, score=0.0, confidence=0.8, status="ok",
                                         version=VERSION, note=f"no citizen reports in the last {WINDOW_H:.0f} h",
                                         details={"raw": 0, "unique": 0, "incidents": []})
            continue
        effective = 0.0
        for a in mine:
            recency = math.exp(-a["age_h"] / RECENCY_TAU_H)
            ch = CHANNEL_W.get(a["channel"], 0.5)
            effective += (DUP_WEIGHT * ch if a["dedup_of"] else ch * INTENT_W.get(a["intent"], 0.2)) * recency
        value = 1 - math.exp(-effective / 3)
        channels = Counter(a["channel"] for a in mine)
        social_share = channels.get("social", 0) / len(mine)
        confidence = 0.8 * (0.8 if len(channels) == 1 else 1.0) * (1 - 0.4 * social_share)
        unique = [a for a in mine if not a["dedup_of"]]
        intents = Counter(a["intent"] for a in unique)

        incident_rows, ev = [], []
        by_cluster: dict[str, list[dict]] = defaultdict(list)
        for a in mine:
            by_cluster[a["cluster_id"]].append(a)
        for n, (cid, rows) in enumerate(sorted(by_cluster.items(), key=lambda kv: kv[1][0]["ts"]), start=1):
            u = [x for x in rows if not x["dedup_of"]]
            explicit = sum(1 for x in rows if x["dup_type"] == "explicit")
            similar = sum(1 for x in rows if x["dup_type"] == "similar")
            pts = [x["point"] for x in rows if x["point"]]
            point = [round(float(np.mean([p[0] for p in pts])), 5), round(float(np.mean([p[1] for p in pts])), 5)] \
                if pts else None
            ch = Counter(x["channel"] for x in rows)
            place = Counter(x["landmark"] for x in rows if x["landmark"]).most_common(1)
            place_txt = f" near {place[0][0]}" if place else ""
            ts0, ts1 = datetime.fromisoformat(rows[0]["ts"][:-1]), datetime.fromisoformat(rows[-1]["ts"][:-1])
            ch_txt = ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in ch.most_common())
            incident_rows.append({"incident_id": cid, "report_ids": [x["report_id"] for x in rows],
                                  "unique_ids": [x["report_id"] for x in u], "raw": len(rows), "unique": len(u),
                                  "explicit_duplicates": explicit, "similar_duplicates": similar,
                                  "channels": dict(ch), "intents": dict(Counter(x["intent"] for x in u)),
                                  "start": rows[0]["ts"], "end": rows[-1]["ts"], "point": point,
                                  "landmark": place[0][0] if place else None})
            dups = len(rows) - len(u)
            if len(rows) == 1:
                rc_txt = f"1 report{place_txt} ({ch_txt.rsplit(' ', 1)[0]})"
            else:
                rc_txt = (f"{len(rows)} reports in {_span_text(ts0, ts1)}{place_txt}: {len(u)} unique, {dups} "
                          f"duplicate{'' if dups == 1 else 's'}; channels: {ch_txt}")
            ev.append(evidence(f"ev-rc-{dma_id.removeprefix('DMA-')}-{n:02d}", "reports", rc_txt,
                               "citizen_reports", rows[-1]["ts"], len(u), None))
        corrected = sum(1 for a in mine if a["language_corrected"])
        langs = Counter(a["detected_language"] for a in mine)
        patterns = ["report_cluster"] if any(r["unique"] >= 2 or r["raw"] >= 3 for r in incident_rows) else []
        notes = []
        if social_share >= 0.5:
            notes.append(f"{channels.get('social', 0)} of {len(mine)} reports from social media (viral discount applied)")
        if len(channels) == 1:
            notes.append("single reporting channel")
        outputs[dma_id] = RoleOutput(
            role=ROLE, dma_id=dma_id, score=round(value, 4), confidence=round(confidence, 4), status="ok",
            version=VERSION, patterns=patterns,
            hypotheses={k: round(v / max(1, len(unique)), 4) for k, v in intents.items()},
            evidence=ev, data_as_of=max(a["ts"] for a in mine), note="; ".join(notes) or None,
            details={"raw": len(mine), "unique": len(unique), "effective_weight": round(effective, 4),
                     "channels": dict(channels), "social_share": round(social_share, 4),
                     "languages": dict(langs), "language_labels_corrected": corrected,
                     "resolution_methods": dict(Counter(a["resolution_method"] for a in mine)),
                     "incidents": incident_rows},
        )
    unresolved = [a for a in annotations if a["resolved_dma_id"] is None]
    return ReportAnalysis(outputs=outputs, annotations=annotations, unresolved=unresolved)


def run(bundle: DataBundle, models: ModelBundle | None) -> dict[str, RoleOutput]:
    return analyze(bundle, models).outputs
