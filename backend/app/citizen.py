"""Citizen complaint form (public, anonymous).

A complaint goes through the normal ingest path as one `citizen_reports` row (channel `app`, source `citizen_web`),
then the queue is recomputed, exactly like any other report. Nothing about the person is stored: no name, phone or
IP address. The client address is used only in memory, hashed, to limit how many reports one device can send.

What the citizen is told is kept honest: a report is evidence for the control room, not a work order. The status
lookup says whether the area is under investigation; it never promises a crew visit.
"""
from __future__ import annotations

import hashlib
import re
import secrets
import threading
import time
from collections import deque
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cases import state_machine as sm
from app.clock import get_as_of
from app.config import get_settings
from app.ingest.service import ingest_records
from app.ml.text import detect_language
from app.models import Case, CitizenReport, Dma
from app.timeutil import dhaka_str, iso_z

SOURCE = "citizen_web"
CHANNEL = "app"  # the provided schema allows app | call_center | social | ward_booth; a web form is the app channel
REF_PREFIX = "RPT-W-"
_REF_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I/L: easy to read out over the phone
DETAILS_MAX = 500
LANDMARK_MAX = 80

Problem = Literal["no_water", "low_pressure", "visible_leak", "dirty_water", "waterlogging", "other"]

# The sentence stored for each problem type, in the language the form was used in. The citizen's own words follow it.
PHRASES: dict[str, dict[str, str]] = {
    "no_water": {"bn": "আমাদের এলাকায় কলে পানি নেই", "en": "No water in our taps"},
    "low_pressure": {"bn": "পানির চাপ খুব কম", "en": "Water pressure is very low"},
    "visible_leak": {"bn": "পাইপ ফেটে রাস্তায় পানি পড়ছে", "en": "A pipe is leaking water onto the road"},
    "dirty_water": {"bn": "কলের পানি ময়লা ও দুর্গন্ধযুক্ত", "en": "Tap water is dirty and smells bad"},
    "waterlogging": {"bn": "রাস্তায় জলাবদ্ধতা, পানি জমে আছে", "en": "Waterlogging on the street"},
    "other": {"bn": "পানি সরবরাহে অন্য সমস্যা", "en": "Another problem with the water service"},
}

# Bangla names for the area list (English names come from dma_master).
AREA_NAMES_BN: dict[str, str] = {
    "DMA-GUL-014": "মোহাম্মদপুর বেড়িবাঁধ",
    "DMA-DHN-003": "ধানমন্ডি রোড ২৭ (পশ্চিম)",
    "DMA-MDP-007": "মিরপুর-১০ ব্লক এ",
    "DMA-UTT-011": "উত্তরা সেক্টর ৭",
    "DMA-JTR-002": "যাত্রাবাড়ী কদমতলী",
    "DMA-BRD-005": "জনসন রোড",
    "DMA-MOT-012": "মতিঝিল বাণিজ্যিক এলাকা",
    "DMA-MDP-019": "মিরপুর-১২ পল্লবী",
}

_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    text = " ".join(_CONTROL.sub(" ", value).split())
    return text or None


class ComplaintIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    area: str | None = Field(None, max_length=16, description="dma_id from GET /api/citizen/areas, or null if unsure")
    problem: Problem
    details: str | None = Field(None, max_length=DETAILS_MAX * 2)  # checked again after cleaning
    landmark: str | None = Field(None, max_length=LANDMARK_MAX * 2)
    lang: Literal["bn", "en"] = "bn"

    @field_validator("details", "landmark", "area")
    @classmethod
    def _strip(cls, v: str | None) -> str | None:
        return _clean(v)

    @field_validator("details")
    @classmethod
    def _details_len(cls, v: str | None) -> str | None:
        if v is not None and len(v) > DETAILS_MAX:
            raise ValueError(f"details must be at most {DETAILS_MAX} characters")
        return v

    @field_validator("landmark")
    @classmethod
    def _landmark_len(cls, v: str | None) -> str | None:
        if v is not None and len(v) > LANDMARK_MAX:
            raise ValueError(f"landmark must be at most {LANDMARK_MAX} characters")
        return v


class UnknownArea(ValueError):
    pass


# --------------------------------------------------------------------------- rate limit (in memory, hashed key)

