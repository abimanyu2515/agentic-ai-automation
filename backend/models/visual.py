"""
Visual regression reports and baselines (spec 0013).

A baseline is the approved screenshot of one page, keyed by
`(project_id, path_key, viewport)`. Only one version per key is active.

A report holds the screenshots of one test run (`source=execution`) or of
one standalone check (`source=scan`), compared with the active baselines.
Its gate is computed on read (`compute_gate`) from the mode frozen at run
start and the pages' current review state, so CI can poll again after a
reviewer approves. The AI verdict never changes the gate, and the gate
never changes the run's functional `ExecutionResult.status`.
"""

from datetime import datetime, timezone
from enum import Enum
from hashlib import sha1
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, Field

from backend.models.accessibility import GateMode, GateStatus


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class VisualSource(str, Enum):
    EXECUTION = "execution"
    SCAN = "scan"


class VisualReportStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class VisualPageStatus(str, Enum):
    NEW = "new"              # no baseline existed; this capture became version 1
    UNCHANGED = "unchanged"
    CHANGED = "changed"
    ERROR = "error"          # navigation or capture failed for this page
    SKIPPED = "skipped"      # over the page cap or time budget, or needs login


class VisualReview(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class VisualVerdict(str, Enum):
    LIKELY_BUG = "likely_bug"
    INTENDED_CHANGE = "intended_change"
    NOISE = "noise"
    UNKNOWN = "unknown"


# Project setting (AC-12): `Literal` typed, so any other value is a 422.
VisualGateModeSetting = Literal["off", "warn", "block"]
MAX_MASK_SELECTORS = 20
MAX_MASK_SELECTOR_LENGTH = 300

GATE_REASON_DISABLED = "disabled"
GATE_REASON_CAPTURE_ERROR = "capture_error"
GATE_REASON_UNREVIEWED = "unreviewed_changes"
GATE_REASON_NO_REPORT = "no_report"

_GATE_RANK = {
    GateStatus.BLOCKED: 3,
    GateStatus.WARN: 2,
    GateStatus.NOT_SCANNED: 1,
    GateStatus.PASS: 0,
}


def clean_mask_selectors(values: list[str] | None) -> list[str]:
    """Trimmed, deduped, non-empty selectors, capped in count and length (AC-12)."""
    cleaned: list[str] = []
    for value in values or []:
        text = str(value or "").strip()
        if text and len(text) <= MAX_MASK_SELECTOR_LENGTH and text not in cleaned:
            cleaned.append(text)
    return cleaned[:MAX_MASK_SELECTORS]


def page_hash(path_key: str) -> str:
    """Stable file and URL id for one page key."""
    return sha1(path_key.encode("utf-8")).hexdigest()[:16]


class VisualRegion(BaseModel):
    x: int
    y: int
    width: int
    height: int


class VisualBaseline(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    project_id: UUID
    path_key: str
    url: str = ""
    viewport: str
    version: int = 1
    # Name of the run file of this baseline (spec 0026)
    image_file: str
    width: int = 0
    height: int = 0
    active: bool = True
    source_report_id: UUID | None = None
    # None when the first capture was adopted automatically
    approved_by: UUID | None = None
    approved_at: datetime = Field(default_factory=_utc_now)


class VisualPageResult(BaseModel):
    path_key: str
    page_id: str = ""
    url: str = ""
    status: VisualPageStatus
    changed_ratio: float = 0.0
    size_changed: bool = False
    regions: list[VisualRegion] = Field(default_factory=list)
    width: int = 0
    height: int = 0
    baseline_id: UUID | None = None
    baseline_version: int | None = None
    # Names of the run files of this report (spec 0026)
    current_file: str | None = None
    diff_file: str | None = None
    ai_verdict: VisualVerdict | None = None
    ai_summary: str = ""
    review: VisualReview | None = None
    reviewed_by: UUID | None = None
    reviewed_at: datetime | None = None
    # budget, navigation_failed, requires_login, capture_error, missing_file,
    # baseline_missing, baseline_unavailable, baseline_not_saved
    error: str | None = None

    def model_post_init(self, __context) -> None:
        if not self.page_id:
            self.page_id = page_hash(self.path_key)

    @property
    def blocks_gate(self) -> bool:
        return self.status == VisualPageStatus.CHANGED and self.review in (
            VisualReview.PENDING, VisualReview.REJECTED, None,
        )


class VisualTriage(BaseModel):
    """The structured response of one vision triage call (AC-5)."""
    verdict: VisualVerdict = VisualVerdict.UNKNOWN
    summary: str = ""


def empty_counts() -> dict[str, int]:
    return {status.value: 0 for status in VisualPageStatus}


class VisualReport(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    project_id: UUID
    source: VisualSource = VisualSource.EXECUTION
    execution_id: UUID | None = None
    batch_id: str | None = None
    test_case_id: UUID | None = None
    status: VisualReportStatus = VisualReportStatus.SUCCEEDED
    # capture_error, login_failed, timeout, or disabled
    error: str | None = None
    login_status: str = "not_requested"
    viewport: str = ""
    gate_mode: GateMode = GateMode.WARN
    threshold_percent: float = 0.1
    scanned: bool = True
    pages: list[VisualPageResult] = Field(default_factory=list)
    counts: dict[str, int] = Field(default_factory=empty_counts)
    truncated: bool = False
    created_by: UUID | None = None
    created_at: datetime = Field(default_factory=_utc_now)
    finished_at: datetime | None = None

    def recount(self) -> None:
        counts = empty_counts()
        for page in self.pages:
            counts[page.status.value] += 1
        self.counts = counts

    def page(self, page_id: str) -> VisualPageResult | None:
        return next((p for p in self.pages if p.page_id == page_id), None)


def compute_gate(report: VisualReport | None) -> tuple[GateStatus, str | None]:
    """Gate of one report, from its frozen mode and current review state (AC-7)."""
    if report is None:
        return GateStatus.NOT_SCANNED, GATE_REASON_NO_REPORT
    if not report.scanned:
        return GateStatus.NOT_SCANNED, GATE_REASON_DISABLED
    if report.status in (VisualReportStatus.QUEUED, VisualReportStatus.RUNNING):
        return GateStatus.NOT_SCANNED, "in_progress"
    if report.status == VisualReportStatus.FAILED:
        return GateStatus.NOT_SCANNED, report.error or GATE_REASON_CAPTURE_ERROR
    if report.gate_mode == GateMode.OFF:
        return GateStatus.PASS, None
    if any(page.blocks_gate for page in report.pages):
        status = GateStatus.BLOCKED if report.gate_mode == GateMode.BLOCK else GateStatus.WARN
        return status, GATE_REASON_UNREVIEWED
    return GateStatus.PASS, None


def worst_gate(statuses: list[GateStatus]) -> GateStatus:
    if not statuses:
        return GateStatus.NOT_SCANNED
    return max(statuses, key=lambda status: _GATE_RANK[status])
