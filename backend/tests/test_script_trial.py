"""The trial run of a new script (spec 0025, AC-9 to AC-11, AC-20)."""


import pytest

from backend.models.ai_provenance import AIProvenance
from backend.models.project import Project
from backend.models.requirement import Requirement
from backend.models.scenario import Scenario
from backend.models.test_case import EvaluationStatus, ScriptValidationStatus, TestCase
from backend.repository.project_repository import JSONProjectRepository
from backend.services.agent_activity import activity_sink
from backend.services.playwright_runner import PlaywrightRunner, PlaywrightRunResult, _tests_started
from backend.services.script_repair_service import RepairProposal, ScriptRepairService
from backend.services.script_trial_service import GenerationStart, ScriptTrialService, save_generated

SCRIPT = """import { test, expect } from '@playwright/test';
test('Login', async ({ page }) => {
  await page.goto('https://app.example.test/');
  await page.locator('#login').click();
  await expect(page.locator('h1')).toBeVisible();
});
"""
REPAIRED = SCRIPT.replace("#login", "#sign-in")

PASS = PlaywrightRunResult(status="passed", tests_run=1)
FAIL = PlaywrightRunResult(status="failed", tests_run=1, error_message="Timeout waiting for #login with hunter2secret")


class _Runner:
    def __init__(self, *results, root=None, during=None):
        self.results = list(results)
        self.calls = []
        self.root = root
        self.during = during

    def run(self, script, run_id, **kwargs):
        self.calls.append({"script": script, "run_id": run_id, **kwargs})
        if self.root:
            (self.root / run_id).mkdir(parents=True)
        if self.during:
            self.during()
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


