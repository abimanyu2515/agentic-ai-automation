"""Live agent activity: the store, the sink, the agents' steps and the API route."""

import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from uuid import uuid4

import anyio.from_thread
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import backend.main as main
from backend.agents.accessibility_agent import AccessibilityAgent
from backend.agents.backlog_creation_agent import BacklogCreationAgent
from backend.agents.evaluation_agent import EvaluationAgent
from backend.agents.execution_analysis_agent import ExecutionAnalysisAgent
from backend.agents.playwright_agent import PlaywrightAgent
from backend.agents.qa_story_analyzer_agent import QAStoryAnalyzerAgent
from backend.agents.requirement_analyst_agent import RequirementAnalystAgent
from backend.agents.scenario_agent import ScenarioAgent
from backend.agents.self_healing_agent import SelfHealingAgent
from backend.agents.test_case_agent import TestCaseAgent
from backend.agents.test_data_agent import TestCaseDataBatchResponse, TestDataAgent
from backend.dependencies.auth_dependencies import get_current_user, get_db
from backend.models.accessibility import AccessibilityReport
from backend.models.execution_result import ExecutionResult
from backend.models.requirement import Requirement
from backend.models.scenario import Scenario
from backend.models.state import WorkflowState
from backend.models.test_case import TestCase
from backend.services.accessibility_service import GATE_REASON_DISABLED
from backend.services.agent_activity import (
    MAX_STEPS_PER_RUN,
    AgentActivityStore,
    activity_sink,
    agent_activity_store,
    record_activity,
)
from backend.services import grounded_playwright_service as grounded_module
from backend.services.llm import LLMServiceError
from backend.services.script_generation_jobs import ScriptGenerationJobs
from backend.tests.test_grounded_playwright_service import FakeInspector, FakeRunner, MemoryRepository, ScriptAgent
from backend.tests.test_grounded_playwright_service import _test_case as _approved_case
from backend.tests.test_script_generation_jobs import _wait_until_finished
from backend.tests.test_script_generator_agent import _decision, _run, _ScriptedLLM
from backend.tests.test_test_data_agent import _QueuedReplies
from backend.tests.test_knowledge_retrieval import FakeKnowledge, FakeLLM, _agent, _item, _state


class _BatchLLM:
    def structured_generate(self, *, user, response_model, **kwargs):
        return response_model(test_cases=[
            {"scenario_number": n, "title": f"Case {n}", "steps": ["one", "two"], "expected_result": "ok"}
            for n in range(1, user.count("(priority:") + 1)
        ])


def _scenario_state(count: int) -> WorkflowState:
    requirement = Requirement(title="Login", description="Users log in")
    state = WorkflowState(requirement=requirement)
    state.generated_scenarios = [
        Scenario(requirement_id=requirement.id, scenario_name=f"S{n}", description="d", priority="high")
        for n in range(count)
    ]
    return state


@pytest.fixture
def steps():
    """Every step recorded in the test, as (agent, message, ai)."""
    seen = []
    with activity_sink(lambda *step: seen.append(step)):
        yield seen


def test_store_returns_only_new_steps_and_keeps_runs_apart():
    store, project, first, second = AgentActivityStore(), uuid4(), uuid4(), uuid4()
    store.add(project, first, "A", "one")
    store.add(project, second, "B", "other run")
    store.add(project, first, "A", "two", ai=True)

    assert [(s.seq, s.message, s.ai) for s in store.steps(project, first)] == [(1, "one", False), (2, "two", True)]
    assert [s.message for s in store.steps(project, first, after=1)] == ["two"]
    assert store.steps(uuid4(), first) == []  # another project


def test_store_caps_a_run_and_drops_idle_ones():
    store, project, run = AgentActivityStore(), uuid4(), uuid4()
    for n in range(MAX_STEPS_PER_RUN + 5):
        store.add(project, run, "A", str(n))
    kept = store.steps(project, run)
    assert len(kept) == MAX_STEPS_PER_RUN
    assert kept[-1].seq == MAX_STEPS_PER_RUN + 5

    store._ttl_seconds = -1
    store.add(project, uuid4(), "A", "prunes idle runs")
    assert store.steps(project, run) == []


