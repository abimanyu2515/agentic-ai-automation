"""
HealingRun model (spec 0011, saved healing runs amendment).

One backend run of a test case started with self healing. Its id is the run's
execution id. It is created when the run is accepted, so the Execution Workspace
can list a run before its execution result exists, and it keeps the self healing
outcome after the in memory event stream is gone.

The outcome is the one at the end of the run. A suggestion a tester accepts or
rejects later does not change it.
"""

from datetime import datetime, timezone
from uuid import UUID

from pydantic import BaseModel, Field

RUNNING = "running"
FINISHED = "finished"
INTERRUPTED = "interrupted"

# Finished and interrupted runs kept per project. Running ones are never trimmed.
HEALING_RUNS_KEEP = 200


def _now() -> datetime:
    return datetime.now(timezone.utc)


class HealingRun(BaseModel):
    id: UUID
    project_id: UUID
    test_case_id: UUID
    # Copied, so the run keeps its name when the test case is deleted.
    test_case_title: str = ""
    requested_by_user_id: UUID | None = None
    status: str = RUNNING
    # queued, running_test, analyzing, heal_locators, verify_locators,
    # repair_script, verify_script, rerun
    stage: str = "queued"
    # The `summarize_healing` payload (healing_status.py), set when the run ends.
    outcome: str | None = None
    message: str = ""
    locator_heals: list[dict] = Field(default_factory=list)
    script_heals: list[dict] = Field(default_factory=list)
    test_status: str | None = None
    started_at: datetime = Field(default_factory=_now)
    updated_at: datetime = Field(default_factory=_now)
    finished_at: datetime | None = None

    def interrupt(self, message: str) -> None:
        self.status = INTERRUPTED
        self.outcome = INTERRUPTED
        self.message = message
        self.finished_at = self.updated_at = _now()


def expired_run_ids(runs: list[HealingRun]) -> list[UUID]:
    """Finished runs of one project beyond the retention limit."""
    done = sorted((run for run in runs if run.status != RUNNING), key=lambda run: run.started_at, reverse=True)
    return [run.id for run in done[HEALING_RUNS_KEEP:]]
