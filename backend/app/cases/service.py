"""Case workflow service (plan steps 5.2–5.6).

- Cases are opened automatically after each fusion run (status `new`, **no owner**) when an item's
  priority is at least CASE_OPEN_PRIORITY or its DMA has an open work order. Opening a case is a
  tracking record, never a dispatch.
- Humans move cases through `transition()`; every change appends one `case_audit` row (who, role,
  simulated time, from -> to, note, override flag, snapshot id, policy version).
- A work-order update ingested through the platform (Scenario E) is written to the linked case's audit
  by `system:wo_sync`; a WO closure closes the case (D29).
- Assigned cases hold a crew slot until they close, so crew recommendations respect real commitments.
"""
from __future__ import annotations

import csv
import io
import json
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cases import state_machine as sm
from app.clock import get_as_of
from app.models import Case, CaseAudit, CitizenReport, Crew, Event, WorkOrder
from app.obs.logging import get_logger
from app.obs.metrics import CASE_TRANSITIONS
from app.ranking.crew_optimizer import ACTION_CREW, crew_status_at
from app.snapshots import latest_snapshot
from app.timeutil import iso_z, parse_utc
from app.versions import POLICY_VERSION

log = get_logger("cases")

CASE_OPEN_PRIORITY = 30.0  # D28: leaks score ~90–105, everything else < 5 on the demo data
REOPEN_FACTOR = 1.25  # D28: see _reopen_reason
MAX_LINKED_REPORTS = 20
SYSTEM_FUSION = "system:fusion"
SYSTEM_WO_SYNC = "system:wo_sync"
WO_CLOSED_STATUSES = {"closed", "cancelled"}
AUDIT_COLUMNS = ["id", "case_id", "dma_id", "at", "recorded_at", "actor", "actor_role", "action", "from_status",
                 "to_status", "note", "override", "snapshot_id", "policy_version", "details"]


# --------------------------------------------------------------------------- helpers


def _next_case_id(session: Session) -> str:
    ids = session.scalars(select(Case.case_id)).all()
    n = max((int(i.split("-")[1]) for i in ids if i.startswith("CASE-") and i[5:].isdigit()), default=0)
    return f"CASE-{n + 1:04d}"


def _snapshot_item(session: Session, dma_id: str) -> tuple[int | None, dict | None]:
    snap = latest_snapshot(session)
    if snap is None:
        return None, None
    return snap.id, next((it for it in snap.payload.get("items", []) if it["dma_id"] == dma_id), None)


def _audit(session: Session, case: Case, *, actor: str, role: str, action: str, from_status: str | None,
           to_status: str | None, at: datetime, note: str | None = None, override: bool = False,
           snapshot_id: int | None = None, details: dict | None = None) -> CaseAudit:
    row = CaseAudit(case_id=case.case_id, at=at, actor=actor, actor_role=role, action=action,
                    from_status=from_status, to_status=to_status, note=note, override=override,
                    snapshot_id=snapshot_id, policy_version=POLICY_VERSION, details=details or {})
    session.add(row)
    session.add(Event(kind="case_transition", dma_id=case.dma_id, payload={
        "case_id": case.case_id, "action": action, "from": from_status, "to": to_status, "actor": actor,
        "actor_role": role, "override": override, "snapshot_id": snapshot_id}))
    if from_status != to_status:
        CASE_TRANSITIONS.labels(from_status or "none", to_status or "none").inc()
    # Notes can hold free text from the field: log their length only (PII hygiene, plan 7.3).
    log.info("case_transition", case_id=case.case_id, dma_id=case.dma_id, action=action, from_status=from_status,
             to_status=to_status, actor_role=role, override=override, note_chars=len(note or ""),
             snapshot_id=snapshot_id)
    return row


def _crew_dict(crew: Crew) -> dict:
    return {"crew_id": crew.crew_id, "crew_type": crew.crew_type, "shift_start": crew.shift_start,
            "shift_end": crew.shift_end, "status": crew.status}


