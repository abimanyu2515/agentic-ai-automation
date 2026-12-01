"""Visual regression route requests and responses (spec 0013)."""

from pydantic import BaseModel, Field


class VisualGateRun(BaseModel):
    execution_id: str
    gate_status: str


class VisualGateResponse(BaseModel):
    # PASS, WARN, BLOCKED, or NOT_SCANNED
    gate_status: str
    # unreviewed_changes, disabled, capture_error, timeout, no_report, in_progress,
    # batch_running, or batch_no_runs; None on a pass
    gate_reason: str | None = None
    # The mode used (off, warn, or block); None when there is no report, "mixed"
    # when a batch's runs started with different modes.
    gate_mode: str | None = None
    runs: list[VisualGateRun] = Field(default_factory=list)
    in_progress: bool = False


class VisualScanRequest(BaseModel):
    """Start a standalone visual check (AC-9). An empty `paths` means the target URL only."""
    paths: list[str]
    include_login: bool = False


class VisualScanStartResponse(BaseModel):
    report_id: str
    status: str


class VisualScanPage(BaseModel):
    url: str
    source: str
    skipped_reason: str | None = None


class VisualScanPagesResponse(BaseModel):
    pages: list[VisualScanPage]
    max_pages: int
