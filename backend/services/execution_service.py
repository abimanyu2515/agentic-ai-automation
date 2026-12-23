from datetime import datetime, timezone
import logging
from uuid import UUID, uuid4
from typing import Callable, Any

from backend.models.execution_result import (
    ANALYSIS_BUG_FIELDS,
    ANALYSIS_OWNED_FIELDS,
    AnalysisStatus,
    ExecutionResult,
    ExecutionStatus,
)
from backend.models.test_case import TestCase, TestCaseStatus
from backend.repository.project_repository import get_project_repository
from backend.services.approval_service import has_script, is_approved, require_approved, require_script
from backend.services.artifact_manager import workspace_run_sources
from backend.services.run_file_service import RunFileService, backend_run_sources

logger = logging.getLogger(__name__)

# Live event logs of batch runs, keyed by batch ID. The batch stream route and
# the chat assistant's status refresh read them. In memory, per process.
active_batch_events: dict[str, list[dict]] = {}

# Event Dispatcher for decoupling execution completion from report compilation
_execution_completed_listeners: list[Callable[[UUID, ExecutionResult], Any]] = []

def register_execution_completed_listener(listener: Callable[[UUID, ExecutionResult], Any]) -> None:
    """Registers a listener function to be called when an execution finishes."""
    if listener not in _execution_completed_listeners:
        _execution_completed_listeners.append(listener)

def emit_execution_completed(project_id: UUID, execution_result: ExecutionResult) -> None:
    """Dispatches execution completion events to all registered listeners."""
    for listener in _execution_completed_listeners:
        try:
            listener(project_id, execution_result)
        except Exception as err:
            import logging
            logging.error(f"[EventBus] Listener error on ExecutionCompleted: {err}")


def completed_message(queued_analyses: list[UUID]) -> str:
    """Spec 0024, AC-15: the batch's Completed line, with this batch's
    analyses still queued or running at the moment it is sent."""
    message = "Batch execution complete."
    if not queued_analyses:
        return message
    try:
        from backend.services.failure_analysis_queue import get_failure_analysis_queue

        running = get_failure_analysis_queue().count_in_flight(queued_analyses)
    except Exception:
        logger.debug("Failure analysis count unavailable", exc_info=True)
        running = 0
    if running == 1:
        return f"{message} 1 failure analysis still running."
    if running > 1:
        return f"{message} {running} failure analyses still running."
    return message


_A11Y_GATE_MODES = ("off", "warn", "block")
_A11Y_BLOCK_SEVERITIES = ("critical", "serious")


