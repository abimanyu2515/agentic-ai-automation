"""
Saved healing runs (spec 0011, saved healing runs amendment).

Records each backend run of a test case started with self healing, so the
Execution Workspace can reopen it while it runs and after it ends. The execution
id is the run id.

`start`, `set_stage`, `finish`, and `delete_runs` log any problem and never raise:
this record must not break a run or a delete. Reads do raise.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from uuid import UUID

from backend.models.healing_run import FINISHED, HealingRun
from backend.repository.healing_run_store import HealingRunStore, get_healing_run_store

logger = logging.getLogger(__name__)

INTERRUPTED_MESSAGE = "The backend restarted before this run finished. Run it again."


class HealingRunService:
    def __init__(self, store: HealingRunStore | None = None):
        self._store = store

    @property
    def store(self) -> HealingRunStore:
        return self._store or get_healing_run_store()

    def start(
        self, project_id: UUID, execution_id: UUID, test_case_id: UUID, test_case_title: str,
        requested_by_user_id: UUID | None = None,
    ) -> None:
        try:
            self.store.save(HealingRun(
                id=execution_id, project_id=project_id, test_case_id=test_case_id,
                test_case_title=test_case_title or "", requested_by_user_id=requested_by_user_id,
            ))
        except Exception:
            logger.exception("Saving the healing run failed: execution_id=%s", execution_id)

    def set_stage(self, project_id: UUID, execution_id: UUID | None, stage: str) -> None:
        self._update(project_id, execution_id, stage=stage)

    def finish(self, project_id: UUID, execution_id: UUID | None, summary: dict, test_status: str | None) -> None:
        """`summary` is the `summarize_healing` payload."""
        self._update(
            project_id, execution_id,
            status=FINISHED,
            outcome=summary.get("outcome"),
            message=summary.get("message") or "",
            locator_heals=summary.get("locator_heals") or [],
            script_heals=summary.get("script_heals") or [],
            test_status=test_status,
            finished_at=datetime.now(timezone.utc),
        )

    def _update(self, project_id: UUID, execution_id: UUID | None, **changes) -> None:
        if execution_id is None:  # a direct caller that started no healing run
            return
        try:
            run = self.store.get(project_id, execution_id)
            if run is None:
                return
            self.store.save(run.model_copy(update={**changes, "updated_at": datetime.now(timezone.utc)}))
        except Exception:
            logger.exception("Updating the healing run failed: execution_id=%s", execution_id)

    def delete_runs(self, project_id: UUID, execution_ids: list[UUID]) -> None:
        try:
            self.store.delete(project_id, execution_ids)
        except Exception:
            logger.exception("Deleting healing runs failed: project_id=%s", project_id)

    def list_runs(self, project_id: UUID, limit: int = 50) -> list[HealingRun]:
        return self.store.list_runs(project_id, limit)

    def get_run(self, project_id: UUID, execution_id: UUID) -> HealingRun | None:
        return self.store.get(project_id, execution_id)

    def interrupt_running(self) -> int:
        """Close the runs the last process left running. Called once at startup."""
        return self.store.interrupt_running(INTERRUPTED_MESSAGE)
