"""Frozen API contract for the ranked queue (plan §7.2).

The frontend mock (frontend/src/mocks/queue.json) is validated against these models in tests, so the
UI and the fusion pipeline can be built in parallel against the same shape.

Two guardrails are enforced at the boundary, not just in fusion:
- the confidence band must match the confidence value (plan §7.4 thresholds);
- an item can never be `high` confidence while any role input is degraded or down (PDF §3).
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

HIGH_MIN = 0.75
MEDIUM_MIN = 0.45

Band = Literal["high", "medium", "low"]
RoleName = Literal["temporal", "hydraulic", "reports", "impact"]
RoleStatus = Literal["ok", "degraded", "down"]
IngestStatus = Literal["ok", "degraded", "down", "unknown"]
Pattern = Literal[
    "physical_loss",
    "billing_artifact",
    "demand_surge",
    "multi_cause",
    "report_driven_suspicion",
    "report_cluster",
    "recovering",
    "normal",
]
NextAction = Literal[
    "acoustic_survey",
    "verify_reports",
    "data_review",
    "check_feed",
    "monitor",
    "excavation_repair",
]
CaseStatus = Literal["new", "assigned", "acknowledged", "in_progress", "resolved", "closed", "escalated"]


def band_for(value: float) -> Band:
    if value >= HIGH_MIN:
        return "high"
    if value >= MEDIUM_MIN:
        return "medium"
    return "low"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Confidence(_Strict):
    value: float = Field(ge=0.0, le=1.0)
    band: Band
    drivers: list[str] = []

    @model_validator(mode="after")
    def _band_matches_value(self) -> "Confidence":
        expected = band_for(self.value)
        if self.band != expected:
            raise ValueError(f"confidence band '{self.band}' does not match value {self.value} (expected '{expected}')")
        return self


class Factor(_Strict):
    role: RoleName
    status: RoleStatus
    score: float | None = Field(default=None, ge=0.0, le=1.0)
    weight: float | None = Field(default=None, ge=0.0, le=1.0)
    contribution: float | None = Field(default=None, ge=0.0, le=1.0)
    multiplier: float | None = Field(default=None, ge=0.0)
    frozen_at: str | None = None
    note: str | None = None


class Evidence(_Strict):
    id: str
    type: str
    text: str
    source: str
    observed_at: str | None = None
    value: float | None = None
    baseline: float | None = None


class CriticalSiteRef(_Strict):
    site_id: str
    type: Literal["school", "clinic", "hospital", "other"]
    distance_m: float = Field(ge=0)
    name: str | None = None


class Impact(_Strict):
    suspected_loss_band_kl_day: tuple[float, float] | None = None
    population: int | None = None
    critical_sites: list[CriticalSiteRef] = []


class NextStep(_Strict):
    action: NextAction
    text: str
    who: str | None = None
    crew_recommendation: str | None = None


class Hypothesis(_Strict):
    hypothesis: str
    p: float = Field(ge=0.0, le=1.0)


class CaseRef(_Strict):
    case_id: str
    status: CaseStatus
    owner: str | None = None
    assignee: str | None = None


class QueueItem(_Strict):
    rank: int = Field(ge=1)
    dma_id: str = Field(pattern=r"^DMA-[A-Z]{3}-[0-9]{3}$")
    dma_name: str
    priority_score: float = Field(ge=0.0)
    patterns: list[Pattern]
    confidence: Confidence
    review_required: bool
    rules_fired: list[str] = []
    factors: list[Factor]
    evidence: list[Evidence]
    impact: Impact
    next_step: NextStep
    disagreements: list[str] = []
    alternatives_considered: list[Hypothesis] = []
    human_decides: list[str] = []
    caveats: list[str] = []
    data_as_of: dict[str, str | None] = {}
    case: CaseRef | None = None

    @model_validator(mode="after")
    def _no_high_confidence_on_degraded_inputs(self) -> "QueueItem":
        degraded = [f.role for f in self.factors if f.status != "ok"]
        if degraded and self.confidence.band == "high":
            raise ValueError(f"high confidence is not allowed while roles {degraded} are degraded or down")
        return self


class QueueResponse(_Strict):
    snapshot_id: int | None
    generated_at: str | None
    as_of: str
    policy_version: str
    ranker: str
    global_ingest_status: IngestStatus
    mock: bool = False
    items: list[QueueItem]

    @model_validator(mode="after")
    def _ranks_are_sequential(self) -> "QueueResponse":
        ranks = [item.rank for item in self.items]
        if ranks != list(range(1, len(ranks) + 1)):
            raise ValueError(f"ranks must be 1..n in order, got {ranks}")
        return self