def _priority_at_close(session: Session, case: Case) -> float | None:
    row = session.scalars(select(CaseAudit).where(CaseAudit.case_id == case.case_id, CaseAudit.to_status == "closed")
                          .order_by(CaseAudit.id.desc()).limit(1)).first()
    return (row.details or {}).get("priority_at_close") if row else None


# --------------------------------------------------------------------------- opening


def open_case(session: Session, dma_id: str, *, actor: str, role: str, at: datetime, snapshot_id: int | None,
              item: dict | None, reasons: list[str], linked_wo_ids: list[str], linked_report_ids: list[str],
              note: str | None = None) -> Case:
    case = Case(case_id=_next_case_id(session), dma_id=dma_id, status="new", owner=None, owner_role=None,
                assignee=None, assignee_role=None,
                next_step=(item or {}).get("next_step", {}).get("action"),
                priority_at_open=(item or {}).get("priority_score"),
                review_required_at_open=bool((item or {}).get("review_required")),
                linked_wo_ids=sorted(linked_wo_ids), linked_report_ids=sorted(linked_report_ids)[:MAX_LINKED_REPORTS],
                opened_at=at, updated_at=at)
    session.add(case)
    session.flush()
    _audit(session, case, actor=actor, role=role, action="open", from_status=None, to_status="new", at=at,
           note=note or "Opened for tracking. No owner yet and no crew dispatched; a coordinator decides.",
           snapshot_id=snapshot_id,
           details={"reasons": reasons, "priority": (item or {}).get("priority_score"), "rank": (item or {}).get("rank"),
                    "review_required": (item or {}).get("review_required"),
                    "rules_fired": (item or {}).get("rules_fired"),
                    "recommended_next_step": (item or {}).get("next_step", {}).get("action"),
                    "crew_recommendation": (item or {}).get("next_step", {}).get("crew_recommendation"),
                    "linked_wo_ids": case.linked_wo_ids})
    return case


def _reopen_reason(session: Session, prev: Case, item: dict, open_wos: list[str]) -> str | None:
    """D28: why a DMA whose last case is closed should get a new case, or None.

    - a new open work order that the closed case did not know about;
    - after a repair (any closure that is not a false positive): metrics that arrived **after** the close
      still put the DMA at or above the threshold, so the loss is suspected to persist;
    - any closure, including a false positive: priority rose to >= 1.25 x its value at close.
    """
    p = item["priority_score"]
    new_wos = sorted(set(open_wos) - set(prev.linked_wo_ids or []))
    if new_wos:
        return f"new open work order {', '.join(new_wos)}"
    if p < CASE_OPEN_PRIORITY:
        return None
    false_positive = (prev.resolution_code or "").startswith("false_positive:")
    metrics_at = (item.get("data_as_of") or {}).get("metrics")
    if not false_positive and metrics_at and prev.closed_at and parse_utc(metrics_at) > prev.closed_at:
        return f"priority {p:.1f} on metrics from {metrics_at}, after the case was closed ({prev.resolution_code})"
    at_close = _priority_at_close(session, prev) or 0.0
    if p >= REOPEN_FACTOR * at_close:
        return f"priority rose to {p:.1f} from {at_close:.1f} at close"
    return None


