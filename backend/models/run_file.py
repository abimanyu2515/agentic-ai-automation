"""One file a test run made, and where it is in its life (spec 0026)."""

from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import NamedTuple
from uuid import UUID, uuid4

from pydantic import BaseModel, Field

OWNER_EXECUTION = "execution"
OWNER_VISUAL_REPORT = "visual_report"
OWNER_VISUAL_BASELINE = "visual_baseline"
OWNER_ACCESSIBILITY_REPORT = "accessibility_report"
KIND_SCREENSHOT = "screenshot"
KIND_VIDEO = "video"
KIND_TRACE = "trace"
KIND_REPORT_HTML = "report_html"
KIND_REPORT_PDF = "report_pdf"
KIND_REPORT_JUNIT = "report_junit"
KIND_VISUAL_CURRENT = "visual_current"
KIND_VISUAL_DIFF = "visual_diff"
KIND_VISUAL_BASELINE = "visual_baseline"
KIND_A11Y_SHOT = "a11y_shot"
REPORT_KINDS = frozenset({KIND_REPORT_HTML, KIND_REPORT_PDF, KIND_REPORT_JUNIT})

# A run has one video and one trace, so each has a fixed name.
VIDEO_FILE = "video.webm"
TRACE_FILE = "trace.zip"


class RunFileSource(NamedTuple):
    """A file to capture: what it is, where the run left it, and its name in the app."""
    kind: str
    path: Path
    name: str


class RunFileStatus(str, Enum):
    PENDING = "pending"
    STORED = "stored"
    FAILED = "failed"
    SKIPPED = "skipped"
    EXPIRED = "expired"


class RunFileState(str, Enum):
    """What a reader is told about a file. A file with no row was never captured."""
    AVAILABLE = "available"
    REMOVED_AGE = "removed_age"
    REMOVED_SPACE = "removed_space"


class RunFile(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    project_id: UUID
    owner_type: str
    owner_id: UUID
    kind: str
    file_name: str
    object_path: str
    content_type: str
    size_bytes: int
    status: RunFileStatus = RunFileStatus.PENDING
    attempts: int = 0
    last_error: str | None = None
    created_at: datetime
    expires_at: datetime | None = None
    deleted_at: datetime | None = None

    def state(self, now: datetime | None = None) -> RunFileState:
        """Decided on every read, so a file is refused from the moment it
        expires, before the hourly check removes it."""
        now = now or datetime.now(timezone.utc)
        if self.status != RunFileStatus.EXPIRED and (self.expires_at is None or self.expires_at > now):
            return RunFileState.AVAILABLE
        if self.deleted_at and self.expires_at and self.deleted_at < self.expires_at:
            return RunFileState.REMOVED_SPACE
        return RunFileState.REMOVED_AGE

    @property
    def removed_at(self) -> datetime | None:
        return self.deleted_at or self.expires_at