class _Repair:
    def __init__(self, proposal):
        self.proposal = proposal
        self.calls = []

    def propose(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        return self.proposal


class _World:
    def __init__(self, tmp_path, safe=True, **case):
        self.root = tmp_path / "artifacts"
        self.repo = JSONProjectRepository(tmp_path / "store.json")
        self.requirement = Requirement(title="Login", description="Log in")
        scenario = Scenario(requirement_id=self.requirement.id, scenario_name="Login", description="Log in")
        self.project = Project(
            name="Shop", target_url="https://app.example.test/", is_safe_test_environment=safe,
            requirements=[self.requirement.id],
        )
        stored = TestCase(
            scenario_id=scenario.id, title="Login", steps=["Log in"], expected_result="The heading is shown",
            **{"evaluation_status": EvaluationStatus.APPROVED, "reviewer": "Ann", **case},
        )
        raw = self.repo._read_raw()
        raw["projects"].append(self.project.model_dump(mode="json"))
        raw["requirements"][str(self.requirement.id)] = self.requirement.model_dump(mode="json")
        raw["scenarios"][str(scenario.id)] = scenario.model_dump(mode="json")
        raw["test_cases"][str(stored.id)] = stored.model_dump(mode="json")
        self.repo._write_raw(raw)
        self.case = self.repo.get_test_case(stored.id)
        self.started = GenerationStart.of(self.case)
        self.case.playwright_script = SCRIPT
        self.activity = []

    def edit(self, **changes):
        """A person changes the stored test case."""
        stored = self.repo.get_test_case(self.case.id)
        for key, value in changes.items():
            setattr(stored, key, value)
        self.repo.save_test_cases([stored])

    def check(self, runner, repair=None, **kwargs):
        service = ScriptTrialService(
            self.repo, runner=runner, repair=repair, artifacts_root=self.root, enabled=True,
            compiler=kwargs.pop("compiler", lambda script: []),
        )
        with activity_sink(lambda agent, message, ai: self.activity.append(message)):
            service.check(self.project, self.requirement, self.case, self.started)
            return save_generated(self.repo, self.case, self.started)

    def stored(self):
        return self.repo.get_test_case(self.case.id)


def _status(case):
    return case.script_validation_status, case.script_validation_attempts


def test_a_passing_trial_is_saved_as_validated_and_leaves_nothing_behind(tmp_path):
    world = _World(tmp_path)
    runner = _Runner(PASS, root=world.root)

    world.check(runner)

    assert _status(world.stored()) == (ScriptValidationStatus.VALIDATED, 1)
    assert world.stored().script_validation_completed_at is not None
    assert world.stored().playwright_script == SCRIPT
    assert runner.calls[0]["target_url"] == "https://app.example.test/"
    assert runner.calls[0]["grep"] is None
    # Its own run id, deleted afterwards, and no execution record.
    assert str(world.case.id) not in runner.calls[0]["run_id"]
    assert list(world.root.iterdir()) == []
    assert world.repo._read_raw()["execution_results"] == {}


def test_a_data_driven_script_runs_its_first_dataset_only(tmp_path):
    world = _World(tmp_path)
    dataset = f"TD-{world.case.id.hex[:8].upper()}"
    world.case.playwright_script = SCRIPT + f"// {dataset}-01 {dataset}-02"
    runner = _Runner(PASS)

    world.check(runner)

    assert runner.calls[0]["grep"] == f"{dataset}-01"


def test_a_failed_trial_is_repaired_once_and_tried_again(tmp_path):
    world = _World(tmp_path)
    label = AIProvenance(model="fake", prompts=["p@1"])
    repair = _Repair(RepairProposal(script=REPAIRED, provenance=label))

    world.check(_Runner(FAIL, PASS), repair)

    assert _status(world.stored()) == (ScriptValidationStatus.VALIDATED, 2)
    assert world.stored().playwright_script == REPAIRED
    assert world.stored().ai_provenance["script"].model == "fake"
    assert len(repair.calls) == 1
    feedback = repair.calls[0][0][7]
    assert "<<<UNTRUSTED_RUN_DATA>>>" in feedback and "Timeout waiting for #login" in feedback


def test_a_second_failure_keeps_the_first_script_and_its_redacted_reason(tmp_path):
    world = _World(tmp_path, test_data={"password": "hunter2secret"})

    world.check(_Runner(FAIL, FAIL), _Repair(RepairProposal(script=REPAIRED)))

    stored = world.stored()
    assert _status(stored) == (ScriptValidationStatus.FAILED, 2)
    assert stored.playwright_script == SCRIPT
    assert "Timeout waiting for #login" in stored.script_validation_diagnostic
    assert "hunter2secret" not in stored.script_validation_diagnostic


def test_a_repair_that_fails_a_gate_is_not_tried(tmp_path):
    world = _World(tmp_path)
    runner = _Runner(FAIL)

    world.check(runner, _Repair(RepairProposal(script=REPAIRED, issues=["fewer assertions"])))

    assert len(runner.calls) == 1
    assert _status(world.stored()) == (ScriptValidationStatus.FAILED, 1)
    assert world.stored().playwright_script == SCRIPT


def test_a_repair_that_drops_an_assertion_is_rejected_by_the_real_gates(tmp_path):
    """AC-10: the gates of spec 0011 hold for a trial's repair too."""
    world = _World(tmp_path)
    weaker = REPAIRED.replace("  await expect(page.locator('h1')).toBeVisible();\n", "")

    class Agent:
        def run(self, state):
            state.generated_test_cases[0].playwright_script = weaker
            return state

    repair = ScriptRepairService(
        project_repo=world.repo, agent_factory=Agent, validator=lambda script, dom, expected: [],
    )
    runner = _Runner(FAIL)

    world.check(runner, repair)

    assert len(runner.calls) == 1
    assert _status(world.stored()) == (ScriptValidationStatus.FAILED, 1)
    assert world.stored().playwright_script == SCRIPT


@pytest.mark.parametrize("result, reason", [
    (RuntimeError("npx not found"), "could not start"),
    (PlaywrightRunResult(status="failed", tests_run=1, error_message="browserType.launch: Executable doesn't exist at C:/x"), "could not start its browser"),
    (PlaywrightRunResult(status="failed", tests_run=1, error_message="page.goto: net::ERR_NAME_NOT_RESOLVED"), "could not reach"),
    (PlaywrightRunResult(status="skipped"), "skipped every test"),
    (PlaywrightRunResult(status="error", error_message="Playwright did not produce report.json"), "did not start any test"),
    (PlaywrightRunResult(status="error", error_message="refused", blocked=True), "safety check"),
])
def test_a_trial_that_could_not_run_is_unverified_and_spends_no_repair(tmp_path, result, reason):
    world = _World(tmp_path)
    repair = _Repair(RepairProposal(script=REPAIRED))

    world.check(_Runner(result), repair)

    assert _status(world.stored()) == (ScriptValidationStatus.UNVERIFIED, 0)
    assert reason in world.stored().script_validation_diagnostic
    assert world.stored().playwright_script == SCRIPT
    assert repair.calls == []


def test_a_script_that_does_not_load_is_repaired(tmp_path):
    world = _World(tmp_path)
    broken = PlaywrightRunResult(status="error", error_message="SyntaxError: Unexpected token (3:1)")
    repair = _Repair(RepairProposal(note="no change"))
    world.check(_Runner(broken), repair)
    assert len(repair.calls) == 1
    assert world.stored().script_validation_status == ScriptValidationStatus.FAILED

    # TypeScript names the error when Playwright's message does not.
    silent = PlaywrightRunResult(status="error", error_message="Playwright did not produce report.json")
    other = _World(tmp_path / "other")
    other.check(_Runner(silent), repair, compiler=lambda script: ["TypeScript: TS1005"])
    assert other.stored().script_validation_status == ScriptValidationStatus.FAILED


@pytest.mark.parametrize("options, reason", [
    ({"safe": False}, "not marked as a safe test environment"),
    ({"evaluation_status": EvaluationStatus.NEEDS_REVIEW}, "not approved"),
])
def test_no_trial_without_a_safe_project_and_an_approval(tmp_path, options, reason):
    world = _World(tmp_path, **options)
    runner = _Runner()

    world.check(runner)

    assert runner.calls == []
    assert _status(world.stored()) == (ScriptValidationStatus.UNVERIFIED, 0)
    assert reason in world.stored().script_validation_diagnostic


def test_trials_can_be_turned_off(tmp_path):
    world = _World(tmp_path)
    runner = _Runner()
    service = ScriptTrialService(world.repo, runner=runner, enabled=False)

    service.check(world.project, world.requirement, world.case, world.started)

    assert runner.calls == []
    assert world.case.script_validation_status == ScriptValidationStatus.UNVERIFIED
    assert world.case.script_validation_diagnostic is None


def test_an_approval_withdrawn_during_the_trial_stays_withdrawn(tmp_path):
    world = _World(tmp_path)
    runner = _Runner(
        FAIL, during=lambda: world.edit(evaluation_status=EvaluationStatus.NEEDS_REVIEW, reviewer=None)
    )
    repair = _Repair(RepairProposal(script=REPAIRED))

    world.check(runner, repair)

    stored = world.stored()
    assert stored.evaluation_status == EvaluationStatus.NEEDS_REVIEW and stored.reviewer is None
    assert stored.script_validation_status == ScriptValidationStatus.UNVERIFIED
    assert repair.calls == []


@pytest.mark.parametrize("change", [
    {"playwright_script": "// mine"}, {"steps": ["Log in twice"]},
    {"test_data": {"user": "bob"}}, {"expected_result": "Something else"},
])
def test_a_test_case_edited_during_the_trial_keeps_the_edit(tmp_path, change):
    world = _World(tmp_path)

    returned = world.check(_Runner(PASS, during=lambda: world.edit(**change)))

    stored = world.stored()
    for key, value in change.items():
        assert getattr(stored, key) == value
    assert stored.playwright_script == change.get("playwright_script")
    assert returned.playwright_script == stored.playwright_script
    assert any("your version is kept" in message for message in world.activity)


# ---------------------------------------------------------- runner


def test_the_runner_counts_the_tests_that_ran():
    def spec(status):
        return {"title": status, "tests": [{"results": [{"status": status, "duration": 1}]}]}

    parse = PlaywrightRunner()._parse_report
    ran = parse({"suites": [{"specs": [spec("timedOut"), spec("skipped")]}]}, [])
    assert (ran.status, ran.tests_run) == ("error", 1)
    assert parse({"suites": [], "errors": [{"message": "SyntaxError"}]}, []).tests_run == 0
    assert _tests_started(["", "Running 1 test using 1 worker"]) == 1
    assert _tests_started(["Error: no tests found"]) == 0


def test_the_runner_passes_grep_only_when_asked(monkeypatch, tmp_path):
    from backend.services import playwright_runner as module

    commands = []

    class Process:
        pid = 0
        stdout = __import__("io").StringIO("")

        def poll(self):
            return 0

    monkeypatch.setattr(module, "ARTIFACTS_ROOT", tmp_path)
    monkeypatch.setattr(module.shutil, "which", lambda name: "npx")
    monkeypatch.setattr(module.subprocess, "Popen", lambda args, **kwargs: commands.append(args) or Process())
    runner = PlaywrightRunner(trusted_script=True)

    runner.run(SCRIPT, run_id="a")
    runner.run(SCRIPT, run_id="b", grep="TD-1-01")

    assert "--grep" not in commands[0]
    assert commands[1][-2:] == ["--grep", "TD-1-01"]


def test_a_refined_script_is_tried_once_and_the_case_keeps_its_own_script(tmp_path):
    """Spec 0028, AC-8a: `passes` runs the candidate, never repairs, sets no field."""
    world = _World(tmp_path)
    runner = _Runner(PASS, FAIL, root=world.root)
    service = ScriptTrialService(world.repo, runner=runner, artifacts_root=world.root, enabled=True)
    status = _status(world.case)

    assert service.passes(world.project, world.case, REPAIRED, world.started) is True
    assert service.passes(world.project, world.case, REPAIRED, world.started) is False
    assert [call["script"] for call in runner.calls] == [REPAIRED, REPAIRED]
    assert world.case.playwright_script == SCRIPT and _status(world.case) == status
    assert not any(world.root.iterdir())


def test_a_refined_script_is_never_tried_when_the_trial_may_not_run(tmp_path):
    world = _World(tmp_path, safe=False)
    runner = _Runner()
    service = ScriptTrialService(world.repo, runner=runner, artifacts_root=world.root, enabled=True)
    assert service.passes(world.project, world.case, REPAIRED, world.started) is False

    world = _World(tmp_path / "off")
    assert ScriptTrialService(world.repo, runner=runner, enabled=False).passes(
        world.project, world.case, REPAIRED, world.started) is False
    assert runner.calls == []
