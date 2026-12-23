from datetime import datetime
from uuid import UUID
from typing import Any
from pydantic import BaseModel, ConfigDict, Field


class ProjectCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    description: str
    line_of_business: str = "general"
    framework: str
    jira_project_key: str | None = None
    target_url: str = Field(min_length=1)


class ProjectResponse(BaseModel):
    id: UUID
    name: str
    description: str
    line_of_business: str
    framework: str
    created_at: datetime
    requirements: list[UUID]
    jira_project_key: str | None = None
    target_url: str | None = None
    target_username: str | None = None
    is_safe_test_environment: bool = False
    site_reader_enabled: bool = False
    # True when a TinyFish key is set on the server. The key itself is never returned.
    site_reader_available: bool = False
    bug_auto_submit: bool = False
    bug_auto_submit_min_confidence: float = 0.85
    self_healing_enabled: bool = True
    # Spec 0029: the Selenium language and the per test case switch.
    selenium_language: str = "python"
    selenium_language_per_test_case: bool = False
    a11y_enabled: bool = True
    a11y_gate_mode: str = "warn"
    a11y_block_severity: str = "serious"
    visual_enabled: bool = False
    visual_gate_mode: str = "warn"
    visual_threshold_percent: float = 0.1
    visual_mask_selectors: list[str] = []
    readiness: dict[str, Any]
