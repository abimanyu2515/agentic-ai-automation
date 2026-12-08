"""
Project model.

A project acts as the parent container for a collection of requirements.
It owns requirement IDs, but requirements remain unaware of their project parent.
"""

from datetime import datetime, timezone
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, Field

from backend.models.accessibility import A11yBlockSeveritySetting, A11yGateModeSetting
from backend.models.visual import MAX_MASK_SELECTORS, VisualGateModeSetting


class Project(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    owner_id: UUID | None = None
    created_by: UUID | None = None
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="")
    line_of_business: str = Field(default="general")
    framework: str = Field(default="playwright")
    jira_project_key: str | None = None
    target_url: str | None = None
    target_username: str | None = None
    target_password_enc: str | None = None
    is_safe_test_environment: bool = False
    # Spec 0006: this project's own RAGFlow dataset. Set once by the knowledge
    # indexer through set_project_rag_dataset; never shared between projects.
    rag_dataset_id: str | None = None
    # Bug Reporting Agent: submit drafts to Jira without review when the
    # triage confidence reaches the threshold. Off by default.
    bug_auto_submit: bool = False
    bug_auto_submit_min_confidence: float = Field(default=0.85, ge=0.0, le=1.0)
    # Spec 0011: heal broken object repository locators after a run. On by default.
    self_healing_enabled: bool = True
    # Accessibility Agent (spec 0021, AC-13): copied into each run's snapshot.
    a11y_enabled: bool = True
    a11y_gate_mode: A11yGateModeSetting = "warn"
    a11y_block_severity: A11yBlockSeveritySetting = "serious"
    # Visual Regression Agent (spec 0013, AC-12): off by default, copied into each run's snapshot.
    visual_enabled: bool = False
    visual_gate_mode: VisualGateModeSetting = "warn"
    visual_threshold_percent: float = Field(default=0.1, ge=0.0, le=100.0)
    visual_mask_selectors: list[str] = Field(default_factory=list, max_length=MAX_MASK_SELECTORS)
    # Spec 0014, AC-24: the project's golden dataset file. All None without one.
    # Written only by GoldenDatasetService; the file path is derived, never stored.
    golden_dataset_filename: str | None = Field(default=None, max_length=255)
    golden_dataset_format: Literal["pdf", "csv"] | None = None
    golden_dataset_size: int | None = Field(default=None, ge=0)
    golden_dataset_case_count: int | None = Field(default=None, ge=1)
    golden_dataset_uploaded_at: datetime | None = None
    golden_dataset_uploaded_by: UUID | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    requirements: list[UUID] = Field(default_factory=list)
    is_deleted: bool = False
