"""Quality refinement before review (spec 0028): the loop's stop rules, the
artifact adapters, each generator's hook, and reviewer feedback capture and reuse.

The judge and refiner are local fakes. An item's text carries a version
(`v0`, `v1`, ...): the fake refiner writes the next version, and the fake judge
scores each version from a table, so every stop rule can be driven exactly."""

import re
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.agents.scenario_agent import ScenarioAgent, _GeneratedScenarioBatch
from backend.agents.test_case_agent import TestCaseAgent, TestCaseListResponse
from backend.models.quality import ArtifactType, FeedbackDecision, GenerationFeedback, StopReason
from backend.models.requirement import Requirement
from backend.models.scenario import Scenario
from backend.models.state import WorkflowState
from backend.models.test_case import TestCase
from backend.repository.feedback_repository import InMemoryFeedbackRepository, JsonFeedbackRepository
from backend.services.generation_feedback_service import (
    GenerationFeedbackService,
    changed_fields,
    with_reviewer_feedback,
)
from backend.services.llm import LLMServiceError
from backend.services.quality_refinement import (
    BugReportAdapter,
    QualityRefinementService,
    RefinementContext,
    ScriptAdapter,
    TestCaseAdapter,
)
from backend.services.quality_refinement.adapters import _RefinedBugReport, _RefinedTestCase
from backend.services.quality_refinement.engine import _JudgeBatch, _JudgeResult

REQUIREMENT = Requirement(title="Login", description="Users log in with email and password")
_VERSION = re.compile(r"v(\d+)")


def _version(text: str) -> int:
    return int(_VERSION.findall(text)[-1])


class FakeJudge:
    """Scores item n's version from `scores[name][version]`; `fail_on` call numbers raise."""

    def __init__(self, scores: dict[str, list[float]], fail_on=(), drop_numbers=False):
        self.scores, self.fail_on, self.drop_numbers = scores, set(fail_on), drop_numbers
        self.calls = []

    def structured_generate(self, *, user, response_model, **kwargs):
        assert response_model is _JudgeBatch
        self.calls.append(user)
        if len(self.calls) in self.fail_on:
            raise LLMServiceError("judge down")
        blocks = re.split(r"### Item \d+\n", user.split("<items>")[1].split("</items>")[0])[1:]
        results = []
        for number, block in enumerate(blocks, start=1):
            name = re.search(r"Title: (\w+)", block).group(1)
            version = _version(block.split("Test data")[0])
            table = self.scores[name]
            results.append(_JudgeResult(
                item_number=number, score=table[min(version, len(table) - 1)],
                criteria={"coverage": 80}, gaps=[f"gap of {name} v{version}"],
            ))
        if self.drop_numbers:
            results = results[:-1] or results
            results[-1].item_number = 99
        return _JudgeBatch(results=results)


class FakeRefiner:
    """Writes the next version of the test case it is shown."""

    def __init__(self, fail=False, steps=None):
        self.fail, self.steps, self.prompts = fail, steps, []

    def structured_generate(self, *, user, response_model, **kwargs):
        self.prompts.append(user)
        if self.fail:
            raise LLMServiceError("refiner down")
        item = user.split("Current test case")[1].split("Criterion scores")[0]
        name = re.search(r"Title: (\w+)", item).group(1)
        return _RefinedTestCase(
            title=f"{name} v{_version(item.split('Test data')[0]) + 1}",
            steps=self.steps if self.steps is not None else ["Open the login page", "Submit valid details"],
            expected_result="The dashboard shows",
        )


def _case(name: str, scenario_id=None) -> TestCase:
    return TestCase(scenario_id=scenario_id or uuid4(), title=f"{name} v0", steps=["Log in"], expected_result="ok")


def _adapter(cases) -> TestCaseAdapter:
    return TestCaseAdapter(REQUIREMENT, {})


def _service(judge, **settings) -> QualityRefinementService:
    defaults = dict(enabled=True, target_score=95, max_iterations=3, min_gain=1, time_budget_seconds=600)
    return QualityRefinementService(judge, **{**defaults, **settings})


def _run(service, cases, refiner=None, lessons=""):
    return service.optimize(cases, _adapter(cases), refiner or FakeRefiner(), RefinementContext(lessons=lessons))


