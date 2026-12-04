"""Case lifecycle (plan §6.3, step 5.1). Pure rules: no database access here.

    new ─assign─► assigned ─acknowledge─► acknowledged ─start─► in_progress ─resolve─► resolved ─close─► closed
    new ─false_positive─► closed                     (analyst, reason code + note)
    assigned | acknowledged | in_progress ─escalate─► escalated ─assign─► assigned   (any role, note)
    any open status ─wo_closed─► closed              (system:wo_sync only, audited; D29)

Humans act through the API with a role taken from the request headers. The system actor can only open
cases and record work-order-driven closures, so no case ever reaches `assigned` without a human (§6.3).
"""
from __future__ import annotations

from dataclasses import dataclass

HUMAN_ROLES = ("coordinator", "crew_lead", "nrw_analyst")
SYSTEM_ROLE = "system"
OPEN_STATUSES = frozenset({"new", "assigned", "acknowledged", "in_progress", "resolved", "escalated"})
ACTIVE_CREW_STATUSES = frozenset({"assigned", "acknowledged", "in_progress"})  # the crew is committed to the job

FALSE_POSITIVE_REASONS = ("billing_artifact", "demand_surge", "report_noise", "sensor_fault", "other")
RESOLUTION_CODES = ("leak_repaired", "no_leak_found", "sensor_fixed", "meter_issue", "referred", "other")


@dataclass(frozen=True)
class Rule:
    sources: frozenset[str]
    target: str
    roles: frozenset[str]
    needs: tuple[str, ...] = ()  # request fields that must be non-empty


TRANSITIONS: dict[str, Rule] = {
    "assign": Rule(frozenset({"new", "escalated"}), "assigned", frozenset({"coordinator"}), ("assignee",)),
    "acknowledge": Rule(frozenset({"assigned"}), "acknowledged", frozenset({"crew_lead"})),
    "start": Rule(frozenset({"acknowledged"}), "in_progress", frozenset({"crew_lead"})),
    "resolve": Rule(frozenset({"in_progress"}), "resolved", frozenset({"crew_lead"}), ("resolution_code",)),
    "close": Rule(frozenset({"resolved"}), "closed", frozenset({"coordinator", "nrw_analyst"})),
    "false_positive": Rule(frozenset({"new"}), "closed", frozenset({"nrw_analyst"}), ("reason_code", "note")),
    "escalate": Rule(frozenset({"assigned", "acknowledged", "in_progress"}), "escalated", frozenset(HUMAN_ROLES),
                     ("note",)),
}
HUMAN_ACTIONS = tuple(TRANSITIONS)


class TransitionError(Exception):
    """A refused transition. `status` is the HTTP status the API returns."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def check(action: str, current: str, role: str, fields: dict) -> str:
    """Validate a human transition and return the target status, or raise TransitionError."""
    rule = TRANSITIONS.get(action)
    if rule is None:
        raise TransitionError(422, "unknown_action", f"unknown action '{action}'; choose from {list(TRANSITIONS)}")
    if role not in HUMAN_ROLES:
        raise TransitionError(403, "role_not_allowed", f"role '{role}' cannot act on cases through the API")
    if role not in rule.roles:
        raise TransitionError(403, "role_not_allowed",
                              f"'{action}' needs role {' or '.join(sorted(rule.roles))}; you are acting as {role}")
    if current not in rule.sources:
        raise TransitionError(409, "invalid_transition",
                              f"cannot {action} a case in status '{current}' "
                              f"(allowed from: {', '.join(sorted(rule.sources))})")
    missing = [f for f in rule.needs if not (fields.get(f) or "").strip()]
    if missing:
        raise TransitionError(422, "missing_fields", f"'{action}' requires: {', '.join(missing)}")
    if action == "false_positive" and fields.get("reason_code") not in FALSE_POSITIVE_REASONS:
        raise TransitionError(422, "invalid_reason_code", f"reason_code must be one of {list(FALSE_POSITIVE_REASONS)}")
    if action == "resolve" and fields.get("resolution_code") not in RESOLUTION_CODES:
        raise TransitionError(422, "invalid_resolution_code", f"resolution_code must be one of {list(RESOLUTION_CODES)}")
    return rule.target


def allowed_actions(current: str, role: str | None) -> list[str]:
    """Actions the given role may take on a case in `current` status (for the UI's buttons)."""
    if role not in HUMAN_ROLES:
        return []
    return [a for a, r in TRANSITIONS.items() if current in r.sources and role in r.roles]
