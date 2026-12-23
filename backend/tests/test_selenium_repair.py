"""Self healing repairs Selenium scripts in their own language (spec 0029 amendment to AC-7)."""

import json
from uuid import uuid4

import pytest

from backend.agents.playwright_agent import PlaywrightAgent
from backend.models.execution_result import ExecutionResult, ExecutionStatus
from backend.models.state import WorkflowState
from backend.models.test_case import TestCase
from backend.repository.script_heal_store import InMemoryScriptHealStore
from backend.services import selenium_repair_checks
from backend.services.playwright_runner import PlaywrightRunResult
from backend.services.script_repair_service import AUTOMATION_ISSUE, is_repair_candidate, script_kind
from backend.tests.test_script_repair import FakeAgent, _case, _repair, _run
from backend.tests.test_self_healing import (  # noqa: F401  (fixtures)
    CANCEL,
    ORIGINAL,
    URL,
    artifacts,
    objrepo,
    project,
    repo,
)

PY_OLD = '''import os
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC


def test_login(driver):
    driver.get(os.environ.get("TARGET_URL", ""))
    driver.find_element(By.ID, "login").click()
    WebDriverWait(driver, 15).until(EC.visibility_of_element_located((By.ID, "dashboard")))
    assert "inventory" in driver.current_url
'''
# Handles the new confirm dialog and keeps the assertion.
PY_NEW = PY_OLD.replace(
    '    driver.find_element(By.ID, "login").click()\n',
    '    driver.find_element(By.ID, "login").click()\n    driver.find_element(By.ID, "confirm").click()  # confirmDialog\n',
)

SCRIPTS = {
    "python": PY_OLD,
    "javascript": "const { By } = require('selenium-webdriver');\nconst assert = require('assert');\n"
                  "describe('x', function () { it('y', async function () { assert.ok(true); }); });\n",
    "java": "import harness.SeleniumHarness;\nimport org.openqa.selenium.WebDriver;\npublic class LoginTest {}\n",
    "csharp": "using Harness;\nusing OpenQA.Selenium;\npublic class LoginTests : SeleniumTest {}\n",
}


class SeleniumFlowRunner:
    """A Selenium run that passes only when the script handles the confirm dialog.

    Like the harness, a failure leaves `failure-page.json` and never `harvest.json`.
    """

    def __init__(self, artifacts, always_fail=False):
        self.artifacts = artifacts
        self.always_fail = always_fail
        self.scripts = []

    def run(self, script, run_id, **kwargs):
        self.scripts.append(script)
        if "confirmDialog" in script and not self.always_fail:
            return PlaywrightRunResult(status="passed", duration_seconds=1.0)
        run_dir = self.artifacts / str(run_id)
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / "failure-page.json").write_text(
            json.dumps([{"url": URL, "elements": [ORIGINAL, CANCEL]}]), encoding="utf-8",
        )
        return PlaywrightRunResult(
            status="failed", duration_seconds=1.0, error_message="TimeoutException: a Confirm dialog was open",
        )


# ------------------------------------------------------------------ who is repaired


@pytest.mark.parametrize("language", ["python", "javascript", "java", "csharp"])
def test_an_automation_issue_in_every_selenium_language_is_a_repair_candidate(language):
    case = TestCase(scenario_id=uuid4(), title="t", steps=["s"], expected_result="e",
                    playwright_script=SCRIPTS[language], automation_framework="Selenium")
    result = ExecutionResult(test_case_id=case.id, status=ExecutionStatus.FAILED,
                             failure_category=AUTOMATION_ISSUE, confidence=0.9)
    state = WorkflowState(healing_enabled=True, generated_test_cases=[case], execution_results=[result])

    assert script_kind(SCRIPTS[language]) == language
    assert is_repair_candidate(state, result, case)
    product_bug = result.model_copy(update={"failure_category": "Product Bug"})
    assert not is_repair_candidate(state, product_bug, case)