# ---------------------------------------------------------------- the loop


def test_an_item_reaching_the_target_keeps_the_refined_version_and_its_history():
    case = _case("alpha")
    outcome = _run(_service(FakeJudge({"alpha": [70, 85, 96]})), [case])

    best, report = outcome.items[0], outcome.reports[0]
    assert best.title == "alpha v2" and best.id == case.id and best.scenario_id == case.scenario_id
    assert case.title == "alpha v0"  # the generator's object is never changed in place
    assert (report.initial_score, report.final_score, report.best_iteration) == (70, 96, 2)
    assert [r.score for r in report.rounds] == [70, 85, 96]
    assert report.stopped_reason == StopReason.TARGET_REACHED
    assert report.remaining_gaps == []


def test_a_round_without_gain_stops_and_keeps_the_best_version():
    outcome = _run(_service(FakeJudge({"alpha": [70, 80, 80.5]})), [_case("alpha")])

    report = outcome.reports[0]
    assert outcome.items[0].title == "alpha v1"
    assert report.stopped_reason == StopReason.NO_IMPROVEMENT
    assert [r.accepted for r in report.rounds] == [True, True, False]
    assert report.remaining_gaps == ["gap of alpha v1"]


def test_a_worse_refinement_is_never_kept():
    outcome = _run(_service(FakeJudge({"alpha": [80, 60]})), [_case("alpha")])

    assert outcome.items[0].title == "alpha v0"
    assert outcome.reports[0].final_score == 80 and outcome.reports[0].best_iteration == 0
    assert outcome.provenance[0] is None


def test_the_retry_limit_ends_the_loop():
    outcome = _run(_service(FakeJudge({"alpha": [50, 60, 70, 80, 90]}), max_iterations=2), [_case("alpha")])

    assert outcome.items[0].title == "alpha v2"
    assert outcome.reports[0].stopped_reason == StopReason.MAX_ITERATIONS
    assert len(outcome.reports[0].rounds) == 3


def test_zero_iterations_only_scores():
    judge = FakeJudge({"alpha": [60]})
    refiner = FakeRefiner()
    outcome = _run(_service(judge, max_iterations=0), [_case("alpha")], refiner)

    assert outcome.reports[0].stopped_reason == StopReason.SCORE_ONLY
    assert refiner.prompts == [] and len(judge.calls) == 1


def test_items_at_the_target_are_not_refined_while_the_others_are():
    refiner = FakeRefiner()
    outcome = _run(
        _service(FakeJudge({"alpha": [97], "beta": [70, 96]})), [_case("alpha"), _case("beta")], refiner,
    )

    assert [item.title for item in outcome.items] == ["alpha v0", "beta v1"]
    assert len(refiner.prompts) == 1


def test_an_invalid_refinement_is_rejected():
    outcome = _run(_service(FakeJudge({"alpha": [70, 99]})), [_case("alpha")], FakeRefiner(steps=["  "]))

    assert outcome.items[0].title == "alpha v0"
    assert outcome.reports[0].stopped_reason == StopReason.NO_IMPROVEMENT


def test_a_failed_refine_call_keeps_the_original():
    outcome = _run(_service(FakeJudge({"alpha": [70, 99]})), [_case("alpha")], FakeRefiner(fail=True))

    assert outcome.items[0].title == "alpha v0"
    assert outcome.reports[0].stopped_reason == StopReason.ERROR


def test_a_failed_rescore_keeps_the_best_version_so_far():
    outcome = _run(_service(FakeJudge({"alpha": [70, 80, 99]}, fail_on={3})), [_case("alpha")])

    assert outcome.items[0].title == "alpha v1"
    assert outcome.reports[0].stopped_reason == StopReason.ERROR


def test_a_failed_first_judge_call_keeps_everything_as_generated_without_a_report():
    cases = [_case("alpha")]
    outcome = _run(_service(FakeJudge({"alpha": [70]}, fail_on={1})), cases)

    assert outcome.items == cases and outcome.reports == [None]


