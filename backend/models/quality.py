"""Quality refinement records and reviewer feedback (spec 0028).

`QualityReport` is what the refinement loop leaves on a generated item: the
score it started with, every round, the score it ended with, and why the loop
stopped. It is written once, by the generator, before a person reviews the item.

`GenerationFeedback` is one reviewer decision or edit on a generated item. The
newest ones of a project are added to later generator and refiner prompts.
"""

from datetime import datetime, timezone
from enum import Enum
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, field_validator

from backend.models.ai_provenance import AIProvenance

MAX_GAPS = 10
MAX_GAP_CHARS = 200
MAX_REASON_CHARS = 1000
MAX_CHANGE_CHARS = 500


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class StopReason(str, Enum):
    TARGET_REACHED = "target_reached"
    NO_IMPROVEMENT = "no_improvement"
    MAX_ITERATIONS = "max_iterations"
    TIME_BUDGET = "time_budget"
    ERROR = "error"
    SCORE_ONLY = "score_only"


def clean_gaps(gaps) -> list[str]:
    cleaned = [str(gap).strip()[:MAX_GAP_CHARS] for gap in (gaps or []) if str(gap).strip()]
    return cleaned[:MAX_GAPS]


class QualityRound(BaseModel):
    # 0 is the generator's own output; 1.. are refined versions.
    iteration: int = Field(ge=0)
    score: float = Field(ge=0.0, le=100.0)
    criteria: dict[str, float] = Field(default_factory=dict)
    gaps: list[str] = Field(default_factory=list)
    # True when this version became the best one so far.
    accepted: bool = False

    @field_validator("gaps", mode="before")
    @classmethod
    def _clean(cls, value):
        return clean_gaps(value)


class QualityReport(BaseModel):
    initial_score: float = Field(ge=0.0, le=100.0)
    final_score: float = Field(ge=0.0, le=100.0)
    target_score: float = Field(ge=0.0, le=100.0)
    best_iteration: int = Field(default=0, ge=0)
    rounds: list[QualityRound] = Field(default_factory=list)
    stopped_reason: StopReason
    remaining_gaps: list[str] = Field(default_factory=list)
    judge_provenance: AIProvenance | None = None
    refined_at: datetime = Field(default_factory=_utc_now)

    @field_validator("remaining_gaps", mode="before")
    @classmethod
    def _clean(cls, value):
        return clean_gaps(value)

    @property
    def improvement(self) -> float:
        return round(self.final_score - self.initial_score, 2)


class ArtifactType(str, Enum):
    SCENARIO = "scenario"
    TEST_CASE = "test_case"
    BUG_REPORT = "bug_report"
    SCRIPT = "script"


class FeedbackDecision(str, Enum):
    APPROVED = "approved"
    REJECTED = "rejected"
    EDITED = "edited"
    DISMISSED = "dismissed"
    SUBMITTED = "submitted"


class GenerationFeedback(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    project_id: UUID
    artifact_type: ArtifactType
    artifact_id: UUID
    decision: FeedbackDecision
    reason: str | None = None
    # Changed field -> {"before": ..., "after": ...}, each side cut to MAX_CHANGE_CHARS.
    changes: dict[str, dict[str, str]] = Field(default_factory=dict)
    quality_score_at_review: float | None = Field(default=None, ge=0.0, le=100.0)
    user_id: UUID | None = None
    created_at: datetime = Field(default_factory=_utc_now)

    @field_validator("reason", mode="before")
    @classmethod
    def _cut_reason(cls, value):
        text = str(value or "").strip()[:MAX_REASON_CHARS]
        return text or None

    @property
    def is_lesson(self) -> bool:
        """Something a generator can learn from: a reason, or an edit."""
        return bool(self.reason or self.changes)