def test_recording_without_a_sink_or_with_a_broken_one_never_raises():
    record_activity("A", "nobody listens")

    def broken(*step):
        raise RuntimeError("sink down")

    with activity_sink(broken):
        record_activity("A", "still fine")


def test_test_case_agent_reports_every_batch_from_its_worker_threads(steps):
    TestCaseAgent(llm_service=_BatchLLM(), max_workers=3).run(_scenario_state(12))

    assert {agent for agent, _, _ in steps} == {"Test Case Designer"}
    assert "12 scenario(s): 3 LLM batch(es) of up to 5 · 3 parallel worker(s)" in steps[0][1]
    assert [ai for _, _, ai in steps] == [False, True, True, True]
    assert "12/12 scenarios done" in steps[-1][1]
    assert sum(int(message.split()[1]) for _, message, ai in steps if ai) == 12


def test_evaluation_agent_reports_coverage_duplicates_and_scores(steps, stub_llm_service):
    state = TestCaseAgent(llm_service=stub_llm_service).run(_scenario_state(3))
    steps.clear()

    EvaluationAgent(llm_service=stub_llm_service).run(state)

    messages = [message for _, message, _ in steps]
    assert "scenario coverage 3/3" in messages[0]
    assert messages[1].startswith("Duplicate scan: Jaccard")
    assert messages[2].startswith("Scored 3 test case(s): confidence avg")
    assert [ai for _, _, ai in steps] == [False, False, True]


def test_retrieval_reports_grading_as_ai_only_when_the_llm_graded(steps):
    chunks = [_item("a", 0.9), _item("b", 0.8)]
    _agent(knowledge=FakeKnowledge(chunks), llm=FakeLLM(grades=[["c1", "c2"]])).run(_state())
    assert ("Knowledge Retriever", "Search 1: 2 chunk(s) retrieved → 2 of 2 new graded relevant", True) in steps
    assert steps[-1][1] == "Context ready: 2 chunk(s) · top score 0.90 · 1 search attempt(s)"

    steps.clear()
    _agent(knowledge=FakeKnowledge(chunks), llm=FakeLLM(grade_error=ValueError("secret detail"))).run(_state())
    assert not any(ai for _, _, ai in steps)
    assert "grading failed" in steps[1][1]
    assert not any("secret detail" in message for _, message, _ in steps)


def test_retrieval_failure_is_reported_without_the_error_text(steps):
    _agent(knowledge=FakeKnowledge(error=RuntimeError("http://internal:9380"))).run(_state())
    assert steps[-1][1] == "Knowledge search unavailable · continuing without project context"
    assert not any("internal" in message for _, message, _ in steps)


def test_scenario_agent_reports_the_mix_it_kept(steps, stub_llm_service):
    requirement = Requirement(title="Login", description="Users log in")
    ScenarioAgent(llm_service=stub_llm_service, scenario_count=2).run(WorkflowState(requirement=requirement))

    (agent, start, start_ai), (_, result, result_ai) = steps
    assert agent == "Scenario Designer"
    assert start.startswith('Generating up to 2 scenario(s) from "Login"') and not start_ai
    assert result.startswith("Generated 2 scenario(s):") and "avg confidence" in result and result_ai


class _FailingLLM:
    def structured_generate(self, **kwargs):
        raise LLMServiceError("key sk-secret rejected")


@pytest.mark.parametrize("llm_works", [True, False])
def test_requirement_analyst_marks_only_real_enrichment_as_ai(steps, stub_llm_service, llm_works):
    agent = RequirementAnalystAgent(llm_service=stub_llm_service if llm_works else _FailingLLM())
    agent.repo = SimpleNamespace(save_requirement=lambda *args, **kwargs: None)
    agent.run(WorkflowState(requirement=Requirement(title="REQ-MANUAL-1", description="Some text")))

    assert [ai for _, _, ai in steps] == [False, llm_works]
    assert steps[-1][1].startswith("Enriched: domain" if llm_works else "LLM enrichment failed")
    assert not any("sk-secret" in message for _, message, _ in steps)