def test_a_judge_answer_with_the_wrong_numbers_counts_as_a_failure():
    outcome = _run(_service(FakeJudge({"alpha": [70], "beta": [70]}, drop_numbers=True)), [_case("alpha"), _case("beta")])

    assert outcome.reports == [None, None]


def test_the_time_budget_stops_refinement():
    ticks = iter([0, 1000])
    service = _service(FakeJudge({"alpha": [70, 99]}), time_budget_seconds=10, clock=lambda: next(ticks))
    outcome = _run(service, [_case("alpha")])

    assert outcome.items[0].title == "alpha v0"
    assert outcome.reports[0].stopped_reason == StopReason.TIME_BUDGET


def test_turned_off_it_makes_no_call_and_changes_nothing():
    judge = FakeJudge({"alpha": [10]})
    cases = [_case("alpha")]
    outcome = _run(_service(judge, enabled=False), cases)

    assert outcome.items == cases and outcome.reports == [None] and judge.calls == []


def test_lessons_reach_the_refiner_but_not_the_judge():
    judge, refiner = FakeJudge({"alpha": [70, 99]}), FakeRefiner()
    _run(_service(judge), [_case("alpha")], refiner, lessons="- Rejected: reason: \"name the error text\"")

    assert "name the error text" in refiner.prompts[0]
    assert all("name the error text" not in call for call in judge.calls)


def test_the_summary_line_has_counts_and_scores_only():
    outcome = _run(_service(FakeJudge({"alpha": [70, 96], "beta": [97]})), [_case("alpha"), _case("beta")])

    summary = outcome.summary("test case")
    assert summary.startswith("Quality check of 2 test case(s): avg 84 → 96 · 1 refined")
    assert "alpha" not in summary


def test_the_artifact_switch_turns_one_kind_off(monkeypatch):
    from backend.config.settings import RefinementConfig, get_settings

    config = RefinementConfig()
    config.artifacts.test_cases = False
    monkeypatch.setattr(get_settings(), "refinement", config)

    class SwitchedOn(QualityRefinementService):
        enabled = property(lambda self: True)  # as settings would say, with no explicit switch

    assert SwitchedOn(FakeJudge({"alpha": [10]})).enabled_for(_adapter([])) is False
    config.artifacts.test_cases = True
    assert SwitchedOn(FakeJudge({"alpha": [10]})).enabled_for(_adapter([])) is True


# ---------------------------------------------------------------- adapters


def test_the_script_adapter_rejects_a_version_that_drops_a_marker_or_env_value():
    original = (
        "import { test } from '@playwright/test';\n"
        "test('x', async ({ page }) => { await page.fill('#u', process.env.TARGET_USERNAME);"
        " await page.fill('#q', '__TEST_DATA_01__'); });"
    )
    adapter = ScriptAdapter(SimpleNamespace(title="t", preconditions=[], steps=["s"], expected_result="e"),
                            "playwright", safety_issues=lambda script: [])

    assert adapter.is_valid(original, original + "\n// clearer")
    assert not adapter.is_valid(original, original.replace("__TEST_DATA_01__", "alice"))
    assert not adapter.is_valid(original, original.replace("process.env.TARGET_USERNAME", "'alice'"))


def test_the_script_adapter_rejects_an_unsafe_version_and_strips_fences():
    adapter = ScriptAdapter(
        SimpleNamespace(title="t", preconditions=[], steps=["s"], expected_result="e"), "playwright",
        safety_issues=lambda script: ["Unsafe script, child_process"] if "child_process" in script else [],
    )
    assert adapter.apply("old", "```ts\ntest('x', () => {})\n```") == "test('x', () => {})"
    assert not adapter.is_valid("test()", "require('child_process'); test()")


def test_the_bug_report_adapter_keeps_known_severity_and_priority_values():
    adapter = BugReportAdapter("facts")
    draft = {"title": "t", "summary": "s", "steps_to_reproduce": ["a"], "expected_result": "e",
             "actual_result": "a", "severity": "major", "priority": "medium"}
    refined = adapter.apply(draft, _RefinedBugReport(
        title="Refund skips the PIN check", summary="s", steps_to_reproduce=["Open", "Refund"],
        expected_result="PIN dialog", actual_result="Refund done", severity="blocker", priority="High",
    ))
    assert refined["severity"] == "major" and refined["priority"] == "high"
    assert refined["title"] == "Refund skips the PIN check" and draft["title"] == "t"