def auto_open(session: Session, items: list[dict], *, snapshot_id: int, at: datetime,
              work_orders: list[dict], reports_by_dma: dict[str, list[str]]) -> list[str]:
    """Step 5.2: open `new`, unowned cases for items above the threshold or with an open WO."""
    open_wos: dict[str, list[str]] = {}
    for wo in work_orders:
        if (wo.get("status") or "").lower() not in WO_CLOSED_STATUSES:
            open_wos.setdefault(wo["dma_id"], []).append(wo["wo_id"])
    latest: dict[str, Case] = {}
    for case in session.scalars(select(Case).order_by(Case.opened_at, Case.case_id)):
        latest[case.dma_id] = case
    opened = []
    for it in items:
        d, p = it["dma_id"], it["priority_score"]
        wos = sorted(open_wos.get(d, []))
        reasons = []
        if p >= CASE_OPEN_PRIORITY:
            reasons.append(f"priority {p:.1f} >= {CASE_OPEN_PRIORITY:.0f}")
        if wos:
            reasons.append(f"open work order {', '.join(wos)}")
        if not reasons:
            continue
        prev = latest.get(d)
        if prev is not None and prev.status != "closed":
            continue  # one active case per DMA
        if prev is not None:
            why = _reopen_reason(session, prev, it, wos)
            if why is None:
                continue  # D28: do not reopen what a human or a WO just closed, unless something new happened
            reasons.append(f"reopened after {prev.case_id} was closed: {why}")
        case = open_case(session, d, actor=SYSTEM_FUSION, role=sm.SYSTEM_ROLE, at=at, snapshot_id=snapshot_id,
                         item=it, reasons=reasons, linked_wo_ids=wos, linked_report_ids=reports_by_dma.get(d, []))
        latest[d] = case
        opened.append(case.case_id)
    return opened


# --------------------------------------------------------------------------- human transitions


def transition(session: Session, case_id: str, *, actor: str, role: str, body: dict) -> tuple[Case, list[str]]:
    """Apply one human action. Returns (case, warnings). Raises sm.TransitionError when refused."""
    case = session.get(Case, case_id)
    if case is None:
        raise sm.TransitionError(404, "unknown_case", f"case '{case_id}' not found")
    action = body.get("action", "")
    target = sm.check(action, case.status, role, body)
    at = get_as_of(session)
    snapshot_id, item = _snapshot_item(session, case.dma_id)
    item = item or {}
    note = (body.get("note") or "").strip() or None
    override = False
    warnings: list[str] = []
    details: dict = {"priority_now": item.get("priority_score"), "review_required_now": item.get("review_required")}

    if action == "assign":
        crew = session.get(Crew, body["assignee"].strip())
        if crew is None:
            raise sm.TransitionError(422, "unknown_crew", f"assignee '{body['assignee']}' is not a known crew_id")
        next_step = body.get("next_step") or item.get("next_step", {}).get("action") or case.next_step
        recommended = item.get("next_step", {}).get("crew_recommendation")
        reasons_needed = []
        if item.get("review_required"):
            reasons_needed.append("the item is flagged REVIEW REQUIRED")
        if crew.crew_id != recommended:
            reasons_needed.append(f"{crew.crew_id} is not the recommended crew ({recommended or 'none recommended'})")
        override_reason = (body.get("override_reason") or "").strip()
        if reasons_needed and not override_reason:
            raise sm.TransitionError(
                422, "override_reason_required",
                "Low confidence or a deviation from the recommendation - human review required. The system will not "
                f"dispatch automatically. Give override_reason to confirm ({'; '.join(reasons_needed)}).")
        override = bool(reasons_needed)
        status_now = crew_status_at(_crew_dict(crew), at)
        if status_now != "available":
            warnings.append(f"{crew.crew_id} is {status_now} at {iso_z(at)}")
        needed = ACTION_CREW.get(next_step)
        if needed and crew.crew_type != needed:
            warnings.append(f"{crew.crew_id} is a {crew.crew_type} crew; '{next_step}' normally needs {needed}")
        case.owner, case.owner_role = actor, role
        case.assignee, case.assignee_role, case.next_step = crew.crew_id, crew.assignee_role, next_step
        details.update({"assignee": crew.crew_id, "assignee_role": crew.assignee_role, "next_step": next_step,
                        "recommended_crew": recommended, "override_reasons": reasons_needed,
                        "override_reason": override_reason or None, "crew_status_now": status_now,
                        "warnings": warnings})
        if override:
            note = f"{note + ' | ' if note else ''}Override: {override_reason}"
    elif action == "resolve":
        case.resolution_code = body["resolution_code"]
        details["resolution_code"] = case.resolution_code
    elif action == "false_positive":
        case.resolution_code = f"false_positive:{body['reason_code']}"
        details["reason_code"] = body["reason_code"]  # stored as analyst feedback (step 5.5)

    if target == "closed":
        case.closed_at = at
        details["priority_at_close"] = item.get("priority_score")
    previous = case.status
    case.status, case.updated_at = target, at
    _audit(session, case, actor=actor, role=role, action=action, from_status=previous, to_status=target, at=at,
           note=note, override=override, snapshot_id=snapshot_id, details=details)
    session.commit()
    return case, warnings