def test_backlog_and_story_agents_report_failures_without_the_error_text(steps):
    state = WorkflowState(requirement=Requirement(title="Login", description="Users log in"))
    backlog = BacklogCreationAgent(llm_service=_FailingLLM())
    QAStoryAnalyzerAgent(llm_service=_FailingLLM()).run(backlog.run(state))

    assert [agent for agent, _, _ in steps] == ["Backlog Planner", "Backlog Planner", "QA Strategist"]
    assert not any(ai or "sk-secret" in message for _, message, ai in steps)


def test_test_data_agent_reports_each_request_and_no_data_values(steps):
    case, agent = _positive_case_state_and_agent()
    agent.run(case)

    assert {name for name, _, _ in steps} == {"Test Data Generator"}
    messages = [message for _, message, _ in steps]
    assert messages[0].startswith("Planning 20 unique datasets for")
    assert "LLM request 1/6 failed · 0/20 unique so far" in messages
    assert "LLM request 2/6: 20 dataset(s) returned, 20 passed validation · 20/20 unique so far" in messages
    assert messages[-1].startswith("Ready: 20 unique datasets × ")
    assert not any("City 1" in message for message in messages)


def _positive_case_state_and_agent():
    requirement = Requirement(title="Delivery address", description="Users save a delivery address")
    scenario = Scenario(requirement_id=requirement.id, scenario_name="Save address", description="Save an address",
                        priority="high", path_type="happy_path")
    case = TestCase(scenario_id=scenario.id, title="Save a delivery address", steps=["Enter the city", "Save the address"],
                    expected_result="The address is saved")
    replies = _QueuedReplies([
        LLMServiceError("busy"),
        TestCaseDataBatchResponse(datasets=[
            {"test_data": {"city": f"City {n}"}, "targeted_validation_rule": "city is required",
             "test_type": "positive", "expected_outcome": "accepted", "assumptions": []}
            for n in range(1, 21)
        ]),
    ])
    state = WorkflowState(requirement=requirement, generated_scenarios=[scenario], generated_test_cases=[case])
    return state, TestDataAgent(llm_service=replies)


def test_script_recorder_reports_each_live_step_and_no_values(steps):
    llm = _ScriptedLLM(
        [
            _decision("fill", '[data-test="username"]', "{{TARGET_USERNAME}}"),
            _decision("done"),
            LLMServiceError("key sk-secret rejected"),
            _decision("click", "#missing"),
            _decision("click", "#login"),
            _decision("done"),
        ],
        "import { test, expect } from '@playwright/test';\nawait expect(page).toHaveURL('/home');",
    )
    _run(llm, ["Enter hunter2-user", "Click login"], username="real-user", password="s3cret!")

    assert {agent for agent, _, _ in steps} == {"Script Recorder"}
    messages = [message for _, message, _ in steps]
    assert messages[0].startswith('"Login": opening the target app in Chromium') and "record 2 step(s)" in messages[0]
    assert messages[1].startswith('"Login" · step 1/2 verified: fill · LLM 2 call(s), ')
    assert messages[2].startswith(
        '"Login" · step 2/2 verified: click · 1 failed action(s) · 1 failed LLM call(s) · LLM 4 call(s), '
    )
    assert messages[3].startswith('"Login": TypeScript test written from 2 verified action(s): 2 lines, 1 assertion(s)')
    assert [ai for _, _, ai in steps] == [False, True, True, True]
    for value in ("hunter2", "real-user", "s3cret", "sk-secret", "#missing"):
        assert value not in " ".join(messages)


