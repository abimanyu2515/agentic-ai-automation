"""
Golden dataset per project (spec 0023).

A `GoldenTestCase` is one reference test case a project's team trusts. The
golden set of a project is every golden case with its `project_id`; no
project ever sees another project's cases.

A `GoldenScore` is the stored LLM judgment of one test case against the
closest golden case of its own project. Its verdict is always derived from
the score (`verdict_for`), never set by the LLM. Whether a score is stale is
computed on read from `test_case_hash` and `golden_set_fingerprint`.
"""

import hashlib
import json
from datetime import datetime, timezone
from enum import Enum
from typing import Iterable, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, Field

from backend.models.ai_provenance import AIProvenance

TITLE_MAX = 200
REF_ID_MAX = 50
REASON_MAX = 200


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class GoldenSource(str, Enum):
    UPLOAD = "upload"
    PROMOTE = "promote"
    MANUAL = "manual"
    JIRA = "jira"


class GoldenVerdict(str, Enum):
    MATCH = "match"
    PARTIAL = "partial"
    NO_MATCH = "no_match"


class GoldenTestCase(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    project_id: UUID
    ref_id: str = Field(min_length=1, max_length=REF_ID_MAX)
    title: str = Field(min_length=1, max_length=TITLE_MAX)
    preconditions: list[str] = Field(default_factory=list)
    steps: list[str] = Field(min_length=1)
    expected_result: str = Field(min_length=1)
    source: GoldenSource
    source_ref: str | None = None
    # Set by promote; not a foreign key, so the copy outlives its test case.
    source_test_case_id: UUID | None = None
    # `{"content": AIProvenance}` when an LLM extracted the case, else `{}` (spec 0017).
    ai_provenance: dict[str, AIProvenance] = Field(default_factory=dict)
    created_by: str = ""
    created_at: datetime = Field(default_factory=_utc_now)
    updated_at: datetime = Field(default_factory=_utc_now)


class GoldenScore(BaseModel):
    test_case_id: UUID
    project_id: UUID
    score: float = Field(ge=0, le=100)
    verdict: GoldenVerdict
    reason: str = Field(default="", max_length=REASON_MAX)
    golden_test_case_id: UUID | None = None
    golden_ref_id: str | None = None
    golden_title: str | None = None
    test_case_hash: str
    golden_set_fingerprint: str
    # `{"score": AIProvenance}` for a judged score; `{}` when no LLM was called.
    ai_provenance: dict[str, AIProvenance] = Field(default_factory=dict)
    scored_at: datetime = Field(default_factory=_utc_now)


def verdict_for(score: float, match_threshold: float = 80, partial_threshold: float = 60) -> GoldenVerdict:
    """AC-18: the verdict comes from the score bands, never from the LLM."""
    if score >= match_threshold:
        return GoldenVerdict.MATCH
    if score >= partial_threshold:
        return GoldenVerdict.PARTIAL
    return GoldenVerdict.NO_MATCH


def hash_test_case(title: str, preconditions: list[str], steps: list[str], expected_result: str) -> str:
    """AC-20: covers only the four content fields, so a script, status, or
    approval change never makes a score stale."""
    payload = json.dumps([title, list(preconditions or []), list(steps or []), expected_result], ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def golden_set_fingerprint(cases: Iterable[GoldenTestCase]) -> str:
    """AC-20: any add, edit, or delete of a golden case changes the fingerprint."""
    lines = sorted(f"{case.id}:{case.updated_at.isoformat()}" for case in cases)
    if not lines:
        return "empty"
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


# --- Request and response shapes -------------------------------------------


class GoldenRow(BaseModel):
    """One parsed import row (AC-3, AC-4). `errors` is empty when the row is valid."""

    ref_id: str | None = None
    title: str = ""
    preconditions: list[str] = Field(default_factory=list)
    steps: list[str] = Field(default_factory=list)
    expected_result: str = ""
    errors: list[str] = Field(default_factory=list)
    ai_provenance: dict[str, AIProvenance] = Field(default_factory=dict)
    # The Jira key of a Jira row (AC-8); a confirm with source `jira` stores it
    # as the golden case's `source_ref`. Other sources leave it empty.
    source_ref: str | None = Field(default=None, max_length=2000)


class GoldenImportPreview(BaseModel):
    rows: list[GoldenRow]
    source_ref: str
    counts: dict[str, int]
    # Notes for the tester, such as rows dropped past the case cap (AC-7).
    warnings: list[str] = Field(default_factory=list)


class GoldenJiraPreviewRequest(BaseModel):
    jql: str = Field(min_length=1, max_length=2000)


class GoldenImportConfirm(BaseModel):
    mode: Literal["merge", "replace"]
    source: Literal["upload", "jira"]
    source_ref: str = Field(default="", max_length=2000)
    rows: list[GoldenRow]


class GoldenImportResult(BaseModel):
    added: int = 0
    updated: int = 0
    deleted: int = 0
    skipped: int = 0


class GoldenScoringRunRequest(BaseModel):
    rescore_all: bool = False


class GoldenCaseInput(BaseModel):
    """A hand written or hand edited golden case (AC-13). Checked with the
    same row rules as an import; a missing `ref_id` gets the next `GD-` id on
    add and keeps the current one on edit."""

    ref_id: str | None = Field(default=None, max_length=2000)
    title: str = Field(default="", max_length=2000)
    preconditions: list[str] = Field(default_factory=list)
    steps: list[str] = Field(default_factory=list)
    expected_result: str = ""


class GoldenPromoteRequest(BaseModel):
    test_case_ids: list[UUID] = Field(min_length=1, max_length=2000)


class GoldenPromoteSkip(BaseModel):
    test_case_id: UUID
    reason: str


class GoldenPromoteResult(BaseModel):
    promoted: int = 0
    refreshed: int = 0
    skipped: list[GoldenPromoteSkip] = Field(default_factory=list)
