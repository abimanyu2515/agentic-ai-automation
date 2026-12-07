"""Where an unsafe script is stopped (spec 0014, AC-5 to AC-9)."""

import shutil
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from backend.models.batch_context import BatchContext, QueueItem
from backend.models.execution_result import ExecutionResult, ExecutionStatus
from backend.services import playwright_runner, playwright_script_validation, script_safety
from backend.services.batch_queue_manager import BatchQueueManager
from backend.services.log_analysis_service import LogAnalysisService
from backend.services.playwright_runner import PlaywrightRunner
from backend.services.project_service import ProjectService
from backend.services.script_safety import BLOCKED_SCRIPT, ScriptSafetyUnavailable, UnsafeScriptError
from backend.services.workflow_service import WorkflowService
from backend.services.workspace_paths import FRONTEND_ROOT

pytestmark = pytest.mark.skipif(
    shutil.which("node") is None
    or not (FRONTEND_ROOT / "node_modules" / "typescript").exists(),
    reason="the Playwright workspace is not installed",
)

SAFE = """import { test, expect } from '@playwright/test';
test('a', async ({ page }) => { await page.goto('/'); await expect(page).toHaveURL(/x/); });
"""
# "auth" and "network" in the reason would make RecoveryManager retry it.
UNSAFE = SAFE + "require('network-auth');\n"


class _Started(Exception):
    pass


@pytest.fixture
def runner_started(monkeypatch, tmp_path):
    """Every Playwright start, without starting one."""
    starts = []
    monkeypatch.setattr(playwright_runner, "ARTIFACTS_ROOT", tmp_path)

    def popen(args, **kwargs):
        starts.append(args)
        raise _Started

    monkeypatch.setattr(playwright_runner.subprocess, "Popen", popen)
    return starts


def _run(runner, script, **kwargs):
    try:
        return runner.run(script, "run-1", **kwargs)
    except _Started:
        return None


@pytest.fixture(autouse=True)
def _keep_subprocess_run(monkeypatch):
    """subprocess.run() uses Popen, so checks made while Popen is replaced come from the cache."""
    script_safety.check_script.cache_clear()
    for script in (SAFE, UNSAFE):
        script_safety.check_script(script)


def test_the_runner_never_starts_an_unsafe_script(runner_started, tmp_path):
    (tmp_path / "run-1").mkdir()
    (tmp_path / "run-1" / "a11y.json").write_text("{}", encoding="utf-8")
    log = []
    result = _run(PlaywrightRunner(), UNSAFE, on_log=log.append)
    assert runner_started == []
    assert (result.status, result.blocked) == ("error", True)
    assert "line 3" in result.error_message and log == [result.error_message]
    assert not (tmp_path / "run-1" / "a11y.json").exists(), "an earlier run's results must not be read again"


def test_the_runner_starts_a_safe_script(runner_started):
    _run(PlaywrightRunner(), SAFE)
    assert len(runner_started) == 1


def test_the_runner_does_not_run_a_script_it_cannot_check(runner_started, monkeypatch):
    def unavailable(script):
        raise ScriptSafetyUnavailable("no Node")

    monkeypatch.setattr(playwright_runner, "check_script", unavailable)
    result = _run(PlaywrightRunner(), SAFE)
    assert runner_started == [] and result.blocked and "no Node" in result.error_message


def test_only_a_trusted_runner_skips_the_check(runner_started):
    from backend.services.accessibility_scan_service import AccessibilityScanService
    from backend.services.visual_scan_service import VisualScanService

    _run(PlaywrightRunner(trusted_script=True), UNSAFE)
    assert len(runner_started) == 1
    assert PlaywrightRunner().trusted_script is False
    config = SimpleNamespace(page_budget_ms=1000)
    for service in (AccessibilityScanService, VisualScanService):
        assert service._runner(SimpleNamespace(_runner_factory=None, config=config)).trusted_script is True