@pytest.mark.parametrize("decisions, ai, text", [
    ([LLMServiceError("down")] * 6, False, "not confirmed after 6 attempts: no action recorded · 6 failed LLM call(s)"),
    ([_decision("click", "#missing")] * 6, True, "not confirmed after 6 attempts: no action recorded · 6 failed action(s)"),
])
def test_script_recorder_reports_a_step_it_could_not_confirm(steps, decisions, ai, text):
    try:
        _run(_ScriptedLLM(decisions, "import { test } from '@playwright/test';"), ["Click login"])
    except LLMServiceError:
        pass
    assert text in steps[1][1] and steps[1][2] is ai


def test_script_writer_reports_dropdown_matches_without_the_values(steps):
    state = WorkflowState(requirement=Requirement(title="Pay", description="Pay by card"))
    rows = [{"id": f"TD-{n}", "data": {"card": card}} for n, card in enumerate(["MasterCard", "VISA", "Zebra"])]
    PlaywrightAgent(llm_service=object())._match_dropdown_values(rows, {"card": ["VISA", "Master Card"]}, state)

    assert steps == [(
        "Script Writer",
        "Checked 3 dataset(s) against 1 live dropdown(s): 1 value(s) aligned to a real option, 1 without a match",
        False,
    )]
    assert any("MasterCard" in log for log in state.logs)  # the log still names the value to fix


def test_validation_batch_reports_checks_runs_and_the_repair(steps, monkeypatch):
    case = _approved_case()
    repo = MemoryRepository([case])
    monkeypatch.setattr(grounded_module, "validate_playwright_script", lambda *args: [])
    service = grounded_module.GroundedPlaywrightScriptService(
        repo=repo, runner=FakeRunner(["failed", "passed"]), inspector=FakeInspector(), agent_factory=ScriptAgent,
    )
    service.reserve_batch(repo.project.id, [case.id])
    service.run_reserved_batch(repo.project.id, [case.id])

    messages = [message.split(" in 0.")[0] for _, message, _ in steps]
    assert messages == [
        '"Invalid login": attempt 1/2: static checks passed · running it in Playwright',
        '"Invalid login": attempt 1/2: Playwright run failed',
        '"Invalid login": refreshing the page evidence for one repair',
        '"Invalid login": attempt 2/2: static checks passed · running it in Playwright',
        '"Invalid login": attempt 2/2: Playwright run passed',
        '"Invalid login": validated on attempt 2/2',
    ]


def _failed_state():
    case = _approved_case()
    result = ExecutionResult(test_case_id=case.id, status="failed", duration_seconds=1, error_message="hunter2 missing")
    return WorkflowState(project_id=uuid4(), generated_test_cases=[case], execution_results=[result])


def test_failure_analyst_reports_category_and_scores_not_the_root_cause(steps):
    def analyze(project_id, result, *args):
        result.failure_category, result.confidence, result.flaky_score = "Product Bug", 0.91, 0.1
        result.root_cause_summary, result.evidence, result.suggest_retry = "hunter2 missing", ["a", "b"], False

    ExecutionAnalysisAgent(llm_service=object(), analysis_service=SimpleNamespace(analyze=analyze)).run(_failed_state())

    assert steps[0][1].startswith("Triaging 1 failed run(s)") and not steps[0][2]
    agent, message, ai = steps[1]
    assert agent == "Failure Analyst" and ai
    assert message.startswith(
        '"Invalid login": Product Bug · confidence 0.91 · flaky score 0.10 · 2 evidence line(s) · LLM '
    )
    assert "hunter2" not in message


def test_self_healer_names_the_test_case_and_marks_only_llm_picks(steps):
    state = _failed_state()
    case_id = str(state.generated_test_cases[0].id)
    heals = [
        {"key": f"login.{method}", "status": "applied", "method": method, "confidence": 0.9, "test_case_ids": [case_id]}
        for method in ("deterministic", "llm")
    ]
    agent = SelfHealingAgent(
        healing_service=SimpleNamespace(
            settings=SimpleNamespace(auto_apply_threshold=0.85, suggest_threshold=0.5), heal=lambda state, attempt: heals,
        ),
        script_repair_service=SimpleNamespace(
            find_targets=lambda state: [1, 2],
            repair=lambda state: [{"status": "suggested", "test_case_id": case_id, "rca_category": "Flaky"}],
        ),
    )
    agent._heal_locators(state)
    agent._repair_scripts(state)

    assert [(message, ai) for _, message, ai in steps[1:]] == [
        ("Applied heal for login.deterministic (deterministic, confidence 0.90)", False),
        ("Applied heal for login.llm (llm, confidence 0.90)", True),
        ("Rerunning 1 test case(s) once to check the heal", False),
        ("Repairing 2 script(s) from the failure analysis and the pages captured in the run", False),
        ('"Invalid login": repaired script failed a check, saved as a suggestion', False),
        ("1 script(s) got no usable fix", False),
    ]