# ---------------------------------------------------------------- generators


class _Recorder:
    """A refiner stand in: records what it was given and marks every item refined."""

    def __init__(self, report):
        self.report, self.calls = report, []

    def optimize(self, items, adapter, refine_llm, context=None):
        from backend.models.ai_provenance import AIProvenance
        from backend.services.quality_refinement import RefinementOutcome

        self.calls.append((adapter.noun, len(items), context))
        refined = [item.model_copy(update={adapter_field(adapter): "refined"}) for item in items]
        return RefinementOutcome(
            refined, [self.report] * len(items), [AIProvenance(model="judge-model", role="analysis")] * len(items),
        )


def adapter_field(adapter) -> str:
    return {"scenario": "description", "test case": "expected_result"}[adapter.noun]


def _report():
    from backend.models.quality import QualityReport

    return QualityReport(initial_score=70, final_score=96, target_score=95, best_iteration=1,
                         stopped_reason=StopReason.TARGET_REACHED)


def test_the_scenario_agent_keeps_the_refined_scenarios_with_their_report(stub_llm_service):
    recorder = _Recorder(_report())
    agent = ScenarioAgent(llm_service=stub_llm_service, refiner=recorder,
                          feedback=GenerationFeedbackService(InMemoryFeedbackRepository()))
    state = agent.run(WorkflowState(requirement=REQUIREMENT))

    assert state.generated_scenarios
    assert all(s.description == "refined" and s.quality_report.final_score == 96 for s in state.generated_scenarios)
    assert all(s.ai_provenance["content"].model == "judge-model" for s in state.generated_scenarios)
    assert recorder.calls[0][:2] == ("scenario", len(state.generated_scenarios))


def test_the_test_case_agent_refines_every_parallel_batch(stub_llm_service):
    recorder = _Recorder(_report())
    scenarios = [
        Scenario(requirement_id=REQUIREMENT.id, scenario_name=f"S{n}", description="d", path_type="happy_path")
        for n in range(3)
    ]
    batch = TestCaseListResponse.model_validate({"test_cases": [
        {"scenario_number": n, "title": f"T{n}", "steps": ["a"], "expected_result": "b"} for n in (1, 2, 3)
    ]})
    llm = SimpleNamespace(structured_generate=lambda **kwargs: batch)
    agent = TestCaseAgent(llm_service=llm, refiner=recorder,
                          feedback=GenerationFeedbackService(InMemoryFeedbackRepository()))
    state = agent.run(WorkflowState(requirement=REQUIREMENT, generated_scenarios=scenarios))

    assert len(state.generated_test_cases) == 3
    assert all(tc.expected_result == "refined" and tc.quality_report is not None for tc in state.generated_test_cases)
    assert [call[:2] for call in recorder.calls] == [("test case", 3)]


def test_reviewer_lessons_reach_the_generator_prompt():
    project_id = uuid4()
    feedback = GenerationFeedbackService(InMemoryFeedbackRepository())
    feedback.record(project_id, ArtifactType.SCENARIO, uuid4(), FeedbackDecision.REJECTED,
                    reason="Every scenario must name the user role")
    seen = {}

    class _LLM:
        def structured_generate(self, *, user, response_model, **kwargs):
            seen["prompt"] = user
            return _GeneratedScenarioBatch.model_validate({"coverage_points": [], "scenarios": [
                {"scenario_name": "S", "description": "d", "path_type": "happy_path"}]})

    ScenarioAgent(llm_service=_LLM(), feedback=feedback).run(WorkflowState(project_id=project_id, requirement=REQUIREMENT))

    assert "Every scenario must name the user role" in seen["prompt"]
    assert "<reviewer_feedback>" in seen["prompt"]


def test_without_feedback_the_generator_prompt_is_unchanged():
    assert with_reviewer_feedback("prompt", "") == "prompt"


# ---------------------------------------------------------------- feedback store


