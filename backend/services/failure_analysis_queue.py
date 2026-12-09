"""
The failure analysis queue for UI and batch runs (spec 0024).

A failed UI (workspace webhook) or batch run is saved first with
`analysis_status = pending`, then queued here by id. A small thread pool
(`failure_analysis.workers`, default 2) works through the queue. Each job:

1. reads the saved run and its test case (a run no longer `pending` is skipped),
2. runs the `analysis` knowledge retrieval stage when
   `rag.workflow_retrieval_enabled` is on (AC-3),
3. runs `LogAnalysisService.analyze` (LLM, or its fallback),
4. saves only the analysis owned fields, only while the run is still
   `pending` (`save_execution_analysis`, AC-4),
5. and, only when that write changed the row: drafts a bug report for a
   Product Bug (AC-6), queues the knowledge entry again, compiles the reports
   again (AC-5), and posts one Jira comment for a `done` analysis (AC-7).

Every step runs in its own `try`, so one failure never skips the rest, and
after an error the step rolls back and clears the session. No job raises out
of the queue. Jobs carry ids only and run under `run_in_context`, and every
job releases its database session when it ends (spec 0022).

The queue lives in memory. `sweep_pending` at startup queues runs a restart
left `pending` again, or ends old ones as `fallback` (AC-12).
"""

from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Callable, Iterable
from uuid import UUID

from backend.models.execution_result import (
    ANALYSIS_BUG_FIELDS,
    ANALYSIS_OWNED_FIELDS,
    AnalysisStatus,
    ExecutionResult,
)

logger = logging.getLogger(__name__)

INTERRUPTED_ROOT_CAUSE = "Analysis was interrupted by a restart and not run again."
PRODUCT_BUG = "Product Bug"


def _value(item):
    return getattr(item, "value", item)


def _settings():
    from backend.config.settings import get_settings

    return get_settings()


def _default_service():
    from backend.services.execution_service import ExecutionService

    return ExecutionService()