def test_a_cucumber_script_is_never_repaired():
    gherkin = "Feature: Login\n  Scenario: ok\n    Given a user\n"
    case = TestCase(scenario_id=uuid4(), title="t", steps=["s"], expected_result="e", playwright_script=gherkin)
    result = ExecutionResult(test_case_id=case.id, status=ExecutionStatus.FAILED,
                             failure_category=AUTOMATION_ISSUE, confidence=0.9)
    state = WorkflowState(healing_enabled=True, generated_test_cases=[case], execution_results=[result])

    assert script_kind(gherkin) is None and not is_repair_candidate(state, result, case)


# ------------------------------------------------------------------ the flow


def test_a_selenium_python_script_is_repaired_rerun_and_passes(repo, project, objrepo, artifacts):
    agent, store = FakeAgent(PY_NEW), InMemoryScriptHealStore()
    requirement, case = _case(repo, project, script=PY_OLD)
    runner = SeleniumFlowRunner(artifacts)

    final, _, _ = _run(repo, project, objrepo, artifacts, runner, _repair(repo, artifacts, objrepo, agent, store),
                       case=case, requirement=requirement)

    first, rerun = final.execution_results
    assert first.status == ExecutionStatus.FAILED and rerun.status == ExecutionStatus.PASSED
    [heal] = store.list_for_test_case(case.id)
    assert heal.status == "applied" and heal.old_script == PY_OLD and heal.new_script == PY_NEW
    assert repo.get_test_case(case.id).playwright_script == PY_NEW
    # The repair saw the page at the failure, from failure-page.json.
    pages = agent.seen[0].dom_context["pages"]
    assert pages and {e.get("name") for e in pages[0]["elements"]} >= {"Login", "Cancel"}
    assert not (artifacts / str(case.id) / "harvest.json").exists()


def test_a_failed_selenium_rerun_restores_the_script(repo, project, objrepo, artifacts):
    store = InMemoryScriptHealStore()
    requirement, case = _case(repo, project, script=PY_OLD)

    final, _, _ = _run(repo, project, objrepo, artifacts, SeleniumFlowRunner(artifacts, always_fail=True),
                       _repair(repo, artifacts, objrepo, FakeAgent(PY_NEW), store), case=case, requirement=requirement)

    assert final.script_heal_results[0]["verified"] == "failed"
    assert repo.get_test_case(case.id).playwright_script == PY_OLD
    assert store.list_for_test_case(case.id)[0].status == "suggested"


@pytest.mark.parametrize("bad, reason", [
    (PY_OLD.replace('    assert "inventory" in driver.current_url\n', ""), "fewer assertions"),
    (PY_NEW.replace('    assert "inventory"', '    assert True\n    assert "inventory"'), "asserts a constant"),
    (PY_NEW.replace("import os\n", "import os\nimport subprocess\n"), "Unsafe script"),
    (PY_NEW.replace("def test_login(driver):", "@pytest.mark.skip\ndef test_login(driver):").replace(
        "import os\n", "import os\nimport pytest\n"), "skips a test"),
])
def test_a_selenium_fix_that_checks_less_or_breaks_the_rules_is_only_suggested(
    repo, project, objrepo, artifacts, bad, reason,
):
    store = InMemoryScriptHealStore()
    requirement, case = _case(repo, project, script=PY_OLD)

    final, _, _ = _run(repo, project, objrepo, artifacts, SeleniumFlowRunner(artifacts),
                       _repair(repo, artifacts, objrepo, FakeAgent(bad), store), case=case, requirement=requirement)

    assert len(final.execution_results) == 1  # never applied, so no rerun
    [heal] = store.list_for_test_case(case.id)
    assert heal.status == "suggested" and reason in heal.reason
    assert repo.get_test_case(case.id).playwright_script == PY_OLD


def test_an_unavailable_selenium_safety_check_saves_nothing(repo, project, objrepo, artifacts, monkeypatch):
    from backend.services import selenium_safety
    from backend.services.script_safety import ScriptSafetyUnavailable

    def unavailable(script, language):
        raise ScriptSafetyUnavailable("no checker")

    monkeypatch.setattr(selenium_safety, "check", unavailable)
    store = InMemoryScriptHealStore()
    requirement, case = _case(repo, project, script=PY_OLD)

    final, _, _ = _run(repo, project, objrepo, artifacts, SeleniumFlowRunner(artifacts),
                       _repair(repo, artifacts, objrepo, FakeAgent(PY_NEW), store), case=case, requirement=requirement)

    assert store.list_heals(project.id) == [] and final.script_heal_results == []
    assert "safety check" in (final.healing_note or "")