class RateLimiter:
    """At most `limit` reports per `window_s` seconds per client. Keys are salted hashes; nothing is persisted."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()
        self._salt = secrets.token_bytes(16)

    def _key(self, client: str) -> str:
        return hashlib.sha256(self._salt + client.encode()).hexdigest()

    def check(self, client: str) -> float | None:
        """Record a hit and return None, or return the seconds to wait if the client is over the limit."""
        s = get_settings()
        now = time.monotonic()
        with self._lock:
            hits = self._hits.setdefault(self._key(client), deque())
            while hits and now - hits[0] >= s.citizen_rate_window_s:
                hits.popleft()
            if len(hits) >= s.citizen_rate_limit:
                return max(1.0, s.citizen_rate_window_s - (now - hits[0]))
            hits.append(now)
            if len(self._hits) > 10_000:  # bound memory: drop clients with no recent hits
                for k in [k for k, v in self._hits.items() if not v or now - v[-1] >= s.citizen_rate_window_s]:
                    del self._hits[k]
            return None

    def release(self, client: str) -> None:
        """Give back the last hit: a report that was not stored (bad input, database down) does not count."""
        with self._lock:
            hits = self._hits.get(self._key(client))
            if hits:
                hits.pop()

    def clear(self) -> None:
        with self._lock:
            self._hits.clear()


LIMITER = RateLimiter()


# --------------------------------------------------------------------------- service

def areas(session: Session) -> list[dict]:
    return [{"dma_id": d.dma_id, "name_en": d.name, "name_bn": AREA_NAMES_BN.get(d.dma_id, d.name)}
            for d in session.scalars(select(Dma).order_by(Dma.name))]


def compose_text(c: ComplaintIn) -> str:
    """The form's sentence for the problem type, then the citizen's own words as a new sentence."""
    phrase = PHRASES[c.problem][c.lang]
    if not c.details:
        return phrase
    return f"{phrase}. {c.details[0].upper()}{c.details[1:]}"


def _new_ref(session: Session) -> str:
    while True:
        ref = REF_PREFIX + "".join(secrets.choice(_REF_ALPHABET) for _ in range(6))
        if session.get(CitizenReport, ref) is None:
            return ref


def submit(session: Session, c: ComplaintIn) -> str:
    """Store the complaint through the ingest path and return its reference. Raises UnknownArea."""
    if c.area is not None and session.get(Dma, c.area) is None:
        raise UnknownArea(f"unknown area '{c.area}'")
    text = compose_text(c)
    ref = _new_ref(session)
    row = {
        "report_id": ref, "ts": iso_z(get_as_of(session)), "channel": CHANNEL, "text": text,
        "language": detect_language(text), "landmark": c.landmark, "dma_id_hint": c.area,
        "lat": None, "lon": None, "duplicate_of": None, "reported_intent": c.problem,
    }
    result = ingest_records(session, "citizen_reports", [row], source=SOURCE, filename="citizen web form")
    if result.accepted != 1:
        reason = result.rejections[0]["reason"] if result.rejections else "rejected"
        raise ValueError(f"report not accepted: {reason}")
    return ref


def _case_for(session: Session, rep: CitizenReport) -> Case | None:
    """The case that covers this report: one linking it, else the area's latest case still open at report time."""
    if rep.resolved_dma_id is None:
        return None
    cases = list(session.scalars(select(Case).where(Case.dma_id == rep.resolved_dma_id)
                                 .order_by(Case.opened_at.desc(), Case.case_id.desc())))
    for c in cases:
        if rep.report_id in (c.linked_report_ids or []):
            return c
    for c in cases:
        if c.closed_at is None or c.closed_at >= rep.ts:
            return c
    return None


def _stage(rep: CitizenReport, case: Case | None) -> str:
    if rep.resolution_method is None:
        return "processing"  # not yet read by the reports role (the recompute is still running)
    if rep.resolved_dma_id is None:
        return "unplaced"
    if case is None:
        return "recorded"
    if case.status in ("new", "escalated"):
        return "under_review"
    if case.status in sm.ACTIVE_CREW_STATUSES:
        return "crew_assigned"
    if case.status == "resolved":
        return "work_done"
    return "closed"


def status(session: Session, ref: str) -> dict | None:
    rep = session.get(CitizenReport, ref.strip().upper())
    if rep is None or rep.source != SOURCE:
        return None
    case = _case_for(session, rep)
    dma = session.get(Dma, rep.resolved_dma_id) if rep.resolved_dma_id else None
    stage = _stage(rep, case)
    return {
        "reference": rep.report_id,
        "received_at": iso_z(rep.ts),
        "received_at_dhaka": dhaka_str(rep.ts),
        "problem": rep.reported_intent,
        "area": ({"dma_id": dma.dma_id, "name_en": dma.name, "name_bn": AREA_NAMES_BN.get(dma.dma_id, dma.name)}
                 if dma else None),
        "area_from": rep.resolution_method,  # hint (picked from the list) | gazetteer | gazetteer_fuzzy | unresolved
        "stage": stage,
        "repeat_of_earlier": rep.dedup_of is not None,
        "updated_at": iso_z(case.updated_at) if case else None,
        "updated_at_dhaka": dhaka_str(case.updated_at) if case else None,
    }