def manual_open(session: Session, dma_id: str, *, actor: str, role: str, note: str | None) -> Case:
    if role not in ("coordinator", "nrw_analyst"):
        raise sm.TransitionError(403, "role_not_allowed", "opening a case needs role coordinator or nrw_analyst")
    active = session.scalars(select(Case).where(Case.dma_id == dma_id, Case.status != "closed")).first()
    if active is not None:
        raise sm.TransitionError(409, "case_exists", f"{dma_id} already has an active case {active.case_id}")
    snapshot_id, item = _snapshot_item(session, dma_id)
    if item is None:
        raise sm.TransitionError(404, "unknown_dma", f"{dma_id} is not in the current queue")
    open_wos = [w.wo_id for w in session.scalars(select(WorkOrder).where(WorkOrder.dma_id == dma_id))
                if (w.status or "").lower() not in WO_CLOSED_STATUSES]
    as_of = get_as_of(session)
    # The reports placed in this area, as an automatically opened case links them (newest first, capped).
    reports = list(session.scalars(select(CitizenReport.report_id)
                                   .where(CitizenReport.resolved_dma_id == dma_id, CitizenReport.ts <= as_of)
                                   .order_by(CitizenReport.ts.desc()).limit(MAX_LINKED_REPORTS)))
    case = open_case(session, dma_id, actor=actor, role=role, at=as_of, snapshot_id=snapshot_id,
                     item=item, reasons=["opened manually"], linked_wo_ids=open_wos, linked_report_ids=reports, note=note)
    session.commit()
    return case


# --------------------------------------------------------------------------- WO sync (step 5.4)


def wo_sync(session: Session, wo: WorkOrder, changes: dict, *, source: str, batch_id: int | None) -> str | None:
    """Write a WO update to the linked case's audit; a closure closes the case. Returns the case_id or None."""
    active = [c for c in session.scalars(select(Case).where(Case.status != "closed")) if c.dma_id == wo.dma_id]
    case = next((c for c in active if wo.wo_id in (c.linked_wo_ids or [])), None) or (active[0] if active else None)
    if case is None:
        return None
    if wo.wo_id not in (case.linked_wo_ids or []):
        case.linked_wo_ids = sorted([*(case.linked_wo_ids or []), wo.wo_id])
    at = get_as_of(session)
    snapshot_id, item = _snapshot_item(session, case.dma_id)
    details = {"wo_id": wo.wo_id, "changes": changes, "source": source, "batch_id": batch_id,
               "preserved": {"owner": case.owner, "assignee": case.assignee, "wo_assignee_role": wo.assignee_role}}
    closing = (wo.status or "").lower() in WO_CLOSED_STATUSES
    previous = case.status
    if closing:
        case.status = "closed"
        case.closed_at = wo.closed_at or at
        case.resolution_code = wo.resolution_code or case.resolution_code
        details["priority_at_close"] = (item or {}).get("priority_score")
    case.updated_at = at
    note = (f"{wo.wo_id} closed via ingest ({wo.resolution_code or 'no code'}): {wo.notes or ''}".strip()
            if closing else f"{wo.wo_id} updated via ingest: {', '.join(changes)}")
    _audit(session, case, actor=SYSTEM_WO_SYNC, role=sm.SYSTEM_ROLE, action="wo_closed" if closing else "wo_update",
           from_status=previous, to_status=case.status, at=at, note=note, snapshot_id=snapshot_id, details=details)
    log.info("wo_sync", wo_id=wo.wo_id, case_id=case.case_id, closed=closing, source=source)
    return case.case_id