class FailureAnalysisQueue:
    """Process wide queue of failure analyses. Inject collaborators in tests."""

    def __init__(
        self,
        workers: int | None = None,
        service_factory: Callable[[], object] | None = None,
        settings=None,
        retrieval_agent_factory: Callable[[], object] | None = None,
        report_compiler: Callable[[object, UUID, ExecutionResult], object] | None = None,
        knowledge_queue: Callable[[UUID, str, UUID], None] | None = None,
        jira_comment: Callable[[UUID, UUID | None, UUID], object] | None = None,
        session_release: Callable[[object], None] | None = None,
        clock: Callable[[], datetime] | None = None,
    ):
        self._workers = workers
        self._service_factory = service_factory or _default_service
        self._settings = settings
        self._retrieval_agent_factory = retrieval_agent_factory
        self._report_compiler = report_compiler
        self._knowledge_queue = knowledge_queue
        self._jira_comment = jira_comment
        self._session_release = session_release
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._lock = threading.Lock()
        self._in_flight: set[UUID] = set()
        self._executor: ThreadPoolExecutor | None = None

    # ------------------------------------------------------------ settings

    @property
    def settings(self):
        return self._settings or _settings()

    @property
    def workers(self) -> int:
        if self._workers is not None:
            return max(1, int(self._workers))
        try:
            return max(1, int(self.settings.failure_analysis.workers))
        except Exception:
            return 2

    # ------------------------------------------------------------ queue

    def enqueue(self, project_id: UUID, execution_id: UUID) -> bool:
        """Queue one analysis by id. False when the id is already in flight or
        the job could not be submitted. Never raises."""
        try:
            from backend.services.llm_context import run_in_context

            with self._lock:
                if execution_id in self._in_flight:
                    return False
                if self._executor is None:
                    self._executor = ThreadPoolExecutor(
                        max_workers=self.workers, thread_name_prefix="failure-analysis",
                    )
                self._in_flight.add(execution_id)
                depth = len(self._in_flight)
                try:
                    self._executor.submit(run_in_context(self._run_job), project_id, execution_id)
                except Exception:
                    self._in_flight.discard(execution_id)
                    raise
            logger.info("Failure analysis queued: execution_id=%s queue_depth=%s", execution_id, depth)
            return True
        except Exception:
            logger.exception("Failure analysis could not be queued: execution_id=%s", execution_id)
            return False

    def is_in_flight(self, execution_id: UUID) -> bool:
        with self._lock:
            return execution_id in self._in_flight

    def count_in_flight(self, execution_ids: Iterable[UUID]) -> int:
        """How many of these ids are queued or running right now (AC-15)."""
        with self._lock:
            return sum(1 for execution_id in set(execution_ids) if execution_id in self._in_flight)

    def shutdown(self) -> None:
        """Cancel queued jobs and return at once; running ones are not waited for (AC-11)."""
        with self._lock:
            executor, self._executor = self._executor, None
            self._in_flight.clear()
        if executor is not None:
            executor.shutdown(wait=False, cancel_futures=True)

    # ------------------------------------------------------------ job

    def _release(self, repo) -> None:
        try:
            if self._session_release is not None:
                self._session_release(repo)
            else:
                from backend.services.knowledge_indexer import release_repository_session

                release_repository_session(repo)
        except Exception:
            logger.debug("Repository session release failed", exc_info=True)

    def _recover(self, repo) -> None:
        """After any error in a step: roll back and clear the session before the next step."""
        try:
            repo.rollback()
        except Exception:
            logger.debug("Repository rollback failed", exc_info=True)
        self._release(repo)

    def _step(self, name: str, execution_id: UUID, repo, fn, default=None):
        try:
            return fn()
        except Exception as exc:
            logger.warning(
                "Failure analysis step failed: step=%s execution_id=%s error=%s",
                name, execution_id, type(exc).__name__,
            )
            self._recover(repo)
            return default

    def _run_job(self, project_id: UUID, execution_id: UUID) -> None:
        started = time.monotonic()
        service = None
        repo = None
        status = "not run"
        try:
            service = self._service_factory()
            repo = service.repo
            logger.info("Failure analysis started: execution_id=%s", execution_id)
            status = self._analyse(service, repo, project_id, execution_id)
        except Exception:
            logger.exception("Failure analysis job failed: execution_id=%s", execution_id)
            if repo is not None:
                self._recover(repo)
        finally:
            with self._lock:
                self._in_flight.discard(execution_id)
            if repo is not None:
                self._release(repo)
            logger.info(
                "Failure analysis finished: execution_id=%s status=%s seconds=%.1f",
                execution_id, status, time.monotonic() - started,
            )

    def _analyse(self, service, repo, project_id: UUID, execution_id: UUID) -> str:
        result = self._step("read", execution_id, repo, lambda: repo.get_execution_result(project_id, execution_id))
        if result is None:
            return "missing"
        if _value(result.analysis_status) != AnalysisStatus.PENDING.value:
            # Already final (a second sweep, a duplicate enqueue): nothing to do.
            return f"already {_value(result.analysis_status)}"
        case = self._step("test_case", execution_id, repo, lambda: repo.get_test_case(result.test_case_id))

        context = self._step(
            "retrieval", execution_id, repo, lambda: self._retrieve(project_id, result, case), default=[],
        ) or []

        self._run_analysis(service, project_id, result, case, context)

        fields = {field: getattr(result, field) for field in ANALYSIS_OWNED_FIELDS}
        provenance = (result.ai_provenance or {}).get("analysis")
        if provenance is not None:
            fields["ai_provenance"] = {"analysis": provenance}
        changed = self._step(
            "save_analysis", execution_id, repo,
            lambda: repo.save_execution_analysis(project_id, execution_id, fields), default=False,
        )
        final_status = _value(result.analysis_status)
        if not changed:
            # AC-5, AC-7: a late duplicate; whoever changed the row runs the refreshes.
            logger.info("Failure analysis not saved, run no longer pending: execution_id=%s", execution_id)
            return f"{final_status} (not saved)"

        if result.failure_category == PRODUCT_BUG:
            self._step("bug_draft", execution_id, repo, lambda: self._draft_bug(service, repo, project_id, result, case, context))
        self._step("knowledge", execution_id, repo, lambda: self._queue_knowledge(project_id, execution_id))
        self._step("report", execution_id, repo, lambda: self._compile_report(repo, project_id, execution_id))
        if final_status == AnalysisStatus.DONE.value:
            scenario_id = getattr(case, "scenario_id", None)
            self._step("jira_comment", execution_id, repo, lambda: self._comment(project_id, scenario_id, execution_id))
        return final_status

    def _retrieve(self, project_id: UUID, result: ExecutionResult, case) -> list[dict]:
        """AC-3: the graph's `analysis` retrieval stage, for this one run."""
        if not getattr(self.settings.rag, "workflow_retrieval_enabled", False):
            return []
        from backend.models.state import WorkflowState

        if self._retrieval_agent_factory is not None:
            agent = self._retrieval_agent_factory()
        else:
            from backend.agents.knowledge_retrieval_agent import KnowledgeRetrievalAgent

            agent = KnowledgeRetrievalAgent(stage="analysis")
        state = WorkflowState(
            project_id=project_id,
            execution_results=[result],
            generated_test_cases=[case] if case is not None else [],
        )
        state = agent.run(state)
        return list(state.retrieved_context or [])

    @staticmethod
    def _run_analysis(service, project_id: UUID, result: ExecutionResult, case, context: list[dict]) -> None:
        """`analyze` sets the status itself. If it raises anyway, the run gets
        the same fallback as an LLM failure (AC-8)."""
        try:
            service.analysis_service.analyze(project_id, result, case, retrieved_context=context or None)
        except Exception as exc:
            logger.warning("Failure analysis raised, using the fallback: execution_id=%s error=%s",
                           result.id, type(exc).__name__)
            from backend.services.log_analysis_service import LogAnalysisService
            from backend.services.log_evidence_collector import LogEvidence

            LogAnalysisService._apply_fallback(result, LogEvidence(), exc)
            LogAnalysisService._set_status(result, AnalysisStatus.FALLBACK)
        if _value(result.analysis_status) in (None, AnalysisStatus.PENDING.value):
            # A stub or older analyser that left the status alone.
            result.analysis_status = AnalysisStatus.DONE
            result.analyzed_at = datetime.now(timezone.utc)

    @staticmethod
    def _draft_bug(service, repo, project_id: UUID, result: ExecutionResult, case, context: list[dict]) -> None:
        """AC-6: as the graph does, with the retrieved context. `draft_from_execution`
        sets the bug fields in memory only; the second targeted save stores them."""
        service.bug_report_service.draft_from_execution(project_id, result, case, context or None)
        fields = {field: getattr(result, field) for field in ANALYSIS_BUG_FIELDS if getattr(result, field) is not None}
        if fields:
            repo.save_execution_bug_fields(project_id, result.id, fields)

    def _queue_knowledge(self, project_id: UUID, execution_id: UUID) -> None:
        if self._knowledge_queue is not None:
            self._knowledge_queue(project_id, "execution_failure", execution_id)
            return
        from backend.services.knowledge_indexer import queue_knowledge_source

        queue_knowledge_source(project_id, "execution_failure", execution_id)

    def _compile_report(self, repo, project_id: UUID, execution_id: UUID) -> None:
        """AC-5: compile the reports again from the saved run. Logs and console
        lines are not stored, so only the timeline and screenshots come back.
        Never `emit_execution_completed`, which would fire every listener again."""
        saved = repo.get_execution_result(project_id, execution_id)
        if saved is None:
            return
        saved._raw_payload = {"timeline": saved.timeline or [], "screenshots": saved.screenshots or []}
        if self._report_compiler is not None:
            self._report_compiler(repo, project_id, saved)
            return
        from backend.services.report_service import ReportService

        ReportService(repo=repo).compile_reports_with_engine_selection(project_id, saved)

    def _comment(self, project_id: UUID, scenario_id: UUID | None, execution_id: UUID) -> None:
        if self._jira_comment is not None:
            self._jira_comment(project_id, scenario_id, execution_id)
            return
        from backend.services.jira_sync_service import sync_execution_analysis

        sync_execution_analysis(project_id, scenario_id, execution_id)

    # ------------------------------------------------------------ startup sweep

    def sweep_pending(self, repo=None) -> tuple[int, int]:
        """AC-12: queue young `pending` runs again (oldest first) and end old
        ones as `fallback`. Returns (requeued, expired). Never raises."""
        requeued = expired = 0
        if repo is None:
            from backend.repository.project_repository import get_project_repository

            repo = get_project_repository()
        try:
            try:
                rows = repo.get_pending_analysis_executions()
            except Exception as exc:
                logger.warning(
                    "Failure analysis sweep skipped, pending runs could not be read (database not migrated?): %s",
                    type(exc).__name__,
                )
                self._recover(repo)
                return 0, 0
            try:
                max_age = timedelta(hours=float(self.settings.failure_analysis.sweep_max_age_hours))
            except Exception:
                max_age = timedelta(hours=24)
            now = self._clock()
            for project_id, execution_id, executed_at in rows:
                if executed_at is not None and executed_at.tzinfo is None:
                    executed_at = executed_at.replace(tzinfo=timezone.utc)
                young = executed_at is not None and now - executed_at.astimezone(timezone.utc) <= max_age
                if young:
                    if self.enqueue(project_id, execution_id):
                        requeued += 1
                    continue
                fields = {
                    "analysis_status": AnalysisStatus.FALLBACK,
                    "analyzed_at": now,
                    "root_cause_summary": INTERRUPTED_ROOT_CAUSE,
                }
                try:
                    if repo.save_execution_analysis(project_id, execution_id, fields):
                        expired += 1
                except Exception:
                    logger.warning("Failure analysis sweep could not expire a run: execution_id=%s", execution_id)
                    self._recover(repo)
            logger.info("Failure analysis sweep: requeued=%s expired=%s", requeued, expired)
            return requeued, expired
        except Exception:
            logger.exception("Failure analysis sweep failed")
            return requeued, expired
        finally:
            self._release(repo)

    def start_sweep(self) -> threading.Thread:
        """Run the sweep on a daemon thread, so startup never waits for it."""
        from backend.services.llm_context import run_in_context

        thread = threading.Thread(
            target=run_in_context(self.sweep_pending), name="failure-analysis-sweep", daemon=True,
        )
        thread.start()
        return thread


_queue: FailureAnalysisQueue | None = None
_queue_lock = threading.Lock()


def get_failure_analysis_queue() -> FailureAnalysisQueue:
    global _queue
    with _queue_lock:
        if _queue is None:
            _queue = FailureAnalysisQueue()
        return _queue


def set_failure_analysis_queue(queue: FailureAnalysisQueue | None) -> None:
    """Swap the process wide queue. Tests pass one built with fakes."""
    global _queue
    with _queue_lock:
        _queue = queue