def test_a_blocked_run_is_not_retried(runner_started, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    runner = PlaywrightRunner()
    calls = []
    original = runner.run
    runner.run = lambda *args, **kwargs: (calls.append(1), original(*args, **kwargs))[1]
    context = BatchContext(batch_id="B1", project_id=uuid4(), queue=[
        QueueItem(task_id="T1", testcase_id=uuid4(), required_state="LOGIN", playwright_script=UNSAFE),
    ])
    BatchQueueManager(runner=runner).run_batch(context)
    item = context.queue[0]
    assert len(calls) == 1 and runner_started == []
    assert (item.status, item.script_blocked, context.failed) == ("error", True, 1)


def test_a_blocked_run_is_not_sent_to_the_llm():
    class _NoLLM:
        def structured_generate(self, **kwargs):
            raise AssertionError("the LLM was called")

    result = ExecutionResult(
        test_case_id=uuid4(), status=ExecutionStatus.ERROR, error_message="Unsafe script blocked: line 3",
        failure_category=BLOCKED_SCRIPT,
    )
    LogAnalysisService(llm_service=_NoLLM(), repo=object()).analyze(uuid4(), result)
    assert result.failure_category == BLOCKED_SCRIPT
    assert result.root_cause_summary == "Unsafe script blocked: line 3"
    assert result.suggest_retry is False


def test_the_execution_agent_marks_a_blocked_result(runner_started, monkeypatch, tmp_path):
    from backend.agents.execution_agent import ExecutionAgent
    from backend.models.requirement import Requirement
    from backend.models.state import WorkflowState
    from backend.models.test_case import EvaluationStatus, TestCase
    from backend.services.script_repair_service import find_repair_targets

    monkeypatch.chdir(tmp_path)
    case = TestCase(
        scenario_id=uuid4(), title="t", steps=["s"], expected_result="r", priority="medium",
        playwright_script=UNSAFE, evaluation_status=EvaluationStatus.APPROVED,
    )
    state = WorkflowState(
        requirement=Requirement(title="r", description="d"), generated_test_cases=[case],
        human_approved_test_case_ids=[case.id],
    )
    ExecutionAgent().run(state)
    result = state.execution_results[0]
    assert (result.status, result.failure_category) == (ExecutionStatus.ERROR, BLOCKED_SCRIPT)
    assert find_repair_targets(state) == []


def test_generation_and_repair_checks_report_violations(monkeypatch):
    monkeypatch.setattr(playwright_script_validation, "_compile_typescript", lambda script: [])
    assert "[blocked-global]" in WorkflowService._script_issues(UNSAFE, None)[0]
    assert not any("Unsafe" in issue for issue in WorkflowService._script_issues(SAFE, None))
    assert "Unsafe" in playwright_script_validation.validate_playwright_script(UNSAFE, {"pages": []})[0]
    assert "Unsafe" in playwright_script_validation.validate_repaired_script(UNSAFE, SAFE, {"pages": []})[0]


class _Repo:
    def __init__(self):
        self.case = SimpleNamespace(id=uuid4(), playwright_script="old", evaluation_status="pending")
        self.saves = 0

    def get_test_case(self, test_case_id):
        return self.case

    def update_test_case(self, case):
        self.saves += 1
        return case


def _project_service(repo):
    return type("_Service", (ProjectService,), {"repo": repo})()


def test_an_unsafe_manual_edit_is_not_saved():
    repo = _Repo()
    with pytest.raises(UnsafeScriptError, match="line 3"):
        _project_service(repo).update_test_case_script(uuid4(), UNSAFE)
    assert (repo.saves, repo.case.playwright_script) == (0, "old")


@pytest.mark.parametrize("script", [
    SAFE,
    "from selenium import webdriver\nimport os\n",
    "Feature: Login\n  Scenario: ok\n",
])
def test_safe_and_never_run_scripts_are_saved(script):
    repo = _Repo()
    _project_service(repo).update_test_case_script(uuid4(), script)
    assert (repo.saves, repo.case.playwright_script) == (1, script)


def test_the_api_answers_422_with_the_reason():
    import asyncio
    import json

    from backend.main import app

    handler = app.exception_handlers[UnsafeScriptError]
    response = asyncio.run(handler(None, UnsafeScriptError(script_safety.check_script(UNSAFE))))
    assert response.status_code == 422 and "line 3" in json.loads(response.body)["detail"]