def _sql_feedback_store(tmp_path, monkeypatch):
    from backend.database import request_session
    from backend.database.db import Base
    from backend.repository.postgres_feedback_repository import PostgresFeedbackRepository

    engine = create_engine(f"sqlite:///{tmp_path / 'feedback.db'}")
    Base.metadata.create_all(engine, tables=[Base.metadata.tables["generation_feedback"]])
    monkeypatch.setattr(request_session, "_session_factory", sessionmaker(bind=engine))
    return PostgresFeedbackRepository()


@pytest.fixture(params=["memory", "json", "sql"])
def feedback_repo(request, tmp_path, monkeypatch):
    if request.param == "memory":
        return InMemoryFeedbackRepository()
    if request.param == "json":
        return JsonFeedbackRepository(tmp_path / "feedback.json")
    return _sql_feedback_store(tmp_path, monkeypatch)


def _entry(project_id, artifact=ArtifactType.TEST_CASE, reason="r", **extra):
    return GenerationFeedback(project_id=project_id, artifact_type=artifact, artifact_id=uuid4(),
                              decision=FeedbackDecision.REJECTED, reason=reason, **extra)


def test_feedback_reads_stay_in_their_project_newest_first(feedback_repo):
    a, b = uuid4(), uuid4()
    first, second = _entry(a, reason="first"), _entry(a, reason="second")
    second.created_at = first.created_at.replace(year=first.created_at.year + 1)
    for entry in (first, second, _entry(b), _entry(a, ArtifactType.SCENARIO)):
        feedback_repo.add(entry, keep=100)

    assert [e.reason for e in feedback_repo.list(a, ArtifactType.TEST_CASE)] == ["second", "first"]
    assert len(feedback_repo.list(a)) == 3 and len(feedback_repo.list(b)) == 1


def test_feedback_keeps_only_the_newest_entries_per_project_and_kind(feedback_repo):
    project_id = uuid4()
    entries = [_entry(project_id, reason=f"n{n}") for n in range(5)]
    for n, entry in enumerate(entries):
        entry.created_at = entry.created_at.replace(microsecond=0, second=n)
        feedback_repo.add(entry, keep=3)
    feedback_repo.add(_entry(project_id, ArtifactType.SCRIPT), keep=3)

    assert [e.reason for e in feedback_repo.list(project_id, ArtifactType.TEST_CASE)] == ["n4", "n3", "n2"]
    assert feedback_repo.delete_project(project_id) == 4
    assert feedback_repo.list(project_id) == []


def test_lessons_list_reasons_and_edits_and_follow_the_setting(monkeypatch):
    from backend.config.settings import RefinementConfig, get_settings

    project_id = uuid4()
    service = GenerationFeedbackService(InMemoryFeedbackRepository())
    service.record(project_id, ArtifactType.TEST_CASE, uuid4(), FeedbackDecision.APPROVED)  # nothing to learn
    service.record(project_id, ArtifactType.TEST_CASE, uuid4(), FeedbackDecision.EDITED,
                   changes=changed_fields({"expected_result": "ok"}, {"expected_result": "Error 'Bad email' shows"}))
    service.record(project_id, ArtifactType.TEST_CASE, uuid4(), FeedbackDecision.REJECTED, reason="Too vague")

    lessons = service.lessons(project_id, ArtifactType.TEST_CASE)
    assert lessons.splitlines() == [
        '- Rejected: reason: "Too vague"',
        '- Edited: expected_result changed from "ok" to "Error \'Bad email\' shows"',
    ]
    monkeypatch.setattr(get_settings(), "refinement", RefinementConfig(feedback_in_prompts=False))
    assert service.lessons(project_id, ArtifactType.TEST_CASE) == ""


def test_recording_never_raises():
    class Broken(InMemoryFeedbackRepository):
        def add(self, feedback, keep):
            raise RuntimeError("disk full")

    service = GenerationFeedbackService(Broken())
    assert service.record(uuid4(), ArtifactType.SCENARIO, uuid4(), FeedbackDecision.APPROVED) is None
    assert service.record(None, ArtifactType.SCENARIO, uuid4(), FeedbackDecision.APPROVED) is None


# ---------------------------------------------------------------- capture points


@pytest.fixture
def feedback_store(monkeypatch):
    from backend.services import generation_feedback_service as module

    store = InMemoryFeedbackRepository()
    monkeypatch.setattr(module, "_service", GenerationFeedbackService(store))
    return store


