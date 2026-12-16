"""AI transparency (spec 0017): which model and prompt wrote each stored item,
who edited it, and what the Jira reader is told."""

from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

import httpx
import pytest
from litellm.exceptions import RateLimitError

from backend.config.settings import LLMConfig, LLMRoleConfig, Settings
from backend.models.ai_provenance import AIProvenance
from backend.models.requirement import Requirement
from backend.models.scenario import Scenario
from backend.models.state import WorkflowState
from backend.models.test_case import TestCase
from backend.services import llm as llm_module
from backend.services.ai_provenance import (
    UNRECORDED_MODEL,
    collect_provenance,
    mark_edited,
    note_llm_call,
    note_prompt,
    prompt_version,
    provenance_field,
    stamp,
)
from backend.services.llm import LLMService, reset_role_pools
from backend.services.llm_context import run_in_context
from backend.tests.conftest import StubLLMService
from backend.utils.prompts import load_prompt


class _Reply:
    def __init__(self, content: str):
        self.choices = [Mock(message=Mock(content=content), finish_reason="stop")]


class NotingLLM(StubLLMService):
    """A stub that reports a successful call the way LLMService does."""

    def __init__(self, *args, model="stub-model", **kwargs):
        super().__init__(*args, **kwargs)
        self.model = model

    def structured_generate(self, *, user, response_model, **kwargs):
        note_llm_call("generation", self.model)
        return super().structured_generate(user=user, response_model=response_model, **kwargs)

    def generate(self, *, system, user, **kwargs):
        note_llm_call("generation", self.model)
        return super().generate(system=system, user=user, **kwargs)


# ---------------------------------------------------------------- collector


# covers: AC-2
def test_llm_service_records_the_model_that_answered_after_a_429():
    settings = Settings(
        llm=LLMConfig(provider="nvidia", model="legacy", api_key="k"),
        llm_roles={
            "generation": LLMRoleConfig(provider="gemini", models=["A", "B"], api_key="g", max_concurrent=2),
            "analysis": LLMRoleConfig(provider="nvidia", models=["N"], api_key="n"),
        },
    )
    response = httpx.Response(429, headers={"retry-after": "1"}, request=httpx.Request("POST", "http://llm.test"))
    limited = RateLimitError(message="quota", llm_provider="gemini", model="A", response=response)
    with patch.object(llm_module, "get_settings", lambda: settings), \
            patch.object(llm_module, "completion", side_effect=[limited, _Reply("ok")]):
        reset_role_pools()
        try:
            with collect_provenance() as record:
                LLMService(role="generation").generate(system="s", user="u")
        finally:
            reset_role_pools()

    provenance = record.result()
    assert (provenance.model, provenance.role) == ("B", "generation")


# covers: AC-2, AC-3
def test_a_failed_call_records_nothing_and_no_collector_records_nothing():
    service = LLMService(config=LLMConfig(provider="openai", model="gpt-4o", api_key="k"))
    with patch.object(llm_module, "completion", side_effect=RuntimeError("down")), collect_provenance() as record:
        with pytest.raises(Exception):
            service.generate(system="s", user="u")
    assert record.result() is None

    note_llm_call("generation", "outside")  # no collector open: nothing happens, nothing raises
    note_prompt("x", "y")


# covers: AC-2
def test_prompt_versions_are_hashes_of_the_prompt_files():
    with collect_provenance() as record:
        note_llm_call("generation", "m")
        text = load_prompt("scenario_prompt.txt", title="t", description="d", details="", existing="", limit_rule="")
        load_prompt("scenario_prompt.txt", title="t2", description="d2", details="", existing="", limit_rule="")  # same file, one entry
    prompts = record.result().prompts
    assert len(prompts) == 1 and prompts[0].startswith("scenario_prompt@")
    assert len(prompts[0].split("@")[1]) == 8
    assert "$title" not in text  # the hash is of the template, the prompt still gets filled in


# covers: AC-2
def test_worker_threads_report_to_the_open_collector():
    with collect_provenance() as record:
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(run_in_context(lambda i: note_llm_call("generation", f"m{i}")), [1]))
    assert record.result().model == "m1"


# covers: AC-3, AC-4
def test_stamp_replaces_or_drops_and_edits_need_an_ai_field():
    case = TestCase(scenario_id=uuid4(), title="t", steps=["a"], expected_result="e")
    stamp(case, "script", AIProvenance(model="m"))
    mark_edited(case, "script", "Priya")
    mark_edited(case, "steps", "Priya")  # a person's own content: no AI label appears
    assert case.ai_provenance["script"].edited_by == "Priya" and "steps" not in case.ai_provenance

    stamp(case, "script", AIProvenance(model="m2"))  # new content clears the edit
    assert case.ai_provenance["script"].edited_by is None
    stamp(case, "script", None)  # rule based content drops the label
    assert case.ai_provenance == {}
    assert provenance_field("steps", None) == {}


