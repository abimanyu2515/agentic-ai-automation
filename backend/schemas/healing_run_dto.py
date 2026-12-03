"""Response model for saved healing runs (spec 0011)."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel


class HealingRunResponse(BaseModel):
    id: UUID  # the run's execution id
    test_case_id: UUID
    test_case_title: str
    status: str
    stage: str
    outcome: str | None = None
    message: str
    locator_heals: list[dict]
    script_heals: list[dict]
    test_status: str | None = None
    started_at: datetime
    updated_at: datetime
    finished_at: datetime | None = None
