"""
ExecutionAnalysisAgent (the log analyser)

Purpose:
    Triages failed test executions. Each failure is categorized as a Product Bug,
    a Test Environment Issue, or a Flaky Test / Automation Issue, so only real
    defects flow on to BugReportingAgent.

Workflow Position:
    ExecutionAgent
        ↓
    (retrieval_analysis, when RAG workflow retrieval is on)
        ↓
    ExecutionAnalysisAgent
        ↓
    BugReportingAgent (only processes Product Bugs)
        ↓
    ReportAgent

Inputs:
    - state.execution_results: results produced by ExecutionAgent
    - state.generated_test_cases: test case context (title, steps, expected result)
    - state.project_id: used for run history and credential redaction
    - state.retrieved_context: optional project knowledge

Outputs (on each non-passed ExecutionResult):
    - failure_category, root_cause_summary, trace_analysis, screenshot_findings
    - suggest_retry, retest_pending_candidate
    - failing_step, evidence, confidence, flaky_score, frontend_error_detected,
      frontend_error_details, run_history_summary

The analysis itself lives in LogAnalysisService. Batch and webhook (UI) runs
get the same analysis from the failure analysis queue (spec 0024,
backend/services/failure_analysis_queue.py): they are saved `pending` first
and analysed in the background. Here, `analyze` sets `analysis_status` to
`done`, `fallback`, or `skipped` and `analyzed_at` directly.

It reads the run's report.json, error-context.md and trace.zip (text only),
plus earlier runs of the same test case. It falls back to "Test Environment
Issue" with suggest_retry=True when the LLM call fails.
"""

import time

from backend.agents.base import BaseAgent
from backend.models.execution_result import ExecutionStatus
from backend.models.state import WorkflowState
from backend.services.agent_activity import record_activity
from backend.services.llm import LLMService
from backend.services.log_analysis_service import ANALYSIS_FAILED_PREFIX, LogAnalysisService
from backend.services.script_safety import BLOCKED_SCRIPT


class ExecutionAnalysisAgent(BaseAgent):
    """Log analyser: triages every failed execution result in the state."""

    name = "Execution Analysis Agent"
    display_name = "Failure Analyst"

    def __init__(
        self,
        llm_service: LLMService | None = None,
        analysis_service: LogAnalysisService | None = None,
    ):
        """
        Args:
            llm_service: LLM service instance (injected for testing)
            analysis_service: LogAnalysisService instance (injected for testing)
        """
        self.llm_service = llm_service or LLMService(role="analysis", agent="execution_analysis_agent")
        self.analysis_service = analysis_service or LogAnalysisService(llm_service=self.llm_service)

    def run(self, state: WorkflowState) -> WorkflowState:
        if not state.execution_results:
            state.add_log(f"{self.name}: no execution results found to analyze.")
            return state

        # Spec 0011, AC-9, AC-21: after a heal or script repair rerun, only the new results are still untriaged.
        if state.heal_attempts or state.script_repair_attempts:
            pending = [r for r in state.execution_results if r.failure_category is None]
        else:
            pending = list(state.execution_results)
        if not pending:
            state.add_log(f"{self.name}: every result is already analysed.")
            return state

        failed = [r for r in pending if r.status != ExecutionStatus.PASSED]
        if not failed:
            for result in pending:
                self.analysis_service.analyze(state.project_id, result)
            state.add_log(f"{self.name}: skipped analysis as execution passed.")
            return state

        state.add_log(f"{self.name} started analysis of {len(failed)} failed execution(s)")
        record_activity(
            self.display_name,
            f"Triaging {len(failed)} failed run(s) from the Playwright report, error context, trace and run history",
        )
        cases = {tc.id: tc for tc in state.generated_test_cases}
        for result in pending:
            started = time.perf_counter()
            self.analysis_service.analyze(
                state.project_id,
                result,
                cases.get(result.test_case_id),
                state.retrieved_context,
            )
            if result.status == ExecutionStatus.PASSED:
                continue
            state.add_log(
                f"{self.name} triaged execution {result.id}: Category={result.failure_category}, "
                f"Confidence={result.confidence}, Flaky score={result.flaky_score}, "
                f"Root Cause={result.root_cause_summary}"
            )
            self._report_triage(state, result, time.perf_counter() - started)
        state.add_log(f"{self.name} completed analysis")
        return state

    def _report_triage(self, state: WorkflowState, result, seconds: float) -> None:
        """The triage in numbers. The root cause text can quote page data, so it stays in the report."""
        title = self.case_title(state, result.test_case_id)
        if result.failure_category == BLOCKED_SCRIPT:
            record_activity(self.display_name, f"{title}: the script was blocked before it ran, so there was nothing to analyse")
            return
        if (result.root_cause_summary or "").startswith(ANALYSIS_FAILED_PREFIX):
            record_activity(
                self.display_name, f"{title}: the LLM analysis failed · defaulted to {result.failure_category}"
            )
            return
        details = [
            f"confidence {result.confidence:.2f}" if result.confidence is not None else "",
            f"flaky score {result.flaky_score:.2f}" if result.flaky_score is not None else "",
            f"{len(result.evidence or [])} evidence line(s)",
            "retry suggested" if result.suggest_retry else "",
            f"LLM {seconds:.1f} s",
        ]
        record_activity(
            self.display_name, f"{title}: {result.failure_category} · " + " · ".join(filter(None, details)), ai=True
        )