# ---------------------------------------------------------------- agents


def _requirement():
    return Requirement(title="Refunds", description="Staff refund orders")


# covers: AC-2
def test_scenario_agent_stamps_each_scenario():
    from backend.agents.scenario_agent import ScenarioAgent, _GeneratedScenario, _GeneratedScenarioBatch

    batch = _GeneratedScenarioBatch(scenarios=[
        _GeneratedScenario(scenario_name="Refund", description="Refund an order", path_type="happy_path"),
        _GeneratedScenario(scenario_name="No PIN", description="Refund without PIN", path_type="negative"),
    ])
    state = WorkflowState(project_id=uuid4(), requirement=_requirement())
    state = ScenarioAgent(llm_service=NotingLLM({_GeneratedScenarioBatch: batch}), scenario_count=2).run(state)

    for scenario in state.generated_scenarios:
        content = scenario.ai_provenance["content"]
        assert content.model == "stub-model" and content.prompts[0].startswith("scenario_prompt@")
    assert state.generated_scenarios[0].ai_provenance is not state.generated_scenarios[1].ai_provenance


# covers: AC-2
def test_test_case_agent_stamps_only_the_steps():
    from backend.agents.test_case_agent import TestCaseAgent, TestCaseListResponse, TestCaseResponse

    scenario = Scenario(requirement_id=uuid4(), scenario_name="Refund", description="d", path_type="happy_path")
    reply = TestCaseListResponse(test_cases=[
        TestCaseResponse(scenario_number=1, title="Refund", steps=["Open"], expected_result="Done"),
    ])
    state = WorkflowState(project_id=uuid4(), requirement=_requirement(), generated_scenarios=[scenario])
    state = TestCaseAgent(llm_service=NotingLLM({TestCaseListResponse: reply})).run(state)

    assert set(state.generated_test_cases[0].ai_provenance) == {"steps"}


# covers: AC-3
def test_a_stub_that_never_reaches_a_model_leaves_no_label():
    from backend.agents.scenario_agent import ScenarioAgent, _GeneratedScenario, _GeneratedScenarioBatch

    batch = _GeneratedScenarioBatch(scenarios=[
        _GeneratedScenario(scenario_name="Refund", description="Refund an order", path_type="happy_path"),
    ])
    state = WorkflowState(project_id=uuid4(), requirement=_requirement())
    state = ScenarioAgent(llm_service=StubLLMService({_GeneratedScenarioBatch: batch}), scenario_count=1).run(state)
    assert state.generated_scenarios[0].ai_provenance == {}


# ---------------------------------------------------------------- hand edits


@pytest.fixture
def repo(tmp_path):
    import backend.repository.project_repository as repo_module
    from backend.repository.project_repository import JSONProjectRepository

    previous = repo_module._active_project_repo
    repo_module._active_project_repo = JSONProjectRepository(tmp_path / "store.json")
    yield repo_module._active_project_repo
    repo_module._active_project_repo = previous


@pytest.fixture
def world(repo):
    project = repo.create_project("Shop", "", framework="playwright", target_url="https://shop.example.test")
    requirement = repo.create_requirement(project.id, "Refunds", "Staff refund orders", "high", "orders")
    scenario = Scenario(
        requirement_id=requirement.id, scenario_name="Refund", description="Refund an order",
        path_type="happy_path", ai_provenance={"content": AIProvenance(model="m")},
    )
    repo.save_scenarios([scenario])
    case = TestCase(
        scenario_id=scenario.id, title="Refund needs a PIN", steps=["Open the order", "Click Refund"],
        expected_result="A PIN dialog blocks the refund", playwright_script="test('x', async () => {});",
        ai_provenance={"steps": AIProvenance(model="m", prompts=["test_case_designer@abcd1234"])},
    )
    repo.save_test_cases([case])
    return SimpleNamespace(project=project, scenario=scenario, case=case)


