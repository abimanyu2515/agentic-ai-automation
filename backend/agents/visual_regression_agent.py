"""
VisualRegressionAgent

Purpose:
    Turns the screenshots of every executed run into a stored visual regression
    report: pages compared with their approved baselines, new pages adopted as
    baselines, and a gate computed from unreviewed changes (spec 0013).

Workflow Position:
    ExecutionAgent (the runner captures the pages each test visits)
        ↓
    ExecutionAnalysisAgent → (SelfHealingAgent)
        ↓
    AccessibilityAgent
        ↓
    VisualRegressionAgent (one report per execution result)
        ↓
    BugReportingAgent
        ↓
    ReportAgent

Inputs:
    - state.project_id
    - state.execution_results, each with its project_config_snapshot
    - the run folder's visual.json and visual-shots/, written by the runner

Owned outputs:
    - state.visual_results

All diff, baseline, and storage rules live in VisualRegressionService. A
capture failure is recorded on the report and never changes a run's result,
so this agent never raises: a run without a project is logged and skipped.
AI triage runs later, outside the graph, so it never delays the run.
"""

from backend.agents.base import BaseAgent
from backend.models.state import WorkflowState
from backend.services.agent_activity import record_activity
from backend.services.visual_regression_service import (
    VisualRegressionService,
    read_visual_file,
    run_dir_for,
)


def _default_raw_reader(result):
    return read_visual_file(run_dir_for(result))


class VisualRegressionAgent(BaseAgent):
    name = "Visual Regression Agent"
    display_name = "Visual Comparator"

    def __init__(self, visual_service: VisualRegressionService | None = None, raw_reader=None, triage_runner=None):
        self.visual_service = visual_service or VisualRegressionService()
        self.raw_reader = raw_reader or _default_raw_reader
        # Called with each saved report id; by default a daemon thread (AC-5).
        self.triage_runner = triage_runner

    def run(self, state: WorkflowState) -> WorkflowState:
        if not state.execution_results:
            state.add_log(f"{self.name}: no execution results, nothing to compare.")
            return state
        if state.project_id is None:
            state.add_log(f"{self.name}: skipped, the run has no project to save reports to.")
            return state

        state.add_log(f"{self.name} started for {len(state.execution_results)} result(s)")
        done = {r.execution_id for r in state.visual_results}
        # A heal rerun reuses its test case's run folder, so the capture there
        # belongs to the latest result only. A replaced result gets no report.
        for result in state.latest_results():
            if result.id in done:
                continue
            if not self.visual_service.capture_enabled(result.project_config_snapshot):
                state.add_log(f"{self.name}: {result.id} not captured, visual regression is off for this project")
                continue
            try:
                raw = self.raw_reader(result)
            except Exception:
                raw = None
            report = self.visual_service.process(state.project_id, result, raw, enabled=True)
            if report is None:
                continue
            state.visual_results.append(report)
            counts = report.counts
            state.add_log(
                f"{self.name}: {result.id} {report.status.value}, {counts.get('changed', 0)} changed, "
                f"{counts.get('new', 0)} new, {counts.get('unchanged', 0)} unchanged"
            )
            record_activity(
                self.display_name,
                f"{self.case_title(state, result.test_case_id)}: "
                + (f"compared {sum(counts.values())} page screenshot(s) with their baselines · "
                   f"{counts.get('changed', 0)} changed, {counts.get('new', 0)} new, {counts.get('unchanged', 0)} unchanged"
                   if report.status.value == "succeeded" else "the screenshots could not be compared"),
            )
            if counts.get("changed"):
                self._schedule_triage(report.id)

        state.add_log(f"{self.name} completed")
        return state

    def _schedule_triage(self, report_id) -> None:
        if self.triage_runner is not None:
            self.triage_runner(report_id)
            return
        import threading

        from backend.services.llm_context import run_in_context

        threading.Thread(
            target=run_in_context(lambda: self.visual_service.triage_saved(report_id)),
            name=f"visual-triage-{report_id}",
            daemon=True,
        ).start()
