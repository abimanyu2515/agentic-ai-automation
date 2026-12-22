"""Response models of the dashboard activity feed (spec dashboard-activity-feed)."""
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel


class ActivityActor(BaseModel):
    kind: Literal["user", "source", "system"]
    name: str


class ActivityProject(BaseModel):
    id: UUID
    name: str


class ActivityRecord(BaseModel):
    type: str
    id: str | None = None
    requirement_id: str | None = None


class ActivityItem(BaseModel):
    id: UUID
    timestamp: datetime
    category: Literal["authoring", "approvals", "runs", "quality"]
    summary: str
    outcome: Literal["passed", "failed", "error"] | None = None
    actor: ActivityActor
    project: ActivityProject
    record: ActivityRecord | None = None


class ActivityFeedResponse(BaseModel):
    items: list[ActivityItem]
    next_cursor: str | None = None
