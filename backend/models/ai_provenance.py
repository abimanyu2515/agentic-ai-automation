"""Where one AI-written field came from (spec 0017). Filled by
backend/services/ai_provenance.py."""

from datetime import datetime, timezone

from pydantic import BaseModel, Field


class AIProvenance(BaseModel):
    """Stored per field key, for example `{"steps": {...}, "script": {...}}`
    on a test case."""

    model: str
    role: str | None = None
    prompts: list[str] = Field(default_factory=list)
    generated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    edited_by: str | None = None
    edited_at: datetime | None = None