def test_accessibility_auditor_reports_counts_and_stays_quiet_when_off(steps):
    state = _failed_state()
    case = state.generated_test_cases[0]
    reports = [
        AccessibilityReport(project_id=uuid4(), test_case_id=case.id, gate_status="NOT_SCANNED", gate_reason=GATE_REASON_DISABLED),
        AccessibilityReport(
            project_id=uuid4(), test_case_id=case.id, gate_status="BLOCKED", pages=[{"url": "https://x.test/?token=abc"}],
            counts={"critical": 1, "serious": 0, "needs_review": 2},
        ),
    ]
    for report in reports:
        service = SimpleNamespace(process=lambda *args, report=report: report)
        AccessibilityAgent(accessibility_service=service, raw_reader=lambda result: {}).run(state.model_copy(deep=True))

    assert steps == [(
        "Accessibility Auditor",
        '"Invalid login": axe scanned 1 page(s) · 1 critical, 2 needs review · gate BLOCKED',
        False,
    )]


def test_script_job_reports_from_its_thread_and_a_second_page_follows_it():
    store, project, case, first, second = AgentActivityStore(), uuid4(), uuid4(), uuid4(), uuid4()
    started, release = threading.Event(), threading.Event()

    def generate(*args):
        record_activity("Script Recorder", "step 1/2")
        started.set()
        assert release.wait(10)
        record_activity("Script Recorder", "step 2/2", ai=True)
        return _approved_case()

    jobs = ScriptGenerationJobs(generate)
    with activity_sink(store.sink_for(project, first)):
        job = jobs.start(project, case, "Playwright")
        assert started.wait(10)
        jobs.start(project, case, "Playwright")  # a double click on the same page
    with activity_sink(store.sink_for(project, second)):  # a reloaded page
        assert jobs.start(project, case, "Playwright") is job
    release.set()
    _wait_until_finished(jobs, project, job.id)

    assert [step.message for step in store.steps(project, first)] == ["step 1/2", "step 2/2"]
    joined, last = store.steps(project, second)
    assert "already running" in joined.message and (last.message, last.ai) == ("step 2/2", True)


# ------------------------------------------------------------------ API


@pytest.fixture
def client(monkeypatch):
    main.app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=uuid4(), role="Superadmin")
    main.app.dependency_overrides[get_db] = lambda: None
    monkeypatch.setattr(main, "_require_requirement_in_project", lambda *args: None)
    monkeypatch.setattr(main, "require_project_access", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        "backend.dependencies.auth_dependencies.require_project_access", lambda *args, **kwargs: None
    )

    def generate(project_id, requirement_id):
        TestCaseAgent(llm_service=_BatchLLM(), max_workers=2).run(_scenario_state(7))
        return []

    monkeypatch.setattr(main.workflow_service, "generate_test_cases", generate)
    try:
        yield TestClient(main.app)
    finally:
        main.app.dependency_overrides.pop(get_current_user, None)
        main.app.dependency_overrides.pop(get_db, None)