@pytest.fixture
def project_world(tmp_path):
    import backend.repository.project_repository as repo_module
    from backend.repository.project_repository import JSONProjectRepository

    previous = repo_module._active_project_repo
    repo = JSONProjectRepository(tmp_path / "store.json")
    repo_module._active_project_repo = repo
    project = repo.create_project("Shop", "", framework="playwright", target_url="https://shop.example.test")
    requirement = repo.create_requirement(project.id, "Refunds", "Staff refund orders", "high", "orders")
    scenario = Scenario(requirement_id=requirement.id, scenario_name="Refund", description="d", path_type="happy_path")
    repo.save_scenarios([scenario])
    case = TestCase(scenario_id=scenario.id, title="Refund", steps=["Open"], expected_result="Done",
                    quality_report=_report())
    repo.save_test_cases([case])
    yield SimpleNamespace(project=project, scenario=scenario, case=case)
    repo_module._active_project_repo = previous


def test_a_test_case_rejection_with_a_reason_is_kept(project_world, feedback_store):
    from backend.models.test_case import EvaluationStatus
    from backend.services.project_service import ProjectService

    user_id = uuid4()
    ProjectService().update_test_case(
        project_world.case.id, evaluation_status=EvaluationStatus.REJECTED,
        project_id=project_world.project.id, feedback="Expected result is not checkable", user_id=user_id,
    )

    [entry] = feedback_store.list(project_world.project.id)
    assert entry.decision == FeedbackDecision.REJECTED and entry.reason == "Expected result is not checkable"
    assert entry.artifact_id == project_world.case.id and entry.user_id == user_id
    assert entry.quality_score_at_review == 96


def test_a_test_case_edit_keeps_what_changed(project_world, feedback_store):
    from backend.services.project_service import ProjectService

    ProjectService().update_test_case(
        project_world.case.id, expected_result="Refund total shows", project_id=project_world.project.id,
    )

    [entry] = feedback_store.list(project_world.project.id)
    assert entry.decision == FeedbackDecision.EDITED
    assert entry.changes == {"expected_result": {"before": "Done", "after": "Refund total shows"}}


def test_a_scenario_approval_is_kept_and_a_call_without_a_project_is_not(project_world, feedback_store):
    from backend.services.project_service import ProjectService

    ProjectService().update_scenario(project_world.scenario.id, approved=True, reviewer="Ana")
    assert feedback_store.list(project_world.project.id) == []

    ProjectService().update_scenario(project_world.scenario.id, rejected=True, project_id=project_world.project.id,
                                     feedback="Duplicate of the cancel flow")
    [entry] = feedback_store.list(project_world.project.id)
    assert entry.artifact_type == ArtifactType.SCENARIO and entry.decision == FeedbackDecision.REJECTED


def test_a_script_edit_keeps_the_changed_lines(project_world, feedback_store, monkeypatch):
    from backend.services import script_safety
    from backend.services.project_service import ProjectService

    monkeypatch.setattr(script_safety, "require_safe_to_save", lambda script: None)
    service = ProjectService()
    service.update_test_case_script(project_world.case.id, "line1\nline2")
    service.update_test_case_script(project_world.case.id, "line1\nline2 fixed", project_id=project_world.project.id)

    [entry] = feedback_store.list(project_world.project.id, ArtifactType.SCRIPT)
    assert entry.changes == {"script": {"before": "line2", "after": "line2 fixed"}}


class _EditJudge:
    """Scores every script it sees, and remembers them (spec 0028, AC-8b)."""

    def __init__(self, score, during=None):
        self.score, self.seen, self.during = score, [], during

    def structured_generate(self, *, user, response_model, **kwargs):
        from backend.services.quality_refinement.engine import _JudgeBatch, _JudgeResult

        self.seen.append(user)
        if self.during:
            self.during()
        return _JudgeBatch(results=[_JudgeResult(item_number=1, score=self.score, gaps=["Check the total"])])


EDITED_SCRIPT = "import { test, expect } from '@playwright/test';\ntest('refund', async () => { /* edited */ });"