class ExecutionService:
    def __init__(self, analysis_service=None, bug_report_service=None, accessibility_service=None,
                 visual_service=None):
        self._analysis_service = analysis_service
        self._bug_report_service = bug_report_service
        self._accessibility_service = accessibility_service
        self._visual_service = visual_service

    @property
    def repo(self):
        return get_project_repository()

    @property
    def analysis_service(self):
        """The log analyser shared with ExecutionAnalysisAgent. Inject a stub in tests."""
        if self._analysis_service is None:
            from backend.services.log_analysis_service import LogAnalysisService

            self._analysis_service = LogAnalysisService(repo=self.repo)
        return self._analysis_service

    @property
    def bug_report_service(self):
        """Drafts bug reports for Product Bug failures, as BugReportingAgent does in graph runs."""
        if self._bug_report_service is None:
            from backend.services.bug_report_service import BugReportService

            self._bug_report_service = BugReportService(project_repo=self.repo)
        return self._bug_report_service

    @property
    def accessibility_service(self):
        """Builds and gates accessibility reports, as AccessibilityAgent does in graph runs."""
        if self._accessibility_service is None:
            from backend.services.accessibility_service import AccessibilityService

            self._accessibility_service = AccessibilityService(project_repo=self.repo)
        return self._accessibility_service

    def apply_accessibility(self, project_id: UUID, result: ExecutionResult, raw, *, enabled: bool | None = None,
                            test_case=None, background_tasks=None):
        """Spec 0021, AC-1, AC-2, AC-6: the batch and workspace twin of
        AccessibilityAgent plus BugReportingAgent's accessibility loop. Builds,
        gates, and saves the run's report, then drafts its bugs. Pass the saved
        result, so the gate uses the stored snapshot. Never raises.

        With `background_tasks` the report is saved and gated with the axe text
        now, and the LLM explanation and the bug drafts (which quote it) run
        after the response, so a webhook never waits on the LLM."""
        try:
            report = self.accessibility_service.process(
                project_id, result, raw, enabled=enabled, enrich=background_tasks is None,
            )
        except Exception:
            logger.exception("Accessibility processing failed: execution_id=%s", result.id)
            return None
        if background_tasks is not None:
            background_tasks.add_task(self._enrich_and_draft_accessibility, project_id, report, result, test_case)
            return report
        # draft_from_accessibility never raises and only drafts for a succeeded scan.
        self.bug_report_service.draft_from_accessibility(project_id, report, result, test_case)
        return report

    @property
    def visual_service(self):
        """Builds visual regression reports, as VisualRegressionAgent does in graph runs (spec 0013)."""
        if self._visual_service is None:
            from backend.services.visual_regression_service import VisualRegressionService

            self._visual_service = VisualRegressionService()
        return self._visual_service

    def apply_visual(self, project_id: UUID, result: ExecutionResult, raw, *, enabled: bool | None = None,
                     background_tasks=None):
        """Spec 0013, AC-1, AC-2, AC-5: the batch and workspace twin of
        VisualRegressionAgent. Compares, saves, and then triages changed pages
        after the response (or on a daemon thread). Never raises."""
        try:
            report = self.visual_service.process(project_id, result, raw, enabled=enabled)
        except Exception:
            logger.exception("Visual regression processing failed: execution_id=%s", result.id)
            return None
        if report is None or not report.counts.get("changed"):
            return report
        if background_tasks is not None:
            background_tasks.add_task(self.visual_service.triage_saved, report.id)
        else:
            import threading

            from backend.services.llm_context import run_in_context

            threading.Thread(
                target=run_in_context(lambda: self.visual_service.triage_saved(report.id)),
                name=f"visual-triage-{report.id}",
                daemon=True,
            ).start()
        return report

    @staticmethod
    def _echoed_visual_decision(payload: dict) -> bool | None:
        """The engine's own capture decision (`visual_settings.enabled`), or None to use the snapshot."""
        echo = payload.get("visual_settings")
        if isinstance(echo, dict) and isinstance(echo.get("enabled"), bool):
            return echo["enabled"]
        return None

    def _enrich_and_draft_accessibility(self, project_id: UUID, report, result: ExecutionResult, test_case) -> None:
        """The after response half of `apply_accessibility`. Never raises."""
        report = self.accessibility_service.enrich_saved(report, result)
        self.bug_report_service.draft_from_accessibility(project_id, report, result, test_case)

    def _resolve_workspace_snapshot(self, project_id: UUID, exec_id: UUID, payload: dict) -> dict | None:
        """Spec 0021, *Workspace run settings* step 3: the snapshot of a workspace
        run, which has no backend side start. A saved snapshot wins; otherwise
        it is built from the project now, with the engine's echoed gate settings
        overlaid. None when the project no longer exists."""
        from backend.services.project_configuration import ProjectConfigurationError, capture_project_snapshot

        try:
            saved = self.repo.get_execution_result(project_id, exec_id)
        except Exception:
            logger.warning("Saved execution could not be read, building its snapshot: execution_id=%s", exec_id)
            self._rollback()
            saved = None
        if saved is not None and saved.project_config_snapshot:
            return dict(saved.project_config_snapshot)

        try:
            project = self.repo.get_project(project_id)
        except Exception:
            logger.warning("Project could not be read for the run snapshot: project_id=%s", project_id)
            self._rollback()
            project = None
        if project is None:
            return None
        try:
            snapshot = capture_project_snapshot(project)
        except ProjectConfigurationError:
            logger.warning("Project not ready at finalize, snapshot taken without checks: project_id=%s", project_id)
            snapshot = capture_project_snapshot(project, require_ready=False)

        visual_echo = payload.get("visual_settings")
        if isinstance(visual_echo, dict) and visual_echo.get("gate_mode") in ("off", "warn", "block"):
            snapshot["visual_gate_mode"] = visual_echo["gate_mode"]

        echo = payload.get("a11y_settings")
        if not isinstance(echo, dict):
            return snapshot
        # Only exact values replace the project's; `enabled` is never written here.
        for field, key, allowed in (
            ("gate_mode", "a11y_gate_mode", _A11Y_GATE_MODES),
            ("block_severity", "a11y_block_severity", _A11Y_BLOCK_SEVERITIES),
        ):
            value = echo.get(field)
            if isinstance(value, str) and value in allowed:
                snapshot[key] = value
            else:
                logger.warning("a11y_settings field ignored: %s", field)
        return snapshot

    def _rollback(self) -> None:
        try:
            self.repo.rollback()
        except Exception:
            logger.debug("Repository rollback failed", exc_info=True)

    @staticmethod
    def _echoed_scan_decision(payload: dict, execution_id) -> bool | None:
        """AC-8, step 6 and 7: the engine's own scan decision, or None to use the snapshot."""
        echo = payload.get("a11y_settings")
        if isinstance(echo, dict):
            enabled = echo.get("enabled")
            if isinstance(enabled, bool):
                return enabled
            logger.warning("a11y_settings field ignored: enabled")
            return None
        error = payload.get("a11y_settings_error")
        if error:
            logger.warning("a11y settings read failed in engine: %s (execution_id=%s)", error, execution_id)
        else:
            logger.warning("no a11y_settings in completed webhook (older engine?): execution_id=%s", execution_id)
        return None

    def _prepare_analysis(self, project_id: UUID, result: ExecutionResult, test_case=None) -> bool:
        """Spec 0024: set a failed run's analysis state before its first save.

        A blocked run is analysed inline (no LLM call: the blocked root cause
        and `skipped`, AC-9). Any other failed or errored run is marked
        `pending` (AC-1, AC-2). Returns True when the run must be queued after
        it is saved. Passed and skipped runs are untouched. Never raises."""
        if getattr(result.status, "value", result.status) in (
            ExecutionStatus.PASSED.value, ExecutionStatus.SKIPPED.value,
        ):
            return False
        from backend.services.script_safety import BLOCKED_SCRIPT

        if result.failure_category == BLOCKED_SCRIPT:
            try:
                self.analysis_service.analyze(project_id, result, test_case)
            except Exception:
                logger.exception("Blocked run analysis failed: execution_id=%s", result.id)
            return False
        result.analysis_status = AnalysisStatus.PENDING
        result.analyzed_at = None
        return True

    @staticmethod
    def _enqueue_analysis(project_id: UUID, execution_id: UUID) -> bool:
        """Hand a saved `pending` run to the failure analysis queue (spec 0024). Never raises."""
        try:
            from backend.services.failure_analysis_queue import get_failure_analysis_queue

            return get_failure_analysis_queue().enqueue(project_id, execution_id)
        except Exception:
            logger.exception("Failure analysis could not be queued: execution_id=%s", execution_id)
            return False

    @staticmethod
    def _carry_saved_analysis(result: ExecutionResult, saved: ExecutionResult) -> None:
        """Spec 0024, AC-10: a repeated webhook keeps the saved analysis and bug fields."""
        for field in ANALYSIS_OWNED_FIELDS + ANALYSIS_BUG_FIELDS:
            setattr(result, field, getattr(saved, field))
        provenance = (saved.ai_provenance or {}).get("analysis")
        if provenance is not None:
            result.ai_provenance = {**(result.ai_provenance or {}), "analysis": provenance}

    def _capture_snapshot(self, project_id: UUID) -> dict[str, str]:
        """The project's configuration at accept time (spec 0001). Raises
        ProjectConfigurationError("PROJECT_NOT_READY") when it is incomplete."""
        from backend.services.project_configuration import capture_project_snapshot

        project = self.repo.get_project(project_id)
        if project is None:
            raise ValueError(f"Project {project_id} not found")
        return capture_project_snapshot(project)

    def start_test_case_run(
        self, project_id: UUID, test_case_id: UUID, background_tasks=None, workflow_service=None,
        *, requested_by_user_id: UUID | None = None,
    ) -> UUID:
        """Start the existing single-case execution flow and return its execution ID.

        `requested_by_user_id` is in the weekly self healing summary email with the project owner."""
        from threading import Thread
        from uuid import uuid4

        from backend.services.healing_run_service import HealingRunService
        from backend.services.workflow_service import active_execution_events, run_execution_and_stream
        test_case = self.repo.get_test_case(test_case_id)
        if test_case is None:
            raise ValueError(f"Test case {test_case_id} not found")
        # Spec 0015, AC-2: nothing is queued or saved for an unapproved test case.
        require_approved([test_case])
        # Nor for one with no script: the run would start, then fail unseen.
        require_script(test_case)
        # Spec 0001, AC-3 and AC-4: refuse an unready project before anything is
        # queued, and capture the configuration this run must use.
        project_config = self._capture_snapshot(project_id)
        execution_id = uuid4()
        # Spec 0011: saved before queueing, so the run can be reopened right away.
        HealingRunService().start(
            project_id, execution_id, test_case_id, getattr(test_case, "title", ""), requested_by_user_id
        )
        # Dashboard activity feed: one start entry per single run. Never raises.
        from backend.services.activity_feed import record_run_started

        record_run_started(project_id, execution_id, test_case, user_id=requested_by_user_id)
        # Reset the test case's event log before queueing, so a reader never
        # mistakes the previous run's "Completed" event for this run's.
        active_execution_events[str(test_case_id)] = []
        if workflow_service is None:
            from backend.services.workflow_service import WorkflowService

            workflow_service = WorkflowService()
        if background_tasks is not None:
            background_tasks.add_task(
                run_execution_and_stream, workflow_service, project_id, test_case_id, execution_id, background_tasks,
                project_config, requested_by_user_id,
            )
        else:
            Thread(
                target=run_execution_and_stream,
                args=(workflow_service, project_id, test_case_id, execution_id, None, project_config, requested_by_user_id),
                name=f"chat-execution-{execution_id}",
                daemon=True,
            ).start()
        return execution_id

    def start_batch_run(
        self,
        project_id: UUID,
        test_case_ids: list[UUID],
        background_tasks=None,
        *,
        enforce_project_scope: bool = True,
        test_cycle_id: UUID | None = None,
        requested_by_user_id: UUID | None = None,
    ) -> UUID:
        """Run the existing sequential batch workflow and expose its event stream.

        Spec 0012: every run of the batch is saved with the returned `batch_id`,
        and with `test_cycle_id` when the caller checked a real cycle (AC-1, AC-2).
        `requested_by_user_id` is the actor of the batch's activity feed entries;
        its member runs write none of their own."""
        from threading import Thread
        from backend.services.activity_feed import record_batch_error, record_batch_finished, record_batch_started
        from backend.models.batch_context import BatchContext, QueueItem
        from backend.models.execution_result import ExecutionStatus
        from backend.services.batch_queue_manager import BatchQueueManager
        from backend.services.llm_context import llm_call_context
        from backend.services.object_repository_service import ObjectRepositoryService
        from backend.services.script_runner import ScriptRunner

        if enforce_project_scope:
            selected = {case.id: case for case in self.repo.get_test_cases_for_project(project_id)}
            requested = [selected.get(case_id) for case_id in test_case_ids]
        else:
            requested = [self.repo.get_test_case(case_id) for case_id in test_case_ids]
            selected = {case.id: case for case in requested if case is not None}
        # Spec 0015, AC-2: one unapproved case refuses the whole batch.
        require_approved([case for case in requested if case])
        runnable = [case for case in requested if case and has_script(case)]
        if not runnable:
            raise ValueError("No runnable test cases selected")
        project_config = self._capture_snapshot(project_id)

        batch_id = uuid4()
        batch_id_text = str(batch_id)
        # Spec 0012, AC-12, AC-13: the log is never empty and names its project,
        # so the gate can answer for a batch with no saved run yet.
        events: list[dict] = [
            {"status": "Started", "project_id": str(project_id), "log": "Initializing batch queue runner..."}
        ]
        active_batch_events[batch_id_text] = events
        renderer = ObjectRepositoryService(project_repo=self.repo).renderer()
        queue = []
        for index, case in enumerate(runnable):
            title = case.title.lower()
            required_state = "LOGIN"
            if "search" in title:
                required_state = "SEARCH"
            elif "select" in title or "result" in title:
                required_state = "RESULTS"
            elif "book" in title:
                required_state = "BOOKING"
            elif "confirm" in title:
                required_state = "CONFIRMATION"
            queue.append(QueueItem(
                task_id=f"TASK-{index + 1}",
                testcase_id=case.id,
                required_state=required_state,
                playwright_script=renderer.render(case),
                record_video=case.record_video,
                dataset_row=index,
                priority=1,
                estimated_duration=30.0,
            ))
        context = BatchContext(
            batch_id=batch_id_text, project_id=project_id, queue=queue, project_config=project_config,
        )

        def append_event(status: str, message: str, current_item=None) -> None:
            total = len(context.queue)
            completed = context.passed + context.failed + context.skipped
            remaining = total - completed
            events.append({
                "status": status,
                "log": message,
                "progress": int(completed / total * 100) if total else 0,
                "total_tasks": total,
                "remaining_tasks": remaining,
                "passed_count": context.passed,
                "failed_count": context.failed,
                "skipped_count": context.skipped,
                "current_state": context.current_state,
                "next_required_state": current_item.required_state if current_item else "N/A",
                "navigation_decision": context.navigation_decision or "N/A",
                "current_retry": context.current_retry_count,
                "current_dataset_row": context.current_dataset_row if context.current_dataset_row is not None else 0,
                "etr": f"{remaining * 30}s" if remaining else "0s",
            })

        def refuse_item(test_case_id: UUID) -> str | None:
            """Spec 0015, AC-3: an approval withdrawn while the batch runs stops that case."""
            case = self.repo.get_test_case(test_case_id)
            if case is None:
                return "The test case was deleted before it ran."
            return None if is_approved(case) else "Not run: the test case is no longer approved."

        # A batch started from chat runs in a plain thread, which has no request
        # context, so its LLM calls would be recorded without a project.
        @llm_call_context(operation="execute_batch", project_id=project_id, run_id=batch_id)
        def run() -> None:
            marker_lines: dict[str, list[str]] = {}

            def schedule(callback, *args, name: str) -> None:
                if background_tasks is not None:
                    background_tasks.add_task(callback, *args)
                else:
                    Thread(target=callback, args=args, name=name, daemon=True).start()

            def on_runner_log(line):
                active_item = next((item for item in context.queue if item.status == "running"), None)
                if active_item and "[OBJREPO]" in str(line):
                    marker_lines.setdefault(active_item.task_id, []).append(str(line))
                append_event("Running", str(line), active_item)

            queued_analyses: list[UUID] = []
            try:
                from backend.services.jira_sync_service import sync_execution_started

                for case in runnable:
                    schedule(
                        sync_execution_started,
                        case.scenario_id,
                        name=f"batch-jira-start-{case.id}",
                    )
                # Spec 0021, AC-1: batch runs scan like graph runs, from the run snapshot.
                # Spec 0029: Playwright and Selenium scripts, each to its own runner.
                runner = ScriptRunner(a11y_scan=self.accessibility_service.scan_enabled(project_config))
                # Spec 0013, AC-1: and screenshot them for visual regression.
                runner.visual_settings = self.visual_service.runner_settings(project_config)
                manager = BatchQueueManager(repo=self.repo, runner=runner, on_log=on_runner_log)
                manager.refuse_item = refuse_item
                # Spec 0026, AC-9: kept as each test case ends, before it can run again.
                run_files = RunFileService()
                result_ids = {item.task_id: uuid4() for item in context.queue}
                screenshots: dict[str, list[str]] = {}

                def keep_files(item, artifacts: dict) -> None:
                    screenshots[item.task_id] = run_files.capture(
                        project_id, result_ids[item.task_id], backend_run_sources(artifacts),
                    )

                manager.on_item_done = keep_files
                manager.run_batch(context)

                from backend.agents.execution_agent import _STATUS_MAP
                from backend.models.test_case import TestCaseStatus
                from backend.services.accessibility_service import read_a11y_file
                from backend.services.object_repository_harvest import read_harvest_file
                from backend.services.playwright_runner import ARTIFACTS_ROOT
                from backend.services.report_service import ReportService
                from backend.services.script_safety import BLOCKED_SCRIPT

                report_service = ReportService(repo=self.repo)
                for item in context.queue:
                    # Read again: the copy from the start would undo edits and decisions made meanwhile.
                    case = self.repo.get_test_case(item.testcase_id) or selected[item.testcase_id]
                    case.status = _STATUS_MAP.get(item.status, TestCaseStatus.BLOCKED)
                    self.repo.update_test_case(case)
                    artifacts = context.artifacts.get(item.task_id, {})
                    screenshot = artifacts.get("screenshots") or []
                    result = ExecutionResult(
                        id=result_ids[item.task_id],
                        test_case_id=case.id,
                        test_cycle_id=test_cycle_id,
                        batch_id=batch_id,
                        status=(
                            ExecutionStatus(item.status)
                            if item.status in {status.value for status in ExecutionStatus}
                            else ExecutionStatus.ERROR
                        ),
                        duration_seconds=item.duration,
                        error_message=item.error_message,
                        failure_category=BLOCKED_SCRIPT if item.script_blocked else None,
                        screenshot_path=screenshot[0].get("path") if screenshot else None,
                        video_path=artifacts.get("video"),
                        trace_path=artifacts.get("trace"),
                        project_config_snapshot=project_config,
                        timeline=artifacts.get("timeline", []),
                    )
                    result.screenshots = screenshots.get(item.task_id) or result.screenshots
                    result._raw_payload = {
                        "timeline": artifacts.get("timeline", []),
                        "logs": artifacts.get("logs", []),
                        "console": artifacts.get("console", []),
                    }
                    # Spec 0024, AC-1, AC-9: saved first (pending, or skipped when
                    # blocked); the analysis runs in the background queue.
                    needs_analysis = self._prepare_analysis(project_id, result, case)
                    self.repo.save_execution_result(project_id, result)
                    run_files.queue_uploads(result.id)
                    self._queue_failure_knowledge(project_id, result)
                    self.apply_object_repository_markers(
                        project_id, result.id, marker_lines.get(item.task_id, [])
                    )
                    self.apply_object_repository_harvest(
                        project_id,
                        case.id,
                        result.id,
                        read_harvest_file(ARTIFACTS_ROOT / str(item.testcase_id)),
                    )
                    # Spec 0021: the saved copy carries the stored snapshot. A skipped
                    # item never ran, so its folder may hold an older run's a11y.json.
                    saved = self._saved_or(project_id, result)
                    raw = None if result.status == ExecutionStatus.SKIPPED else read_a11y_file(
                        ARTIFACTS_ROOT / str(item.testcase_id)
                    )
                    self.apply_accessibility(project_id, saved, raw, test_case=case)
                    if result.status != ExecutionStatus.SKIPPED:
                        from backend.services.visual_regression_service import read_visual_file

                        self.apply_visual(
                            project_id, saved, read_visual_file(ARTIFACTS_ROOT / str(item.testcase_id)),
                        )
                    report_service.compile_reports_with_engine_selection(project_id, result)

                    from backend.services.jira_sync_service import sync_execution_finished

                    schedule(
                        sync_execution_finished,
                        case.scenario_id,
                        result.id,
                        name=f"batch-jira-sync-{result.id}",
                    )

                    if needs_analysis:
                        self._enqueue_analysis(project_id, result.id)
                        queued_analyses.append(result.id)
                        append_event("Running", f"Failure analysis queued for {case.title}", item)

                record_batch_finished(
                    project_id, batch_id, context.passed, context.failed, context.skipped,
                    user_id=requested_by_user_id,
                )
                append_event("Completed", completed_message(queued_analyses))
            except Exception as error:
                logger.exception("Batch execution failed: batch_id=%s", batch_id_text)
                record_batch_error(project_id, batch_id, user_id=requested_by_user_id)
                append_event("Error", f"Batch execution failed: {error}")

        record_batch_started(project_id, batch_id, len(runnable), user_id=requested_by_user_id)
        if background_tasks is not None:
            background_tasks.add_task(run)
        else:
            Thread(target=run, name=f"chat-batch-{batch_id_text}", daemon=True).start()
        return batch_id

    def _saved_or(self, project_id: UUID, result: ExecutionResult) -> ExecutionResult:
        """The persisted copy of a just saved result, or the result itself if the read fails."""
        try:
            saved = self.repo.get_execution_result(project_id, result.id)
        except Exception:
            logger.warning("Saved execution could not be read back: execution_id=%s", result.id)
            self._rollback()
            saved = None
        return result if saved is None else saved

    @staticmethod
    def batch_log_state(project_id: UUID, batch_id: UUID | str) -> str | None:
        """Spec 0012, AC-7, AC-12, AC-13: `running` or `ended` for this project's
        backend batch log, or None when there is no log (a workspace batch, or a
        batch from before a restart) or the log belongs to another project."""
        events = active_batch_events.get(str(batch_id))
        if not events or events[0].get("project_id") != str(project_id):
            return None
        return "ended" if events[-1].get("status") in ("Completed", "Error") else "running"

    @staticmethod
    def batch_in_progress(project_id: UUID, batch_id: UUID | str) -> bool:
        """Spec 0012, AC-7: whether this process is still running this project's batch."""
        return ExecutionService.batch_log_state(project_id, batch_id) == "running"

    def cycle_in_project(self, project_id: UUID, cycle_id: UUID) -> bool:
        """Whether a test cycle exists and its release belongs to this project."""
        try:
            cycle = self.repo.get_test_cycle(cycle_id)
            if cycle is None:
                return False
            release = self.repo.get_release(cycle.release_id)
        except Exception:
            logger.warning("Test cycle could not be read: cycle_id=%s", cycle_id)
            self._rollback()
            return False
        return release is not None and release.project_id == project_id

    def _read_saved(self, project_id: UUID, exec_id: UUID) -> ExecutionResult | None:
        """The copy of a run saved first, if any (spec 0012, AC-5; spec 0024, AC-10)."""
        try:
            return self.repo.get_execution_result(project_id, exec_id)
        except Exception:
            logger.warning("Saved execution could not be read: execution_id=%s", exec_id)
            self._rollback()
            return None

    @staticmethod
    def _queue_failure_knowledge(project_id: UUID, result: ExecutionResult) -> None:
        """Queue a failed or errored run for the knowledge index (spec 0006, AC-14, AC-15).

        Call it right after the result is saved. It only enqueues and never raises.
        Imported lazily to avoid an import cycle with the indexer."""
        from backend.services.knowledge_indexer import queue_knowledge_source
        from backend.services.knowledge_sources import FAILED_EXECUTION_STATUSES

        if getattr(result.status, "value", result.status) in FAILED_EXECUTION_STATUSES:
            queue_knowledge_source(project_id, "execution_failure", result.id)

    def apply_object_repository_markers(self, project_id: UUID, execution_id: UUID, lines: list[str]) -> int:
        """The single place run markers become element and locator health (spec 0004, AC-10).

        finalize_execution passes the workspace `completed` payload's logs; the
        Python runner paths pass the lines they collected from the runner. It
        never raises, so a bad marker can't fail a webhook or a run.
        """
        from backend.services.object_repository_service import ObjectRepositoryService

        return ObjectRepositoryService(project_repo=self.repo).apply_run_markers(project_id, execution_id, lines)

    def harvest_secrets(self, project_id: UUID, test_case_id: UUID | None) -> list:
        """Values redacted from harvested elements: vault credentials and test data.

        Self healing (spec 0011, AC-2) redacts candidates with the same list.
        """
        import logging

        from backend.services import object_repository_harvest as harvest

        secrets: list = []
        try:
            from backend.services.vault_service import VaultService

            secrets.extend(VaultService().get_credentials(str(project_id)))
        except Exception:
            logging.warning("Harvest redaction could not load vault credentials: project_id=%s", project_id)
        try:
            test_case = self.repo.get_test_case(test_case_id) if test_case_id else None
        except Exception:
            test_case = None
        secrets.extend(harvest.values_from_test_data(test_case))
        return secrets

    def apply_object_repository_harvest(self, project_id: UUID, test_case_id: UUID | None, execution_id: UUID, snapshots) -> dict:
        """The single place harvested pages are ingested (spec 0004, AC-18 to AC-20).

        Keeps the first snapshot per path up to harvest_max_pages, redacts the
        project's vault credentials and the test case's test data, then merges
        each page with the reconnaissance rules minus marking missing. Failed
        runs are ingested too. It never raises, so a bad snapshot can't fail a
        webhook or a run.
        """
        import logging

        from backend.services import object_repository_harvest as harvest
        from backend.services.object_repository_service import ObjectRepositoryService, _settings

        totals = {"pages": 0, "added": 0, "updated": 0}
        try:
            settings = _settings()
            if not settings.harvest_enabled:
                return totals
            pages = harvest.parse_snapshots(snapshots, settings.harvest_max_pages)
            if not pages:
                return totals
            secrets = self.harvest_secrets(project_id, test_case_id)

            service = ObjectRepositoryService(project_repo=self.repo)
            for path, elements in pages:
                try:
                    counts = service.ingest_recon(
                        project_id, path, harvest.clean_elements(elements, secrets), mark_missing=False
                    )
                except Exception:
                    logging.exception("Harvest ingest failed for one page: project_id=%s path=%s", project_id, path)
                    continue
                totals["pages"] += 1
                totals["added"] += counts["added"]
                totals["updated"] += counts["updated"]
            project = self.repo.get_project(project_id)
            logging.info(
                "Object repository harvest: project_id=%s execution_id=%s safe_test_environment=%s pages=%s added=%s updated=%s",
                project_id,
                execution_id,
                bool(project and project.is_safe_test_environment),
                totals["pages"],
                totals["added"],
                totals["updated"],
            )
        except Exception:
            logging.exception("Object repository harvest failed: execution_id=%s", execution_id)
        return totals

    def finalize_execution(self, project_id: UUID, payload: dict, background_tasks=None) -> ExecutionResult:
        """
        Processes the completed execution result, updates at-a-glance testcase statuses,
        persists the result record to repository storage, and dispatches the completed event.

        Spec 0024: a failed run is saved `pending` and queued for the failure
        analysis queue at the very end, so the webhook never waits on the LLM.
        A blocked run is analysed inline (no LLM call). A repeated webhook for a
        run whose analysis status is already set keeps that analysis and
        queues nothing (AC-10).
        """
        import uuid
        
        exec_id = uuid.UUID(payload["execution_id"]) if "execution_id" in payload else uuid4()
        test_case_id_str = payload.get("test_case_id")
        if not test_case_id_str:
            test_case_id = UUID("00000000-0000-0000-0000-000000000000")
        else:
            try:
                test_case_id = uuid.UUID(test_case_id_str)
            except ValueError:
                test_case_id = UUID("00000000-0000-0000-0000-000000000000")
        
        status_str = payload.get("status", "error").lower()
        if status_str == "passed":
            status = ExecutionStatus.PASSED
        elif status_str == "failed":
            status = ExecutionStatus.FAILED
        elif status_str == "skipped":
            status = ExecutionStatus.SKIPPED
        else:
            status = ExecutionStatus.ERROR

        # Spec 0012, AC-5: a test_cycle_id must be a real cycle of this project,
        # on both stores. Anything else is saved as null with a warning.
        test_cycle_id_str = payload.get("test_cycle_id")
        test_cycle_id = None
        if test_cycle_id_str and test_cycle_id_str != "undefined" and test_cycle_id_str != "null":
            try:
                test_cycle_id = uuid.UUID(str(test_cycle_id_str))
            except ValueError:
                test_cycle_id = None
            if test_cycle_id is None or not self.cycle_in_project(project_id, test_cycle_id):
                logger.warning(
                    "Webhook test_cycle_id dropped, no such cycle in this project: execution_id=%s test_cycle_id=%s",
                    exec_id, test_cycle_id_str,
                )
                test_cycle_id = None

        # Spec 0012, AC-5: an invalid batch_id is saved as null, and a batch id
        # saved first is kept when the webhook repeats.
        batch_id = None
        batch_id_raw = payload.get("batch_id")
        if batch_id_raw:
            try:
                batch_id = uuid.UUID(str(batch_id_raw))
            except ValueError:
                logger.warning(
                    "Webhook batch_id dropped, not a UUID: execution_id=%s batch_id=%r", exec_id, batch_id_raw,
                )
        prior = self._read_saved(project_id, exec_id)
        if prior is not None and prior.batch_id is not None:
            batch_id = prior.batch_id

        result = ExecutionResult(
            id=exec_id,
            test_case_id=test_case_id,
            status=status,
            duration_seconds=payload.get("duration_seconds", 0.0),
            error_message=payload.get("error_message"),
            screenshot_path=payload.get("screenshot_path"),
            video_path=payload.get("video_path"),
            trace_path=payload.get("trace_path"),
            browser_version=payload.get("browser_version"),
            executed_at=datetime.now(timezone.utc),
            test_cycle_id=test_cycle_id,
            batch_id=batch_id,
            timeline=payload.get("timeline", []),
            screenshots=payload.get("screenshots", [])
        )

        # Attach raw webhook payload so report listener can access timeline/screenshots
        result._raw_payload = payload

        # Spec 0021: a workspace run has no backend side start, so its snapshot is
        # resolved here, before triage and bug drafting read it. A repeated
        # webhook reuses the snapshot saved the first time.
        result.project_config_snapshot = self._resolve_workspace_snapshot(project_id, exec_id, payload)

        # 0. Spec 0024: the failure analysis runs in the background queue. A
        #    repeat of a run that already has an analysis status keeps it (AC-10).
        needs_analysis = False
        if prior is not None and prior.analysis_status is not None:
            self._carry_saved_analysis(result, prior)
        else:
            try:
                case = self.repo.get_test_case(test_case_id)
            except Exception:
                self._rollback()
                case = None
            needs_analysis = self._prepare_analysis(project_id, result, case)

        # 1. Persist result
        self.repo.save_execution_result(project_id, result)
        # Spec 0026: keep the run's files, then upload them in the background.
        run_files = RunFileService()
        run_files.capture(project_id, exec_id, workspace_run_sources(exec_id, payload))
        run_files.queue_uploads(exec_id)
        self._queue_failure_knowledge(project_id, result)

        # 1b. Element and locator health from the run's [OBJREPO] markers.
        self.apply_object_repository_markers(project_id, exec_id, payload.get("logs") or [])

        # 1c. Pages the run visited, harvested by the workspace engine.
        if payload.get("harvest") is not None:
            self.apply_object_repository_harvest(project_id, result.test_case_id, exec_id, payload.get("harvest"))

        tc = self.repo.get_test_case(test_case_id)

        # 1c2. Dashboard activity feed: a workspace run has no user. A repeated
        #      webhook (a copy was saved first) writes no second entry, and a
        #      batch member writes none at all.
        if prior is None and batch_id is None and tc is not None:
            from backend.services.activity_feed import ACTOR_WORKSPACE, record_run_finished

            record_run_finished(
                project_id, exec_id, tc, status.value, result.duration_seconds, actor_label=ACTOR_WORKSPACE,
            )

        # 1d. Accessibility report and its bugs (spec 0021), from the persisted
        #     copy so the gate always uses the snapshot that was stored first.
        if result.project_config_snapshot is None:
            logger.warning(
                "Project gone, accessibility processing skipped: project_id=%s execution_id=%s",
                project_id, exec_id,
            )
        else:
            saved = self._saved_or(project_id, result)
            saved._raw_payload = payload
            self.apply_accessibility(
                project_id,
                saved,
                payload.get("a11y"),
                enabled=self._echoed_scan_decision(payload, exec_id),
                test_case=tc,
                background_tasks=background_tasks,
            )
            # 1e. Visual regression report (spec 0013). The engine posts page
            #     metadata only; the screenshots are in its run folder.
            self.apply_visual(
                project_id,
                saved,
                payload.get("visual"),
                enabled=self._echoed_visual_decision(payload),
                background_tasks=background_tasks,
            )
            result = saved

        # 2. Update at-a-glance run outcome status on the TestCase model.
        # Human approval and evaluation metadata fields remain completely IMMUTABLE.
        if tc:
            tc = self.repo.get_test_case(tc.id) or tc
            if status == ExecutionStatus.PASSED:
                tc.status = TestCaseStatus.PASSED
            elif status == ExecutionStatus.FAILED:
                tc.status = TestCaseStatus.FAILED
            else:
                tc.status = TestCaseStatus.BLOCKED
            self.repo.update_test_case(tc)

        # 3. Emit Execution Completed Event (handled asynchronously by ReportService)
        emit_execution_completed(project_id, result)

        # 4. Spec 0024, AC-2: queue the analysis last, after everything above.
        if needs_analysis:
            self._enqueue_analysis(project_id, exec_id)

        return result