# --------------------------------------------------------------------------- read side


def case_refs(session: Session) -> dict[str, dict]:
    """Latest case per DMA, as the queue item's `case` reference."""
    refs: dict[str, dict] = {}
    for c in session.scalars(select(Case).order_by(Case.opened_at, Case.case_id)):
        refs[c.dma_id] = {"case_id": c.case_id, "status": c.status, "owner": c.owner, "assignee": c.assignee}
    return refs


def crew_commitments(session: Session) -> dict[str, str]:
    """{dma_id: crew_id} for cases whose crew is committed (assigned, acknowledged or in progress)."""
    return {c.dma_id: c.assignee for c in session.scalars(select(Case).where(Case.status.in_(sm.ACTIVE_CREW_STATUSES)))
            if c.assignee}


def case_summary(c: Case) -> dict:
    return {"case_id": c.case_id, "dma_id": c.dma_id, "status": c.status, "owner": c.owner,
            "owner_role": c.owner_role, "assignee": c.assignee, "assignee_role": c.assignee_role,
            "next_step": c.next_step, "priority_at_open": c.priority_at_open,
            "review_required_at_open": c.review_required_at_open, "linked_wo_ids": c.linked_wo_ids or [],
            "linked_report_ids": c.linked_report_ids or [], "resolution_code": c.resolution_code,
            "opened_at": iso_z(c.opened_at), "updated_at": iso_z(c.updated_at),
            "closed_at": iso_z(c.closed_at) if c.closed_at else None}


def audit_dict(a: CaseAudit, dma_id: str | None = None) -> dict:
    return {"id": a.id, "case_id": a.case_id, "dma_id": dma_id, "at": iso_z(a.at), "recorded_at": iso_z(a.recorded_at),
            "actor": a.actor, "actor_role": a.actor_role, "action": a.action, "from_status": a.from_status,
            "to_status": a.to_status, "note": a.note, "override": a.override, "snapshot_id": a.snapshot_id,
            "policy_version": a.policy_version, "details": a.details or {}}


def case_detail(session: Session, case: Case, role: str | None) -> dict:
    audit = session.scalars(select(CaseAudit).where(CaseAudit.case_id == case.case_id).order_by(CaseAudit.id)).all()
    return {**case_summary(case), "allowed_actions": sm.allowed_actions(case.status, role),
            "audit": [audit_dict(a, case.dma_id) for a in audit]}


def audit_rows(session: Session, case_id: str | None = None) -> list[dict]:
    dmas = {c.case_id: c.dma_id for c in session.scalars(select(Case))}
    q = select(CaseAudit).order_by(CaseAudit.id)
    if case_id:
        q = q.where(CaseAudit.case_id == case_id)
    return [audit_dict(a, dmas.get(a.case_id)) for a in session.scalars(q)]


def _csv_safe(value) -> str:
    """Neutralise spreadsheet formulas in free text (CSV injection)."""
    s = "" if value is None else str(value)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


def audit_csv(rows: list[dict]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(AUDIT_COLUMNS)
    for r in rows:
        w.writerow([_csv_safe(json.dumps(r[c], ensure_ascii=False, sort_keys=True) if c == "details" else r[c])
                    for c in AUDIT_COLUMNS])
    return buf.getvalue()


def stats(session: Session) -> dict:
    by_status: dict[str, int] = {}
    fp: dict[str, int] = {r: 0 for r in sm.FALSE_POSITIVE_REASONS}
    for c in session.scalars(select(Case)):
        by_status[c.status] = by_status.get(c.status, 0) + 1
        if (c.resolution_code or "").startswith("false_positive:"):
            reason = c.resolution_code.split(":", 1)[1]
            fp[reason] = fp.get(reason, 0) + 1
    return {"total": sum(by_status.values()), "by_status": by_status, "false_positive_reasons": fp,
            "as_of": iso_z(get_as_of(session))}