def test_route_serves_the_steps_of_the_request_that_sent_the_header(client):
    project, activity = uuid4(), uuid4()
    generate = f"/api/v1/projects/{project}/requirements/{uuid4()}/generate-testcases"
    feed = f"/api/v1/projects/{project}/agent-activity/{activity}"
    assert client.get(feed).json() == {"steps": []}

    assert client.post(generate, headers={"X-Activity-Id": str(activity)}).status_code == 200

    body = client.get(feed).json()["steps"]
    assert [step["seq"] for step in body] == [1, 2, 3]
    assert body[0]["agent"] == "Test Case Designer"
    assert body[0]["at"].endswith(("Z", "+00:00"))
    assert [step["seq"] for step in client.get(f"{feed}?after=2").json()["steps"]] == [3]
    assert client.get(f"/api/v1/projects/{uuid4()}/agent-activity/{activity}").json() == {"steps": []}


@pytest.mark.parametrize("headers", [{}, {"X-Activity-Id": "not-a-uuid"}])
def test_requests_without_a_valid_id_run_normally_and_store_nothing(client, headers):
    before = len(agent_activity_store._runs)
    url = f"/api/v1/projects/{uuid4()}/requirements/{uuid4()}/generate-testcases"
    assert client.post(url, headers=headers).status_code == 200
    assert len(agent_activity_store._runs) == before


def test_route_needs_project_access(client, monkeypatch):
    def refuse(*args, **kwargs):
        raise HTTPException(status_code=403, detail="no")

    monkeypatch.setattr(main, "require_project_access", refuse)
    assert client.get(f"/api/v1/projects/{uuid4()}/agent-activity/{uuid4()}").status_code == 403


def test_steps_can_be_polled_while_a_file_import_is_still_running(client, monkeypatch):
    """The import route must not hold the event loop while the analyst works."""
    project, activity = uuid4(), uuid4()
    feed = f"/api/v1/projects/{project}/agent-activity/{activity}"
    requirement = Requirement(title="Login", description="Users log in")
    analysing, release = threading.Event(), threading.Event()
    block = {"title": "Login", "description": "d", "priority": "high", "business_domain": "auth",
             "requirement_id": "R1", "requirement_title": "Login"}

    def ingest(project_id, req):
        analysing.set()
        assert release.wait(10)
        return req

    monkeypatch.setattr(main, "project_service", SimpleNamespace(
        get_project=lambda project_id: object(),
        parse_requirements_from_file=lambda name, data: [block],
        add_requirement=lambda **kwargs: requirement,
    ))
    monkeypatch.setattr(main.workflow_service, "ingest_requirement", ingest)

    # One event loop for both requests, as on the real server.
    with anyio.from_thread.start_blocking_portal() as portal:
        client.portal = portal
        with ThreadPoolExecutor(max_workers=2) as pool:
            upload = pool.submit(
                client.post, f"/api/v1/projects/{project}/requirements/import",
                files={"file": ("reqs.txt", b"x" * 2048)}, headers={"X-Activity-Id": str(activity)},
            )
            assert analysing.wait(10)
            try:
                steps = pool.submit(client.get, feed).result(timeout=5).json()["steps"]
            finally:
                release.set()
            assert upload.result(timeout=10).status_code == 200
        client.portal = None

    assert [step["message"] for step in steps] == ["Parsed reqs.txt: 2.0 KB → 1 requirement(s)"]


def test_validation_batch_keeps_reporting_after_its_start_request_is_answered(client, monkeypatch):
    project, activity = uuid4(), uuid4()
    monkeypatch.setattr(main, "project_service", SimpleNamespace(get_project=lambda project_id: object()))
    monkeypatch.setattr(main, "grounded_playwright_service", SimpleNamespace(
        reserve_batch=lambda project_id, ids: [SimpleNamespace(id=ids[0])],
        run_reserved_batch=lambda project_id, ids: record_activity("Script Validator", "validated"),
    ))
    response = client.post(
        f"/api/v1/projects/{project}/testcases/validate-scripts",
        json={"test_case_ids": [str(uuid4())], "confirmed_safe_test_run": True},
        headers={"X-Activity-Id": str(activity)},
    )
    assert response.status_code == 202
    steps = client.get(f"/api/v1/projects/{project}/agent-activity/{activity}").json()["steps"]
    assert [step["message"] for step in steps] == ["validated"]