def _edit_scoring(monkeypatch, judge, later=None):
    """A ProjectService that scores a hand edit at once, with `judge`."""
    from backend.services import script_safety
    from backend.services.project_service import ProjectService
    from backend.services.quality_refinement import QualityRefinementService

    monkeypatch.setattr(script_safety, "require_safe_to_save", lambda script: None)
    service = ProjectService()
    service.quality_refiner = QualityRefinementService(judge, enabled=True)
    service.run_in_background = lambda work: later.append(work) if later is not None else work()
    return service


def test_a_hand_edited_script_gets_a_new_score_and_is_never_rewritten(project_world, feedback_store, monkeypatch):
    from backend.repository.project_repository import get_project_repository

    case = get_project_repository().get_test_case(project_world.case.id)
    case.playwright_script, case.script_quality_report = "old script", _report()
    get_project_repository().update_test_case(case)
    judge = _EditJudge(81)
    later = []
    service = _edit_scoring(monkeypatch, judge, later)

    service.update_test_case_script(project_world.case.id, EDITED_SCRIPT, project_id=project_world.project.id)
    # The save never waits for the judge, and the old score is gone at once.
    assert judge.seen == []
    assert get_project_repository().get_test_case(project_world.case.id).script_quality_report is None
    # The feedback entry keeps the score the script had when the person changed it.
    [entry] = feedback_store.list(project_world.project.id, ArtifactType.SCRIPT)
    assert entry.quality_score_at_review == 96

    later.pop()()
    stored = get_project_repository().get_test_case(project_world.case.id)
    assert stored.playwright_script == EDITED_SCRIPT
    report = stored.script_quality_report
    assert (report.initial_score, report.final_score, report.stopped_reason) == (81, 81, StopReason.SCORE_ONLY)
    assert len(judge.seen) == 1 and "edited" in judge.seen[0]


def test_a_score_is_dropped_when_the_script_changed_again_meanwhile(project_world, feedback_store, monkeypatch):
    from backend.repository.project_repository import get_project_repository

    def edit_again():
        case = get_project_repository().get_test_case(project_world.case.id)
        case.playwright_script = EDITED_SCRIPT + "\n// changed again"
        get_project_repository().update_test_case(case)

    service = _edit_scoring(monkeypatch, _EditJudge(81, during=edit_again))
    service.update_test_case_script(project_world.case.id, EDITED_SCRIPT, project_id=project_world.project.id)

    assert get_project_repository().get_test_case(project_world.case.id).script_quality_report is None


def test_a_hand_edit_is_not_scored_with_refinement_off_or_a_broken_judge(project_world, feedback_store, monkeypatch):
    from backend.repository.project_repository import get_project_repository
    from backend.services.quality_refinement import QualityRefinementService

    judge = _EditJudge(81)
    service = _edit_scoring(monkeypatch, judge)
    service.quality_refiner = QualityRefinementService(judge)  # conftest turns refinement off
    service.update_test_case_script(project_world.case.id, EDITED_SCRIPT)
    assert judge.seen == []

    class BrokenJudge:
        def structured_generate(self, **kwargs):
            raise RuntimeError("provider down")

    service.quality_refiner = QualityRefinementService(BrokenJudge(), enabled=True)
    updated = service.update_test_case_script(project_world.case.id, EDITED_SCRIPT + "\n// v2")
    assert updated.playwright_script.endswith("// v2")
    assert get_project_repository().get_test_case(project_world.case.id).script_quality_report is None


# ---------------------------------------------------------------- bug reports