# ------------------------------------------------------------------ the script writer's repair prompt


class _CapturingLLM:
    def __init__(self, reply):
        self.reply = reply
        self.calls = []

    def generate(self, *, system, user, **kwargs):
        self.calls.append((system, user))
        return self.reply


def _bare_agent():
    agent = PlaywrightAgent.__new__(PlaywrightAgent)
    agent.name = "Script Writer"
    agent.selenium_language = "python"
    agent._object_project = None
    agent.repo = None
    agent.object_repository = None
    agent.feedback = None
    agent.refiner = None
    return agent


@pytest.mark.parametrize("language, credentials", [
    ("python", 'os.environ.get("TARGET_USERNAME")'),
    ("java", 'System.getenv("TARGET_USERNAME")'),
    ("csharp", 'Environment.GetEnvironmentVariable("TARGET_USERNAME")'),
    ("javascript", "process.env.TARGET_USERNAME"),
])
def test_the_repair_prompt_is_written_for_the_scripts_language(language, credentials):
    agent = _bare_agent()
    agent.llm_service = _CapturingLLM(SCRIPTS[language])
    case = TestCase(scenario_id=uuid4(), title="Login", steps=["Log in"], expected_result="Dashboard")
    state = WorkflowState(generated_test_cases=[case], repair_source_script=SCRIPTS[language],
                          repair_feedback="A Confirm dialog opened", dom_context={"pages": []})

    repaired = agent._repair_script(case, "playwright", "https://app.test", state)

    [(system, prompt)] = agent.llm_service.calls
    assert repaired.strip() == SCRIPTS[language].strip()
    assert "Selenium" in system and "Playwright" not in prompt.split("FAILING SCRIPT")[0].split("\n")[0]
    assert credentials in prompt and "A Confirm dialog opened" in prompt
    assert f"selenium_{language}" not in prompt  # the language prompt's text is included, not its name
    assert "The run sets only three variables" in prompt


def test_a_repair_in_the_wrong_language_is_refused():
    agent = _bare_agent()
    agent.llm_service = _CapturingLLM(SCRIPTS["java"])  # asked to repair Python, answers Java
    case = TestCase(scenario_id=uuid4(), title="Login", steps=["Log in"], expected_result="Dashboard")
    state = WorkflowState(generated_test_cases=[case], repair_source_script=PY_OLD)

    with pytest.raises(ValueError, match="not a Selenium Python"):
        agent._repair_script(case, "playwright", "https://app.test", state)


# ------------------------------------------------------------------ checks per language


@pytest.mark.parametrize("language, script, count", [
    ("python", 'def test_a(driver):\n    # assert False\n    assert "assert" in driver.title\n    assert driver.title\n', 2),
    ("javascript", "it('a', async () => { assert.strictEqual(1, 1); expect(x); /* assert.ok(y) */ });", 2),
    ("java", '@Test void a() { assertEquals("x", y); Assertions.assertTrue(z); // assertTrue(q)\n}', 2),
    ("csharp", '[Test] public void A() { Assert.That(x, Is.True); ClassicAssert.AreEqual(1, y); }', 2),
])
def test_assertions_are_counted_in_code_only(language, script, count):
    assert selenium_repair_checks.count_assertions(script, language) == count


@pytest.mark.parametrize("language, old, new, reason", [
    ("javascript", "it('a', async () => { assert.ok(x); });", "it.skip('a', async () => { assert.ok(x); });", "skips"),
    ("java", '@Test void a() { assertEquals("x", y); }', '@Test void a() { try { assertEquals("x", y); } catch (Exception e) {} }', "try/catch"),
    ("csharp", '[Test] public void A() { Assert.That(x, Is.True); }', '[Test, Ignore("later")] public void A() { Assert.That(x, Is.True); }', "skips"),
    ("python", "def test_a(d):\n    assert d\n", "def test_a(d):\n    assert d\n\ndef test_b(d):\n    assert d\n", "number of tests"),
])
def test_weakening_edits_are_found_in_every_language(language, old, new, reason):
    assert any(reason in issue for issue in selenium_repair_checks.edit_issues(old, new, language))