# covers: AC-2, AC-4
def test_hand_edits_name_the_editor_on_the_edited_part_only(repo, world):
    from backend.services.project_service import ProjectService

    service = ProjectService()
    stored = repo.get_test_case(world.case.id)
    assert stored.ai_provenance["steps"].prompts == ["test_case_designer@abcd1234"]  # JSON round trip

    service.update_test_case(world.case.id, steps=["Open the order", "Click Refund", "Enter PIN"], editor="Priya")
    service.update_test_case_script(world.case.id, "test('y', async () => {});", editor="Priya")
    edited = repo.get_test_case(world.case.id)
    assert edited.ai_provenance["steps"].edited_by == "Priya" and edited.ai_provenance["steps"].model == "m"
    assert "script" not in edited.ai_provenance  # the script had no AI label, so it is the person's own

    service.update_test_case(world.case.id, title=edited.title, editor="Priya")  # unchanged: nothing recorded
    service.update_scenario(world.scenario.id, description="Refund a paid order", editor="Sam")
    assert repo.get_scenario(world.scenario.id).ai_provenance["content"].edited_by == "Sam"


# ---------------------------------------------------------------- outputs


# covers: AC-6
def test_jira_story_text_says_ai_wrote_it_and_who_approved():
    from backend.services.jira_sync_service import ai_story_notice

    scenario = Scenario(
        requirement_id=uuid4(), scenario_name="s", description="d", path_type="happy_path",
        approved=True, reviewer="Priya", ai_provenance={"content": AIProvenance(model="gpt-4o", edited_by="Sam")},
    )
    assert ai_story_notice(scenario) == "Scenario generated by AI (gpt-4o). Edited by Sam. Approved by Priya."
    old = Scenario(requirement_id=uuid4(), scenario_name="s", description="d", path_type="happy_path")
    assert ai_story_notice(old) == "Scenario generated by AI."


# covers: AC-6
def test_report_line_only_when_the_llm_rewrote_the_steps():
    from backend.services.report_service import ai_steps_text

    assert ai_steps_text(None) == ""
    assert ai_steps_text(AIProvenance(model="gpt-4o")).startswith("Step text written by AI (gpt-4o).")


# ---------------------------------------------------------------- PostgreSQL mapping


@pytest.fixture
def sqlite_repo(tmp_path, monkeypatch):
    """The real SQL repository on a throwaway SQLite file, as in test_postgres_repository."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import scoped_session, sessionmaker

    import backend.repository.postgres_project_repository as postgres_repository
    from backend.database.db import Base
    from backend.repository.postgres_project_repository import PostgresProjectRepository

    engine = create_engine(f"sqlite:///{tmp_path / 'repo.db'}")
    names = ("users", "projects", "releases", "requirements", "scenarios", "test_cases", "executions")
    tables = [Base.metadata.tables[name] for name in names]
    saved = {table.name: set(table.indexes) for table in tables}
    for table in tables:
        table.indexes.clear()
    try:
        Base.metadata.create_all(engine, tables=tables)
    finally:
        for table in tables:
            table.indexes.update(saved[table.name])
    monkeypatch.setattr(postgres_repository, "db_session", scoped_session(sessionmaker(bind=engine)))
    yield PostgresProjectRepository(), sessionmaker(bind=engine)
    engine.dispose()


# covers: AC-2
def test_sql_repository_keeps_provenance_on_insert_and_update(sqlite_repo):
    from backend.database.db_models import ProjectDB, RequirementDB

    repo, fresh_session = sqlite_repo
    project_id, requirement_id = uuid4(), uuid4()
    with fresh_session() as session:
        session.add(ProjectDB(id=project_id, name="p", description="d"))
        session.add(RequirementDB(id=requirement_id, project_id=project_id, title="t", description="d",
                                  priority="high", business_domain="x"))
        session.commit()

    scenario = Scenario(requirement_id=requirement_id, scenario_name="s", description="d", path_type="happy_path",
                        ai_provenance={"content": AIProvenance(model="m1", prompts=["scenario_generator@1234abcd"])})
    repo.save_scenarios([scenario])
    case = TestCase(scenario_id=scenario.id, title="t", steps=["a"], expected_result="e",
                    ai_provenance={"steps": AIProvenance(model="m1")})
    repo.save_test_cases([case])
    assert repo.get_scenario(scenario.id).ai_provenance["content"].prompts == ["scenario_generator@1234abcd"]

    stored = repo.get_test_case(case.id)
    stored.ai_provenance["script"] = AIProvenance(model="m2", edited_by="Priya")
    repo.update_test_case(stored)
    again = repo.get_test_case(case.id)
    assert again.ai_provenance["script"].edited_by == "Priya" and again.ai_provenance["steps"].model == "m1"


def test_unrecorded_model_constant_is_stable():
    # Stored in bug report payloads; changing it would relabel old reports.
    assert UNRECORDED_MODEL == "unrecorded" and prompt_version("x") == prompt_version("x")