def test_a_bug_draft_is_refined_and_reviewer_actions_are_kept(feedback_store):
    from backend.models.execution_result import ExecutionResult, ExecutionStatus
    from backend.services.bug_report_service import BugReportService, _BugReportDraft

    draft = _BugReportDraft(title="Refund v0", summary="s", steps_to_reproduce=["Open"], expected_result="e",
                            actual_result="a", severity="major", priority="medium")

    class Judge:
        def structured_generate(self, *, user, response_model, **kwargs):
            if response_model is _BugReportDraft:
                return draft
            score = 98 if "Refund v1" in user else 60
            return _JudgeBatch(results=[_JudgeResult(item_number=1, score=score, gaps=["Name the page"])])

    class Refine:
        def structured_generate(self, *, user, response_model, **kwargs):
            if response_model is _BugReportDraft:
                return draft
            return _RefinedBugReport(title="Refund v1", summary="s", steps_to_reproduce=["Open", "Refund"],
                                     expected_result="e", actual_result="a", severity="major", priority="high")

    from backend.repository.bug_report_repository import InMemoryBugReportRepository

    project_id = uuid4()
    service = BugReportService(
        llm_service=Refine(), bug_repo=InMemoryBugReportRepository(),
        project_repo=SimpleNamespace(get_test_case=lambda _: None, get_scenario=lambda _: None,
                                     get_project=lambda _: None),
        vault=SimpleNamespace(get_credentials=lambda _: (None, None)),
        refiner=_service(Judge()), feedback=GenerationFeedbackService(feedback_store),
    )
    result = ExecutionResult(test_case_id=uuid4(), status=ExecutionStatus.FAILED, error_message="boom",
                             failure_category="Product Bug", confidence=0.5)
    report = service.draft_from_execution(project_id, result)

    assert report.title == "Refund v1" and report.priority == "high"
    assert (report.quality_report.initial_score, report.quality_report.final_score) == (60, 98)

    service.update(project_id, report.id, {"title": "Refund skips the PIN"}, actor=str(uuid4()))
    service.dismiss(project_id, report.id, "Not a bug, known limitation", actor="someone")
    decisions = [e.decision for e in feedback_store.list(project_id, ArtifactType.BUG_REPORT)]
    assert sorted(d.value for d in decisions) == ["dismissed", "edited"]


# ---------------------------------------------------------------- routes and settings


def test_settings_reject_an_out_of_range_refinement_value():
    from pydantic import ValidationError

    from backend.config.settings import RefinementConfig

    with pytest.raises(ValidationError):
        RefinementConfig(target_score=120)
    with pytest.raises(ValidationError):
        RefinementConfig(max_iterations=11)
    assert RefinementConfig().model_dump()["target_score"] == 95


# ---------------------------------------------------------------- scripts


def test_a_new_script_is_refined_and_its_report_reaches_the_test_case(stub_llm_service):
    from backend.agents.playwright_agent import PlaywrightAgent
    from backend.models.test_case import EvaluationStatus
    from backend.services.quality_refinement import RefinementOutcome

    seen = {}

    class ScriptRefiner:
        def optimize(self, items, adapter, refine_llm, context=None):
            seen["adapter"], seen["original"] = adapter, items[0]
            return RefinementOutcome([items[0] + "\n// refined"], [_report()], [None])

    scenario = Scenario(requirement_id=REQUIREMENT.id, scenario_name="S", description="d", path_type="happy_path")
    case = TestCase(scenario_id=scenario.id, title="Login works", steps=["a"], expected_result="e",
                    evaluation_status=EvaluationStatus.APPROVED)
    state = WorkflowState(requirement=REQUIREMENT, generated_scenarios=[scenario], generated_test_cases=[case])

    agent = PlaywrightAgent(llm_service=stub_llm_service, refiner=ScriptRefiner(),
                            feedback=GenerationFeedbackService(InMemoryFeedbackRepository()))
    result = agent.run(state)

    [generated] = result.generated_test_cases
    assert generated.playwright_script.endswith("// refined")
    assert generated.script_quality_report.final_score == 96
    assert isinstance(seen["adapter"], ScriptAdapter) and "test(" in seen["original"]
    assert agent.take_script_report(case.id) is None  # handed over once


def test_rubrics_never_ask_for_values_the_requirement_does_not_give():
    """Live test of spec 0028: a judge that rewarded "specific" data made the
    refiner invent a product and a price. Judges and refiners forbid it."""
    from pathlib import Path

    folder = Path(__file__).resolve().parents[1] / "prompts" / "agents" / "quality_refinement"
    for artifact in ("scenario", "test_case"):
        judge = (folder / f"{artifact}_judge.md").read_text(encoding="utf-8")
        refine = (folder / f"{artifact}_refine.md").read_text(encoding="utf-8")
        assert "never score it down or ask for a specific one" in judge
        assert "exact data" not in judge
        assert "instead of making one up" in refine
