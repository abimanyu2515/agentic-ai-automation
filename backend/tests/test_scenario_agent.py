"""
Two layers, tested at their own boundary:

1. LLMService <-> litellm - using litellm's real mock_response feature.
   Exercises the actual integration code (model string, response parsing,
   error wrapping) with zero network calls and no API key.

2. ScenarioAgent <-> LLMService - using StubLLMService (conftest.py), a
   test double that never touches litellm. Verifies the agent's own logic
   (prompt building, mapping LLM output onto Scenario objects) without
   depending on the LLM integration layer at all.
"""

from types import SimpleNamespace

import pytest

from backend.agents.scenario_agent import MIN_OUTPUT_TOKENS, ScenarioAgent, _GeneratedScenarioBatch
from backend.config.settings import LLMConfig
from backend.models.requirement import Requirement
from backend.models.scenario import Scenario
from backend.models.state import WorkflowState
from backend.services.llm import LLMService, LLMServiceError

_TEST_LLM_CONFIG = LLMConfig(provider="openai", model="gpt-4o-mini", api_key="fake-key-for-test")


def test_llm_service_structured_generate_parses_mock_response():
    service = LLMService(config=_TEST_LLM_CONFIG)

    result = service.structured_generate(
        user="irrelevant for this test - mock_response short-circuits the call",
        response_model=_GeneratedScenarioBatch,
        mock_response='{"scenarios": [{"scenario_name": "Valid Login", "description": "desc", "priority": "high", "path_type": "happy_path"}]}',
    )

    assert len(result.scenarios) == 1
    assert result.scenarios[0].scenario_name == "Valid Login"


def test_llm_service_raises_on_schema_mismatch():
    """A response that doesn't match the schema must fail loudly, not
    silently return an empty or partial result."""
    service = LLMService(config=_TEST_LLM_CONFIG)

    with pytest.raises(LLMServiceError):
        service.structured_generate(
            user="irrelevant",
            response_model=_GeneratedScenarioBatch,
            mock_response='{"totally": "wrong shape"}',
        )


def test_llm_service_reports_provider_timeout_as_call_failure(monkeypatch):
    def timeout_completion(**kwargs):
        raise TimeoutError("Request timed out")

    monkeypatch.setattr("backend.services.llm.completion", timeout_completion)
    service = LLMService(config=_TEST_LLM_CONFIG)

    with pytest.raises(
        LLMServiceError,
        match=r"LLM call failed.*Request timed out.*1 attempt.*30s timeout",
    ):
        service.structured_generate(
            user="test",
            response_model=_GeneratedScenarioBatch,
            max_retries=1,
            timeout=30,
        )


def test_llm_service_reports_empty_model_content(monkeypatch):
    monkeypatch.setattr(
        "backend.services.llm.completion",
        lambda **kwargs: SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content=None),
                    finish_reason="length",
                )
            ]
        ),
    )
    service = LLMService(config=_TEST_LLM_CONFIG)

    with pytest.raises(
        LLMServiceError,
        match="empty response content.*finish_reason='length'.*1 attempt",
    ):
        service.structured_generate(
            user="test",
            response_model=_GeneratedScenarioBatch,
            max_retries=1,
        )


def test_nvidia_llm_service_defaults_to_nvidia_nim_and_keeps_custom_base():
    default_service = LLMService(
        config=LLMConfig(
            provider="nvidia",
            model="deepseek-ai/deepseek-v4.1-flash",
            api_key="fake-key-for-test",
        )
    )
    custom_service = LLMService(
        config=LLMConfig(
            provider="nvidia",
            model="deepseek-ai/deepseek-v4.1-flash",
            api_key="fake-key-for-test",
            api_base="https://nvidia.example.test/v1",
        )
    )

    assert default_service._api_base() == "https://integrate.api.nvidia.com/v1"
    assert custom_service._api_base() == "https://nvidia.example.test/v1"


def test_scenario_agent_maps_llm_output_to_scenarios(stub_llm_service):
    agent = ScenarioAgent(llm_service=stub_llm_service)
    requirement = Requirement(title="Login flow", description="User can log in with valid credentials")
    state = WorkflowState(requirement=requirement)

    result = agent.run(state)

    assert len(result.generated_scenarios) == 3
    assert result.generated_scenarios[0].scenario_name == "Valid Login"
    assert result.generated_scenarios[0].requirement_id == requirement.id
    assert "Scenario Agent generated 3 scenarios" in result.logs[-1]


def test_scenario_agent_keeps_only_the_requested_count(stub_llm_service):
    # Regression: a chat card for 1 scenario created 3, because the agent saved
    # every scenario the model returned. The canned batch holds 3.
    requirement = Requirement(title="Login flow", description="User can log in with valid credentials")

    result = ScenarioAgent(llm_service=stub_llm_service, scenario_count=1).run(WorkflowState(requirement=requirement))

    assert [s.scenario_name for s in result.generated_scenarios] == ["Valid Login"]
    assert "kept the first 1 of 3 scenarios returned" in " ".join(result.logs)
    assert "Scenario Agent generated 1 scenarios" in result.logs[-1]


def test_scenario_agent_keeps_all_when_the_model_returns_fewer(stub_llm_service):
    requirement = Requirement(title="Login flow", description="User can log in with valid credentials")

    result = ScenarioAgent(llm_service=stub_llm_service, scenario_count=5).run(WorkflowState(requirement=requirement))

    assert len(result.generated_scenarios) == 3
    assert not any("kept the first" in line for line in result.logs)


def test_scenario_agent_uses_bounded_timeout_without_nested_provider_retries(
    stub_llm_service,
):
    class RecordingLLMService:
        def __init__(self):
            self.options = None

        def structured_generate(self, *, user, response_model, **kwargs):
            self.options = kwargs
            return stub_llm_service.structured_generate(
                user=user,
                response_model=response_model,
            )

    llm_service = RecordingLLMService()
    state = WorkflowState(
        requirement=Requirement(
            title="Login flow",
            description="User can log in with valid credentials",
        )
    )

    ScenarioAgent(llm_service=llm_service).run(state)

    assert llm_service.options == {
        "timeout": 300,
        "max_retries": 1,
        "num_retries": 0,
        "max_tokens": MIN_OUTPUT_TOKENS,
    }


def test_scenario_agent_requires_requirement():
    agent = ScenarioAgent(llm_service=None)  # never called - the guard fires first
    state = WorkflowState(requirement=None)

    with pytest.raises(ValueError):
        agent.run(state)


# ---------------------------------------------- the requirement decides the number


class _BatchLLM:
    """Answers with scenarios given as the list of points each one covers."""

    def __init__(self, points, covers):
        self.prompt = None
        self.batch = _GeneratedScenarioBatch.model_validate({
            "coverage_points": [{"id": point, "text": f"condition {point}"} for point in points],
            "scenarios": [
                {"scenario_name": f"S{n}", "description": "d", "path_type": "happy_path", "covers": ids}
                for n, ids in enumerate(covers, 1)
            ],
        })

    def structured_generate(self, *, user, response_model, **kwargs):
        self.prompt = user
        return self.batch


def _login_state(**requirement):
    return WorkflowState(requirement=Requirement(title="Login", description="Users log in", **requirement))


def _names(state):
    return [s.scenario_name for s in state.generated_scenarios]


def test_redundant_scenarios_are_dropped():
    covers = [["C1", "C2"], ["C3"], ["C4", "C5"], ["C6"]] + [[f"C{n % 6 + 1}"] for n in range(11)]
    llm = _BatchLLM([f"C{n}" for n in range(1, 7)], covers)

    result = ScenarioAgent(llm_service=llm).run(_login_state())

    assert _names(result) == ["S1", "S2", "S3", "S4"]
    assert any("kept 4 of 15" in line for line in result.logs)


def test_an_early_pick_made_redundant_by_later_ones_is_dropped():
    covers = [["1", "2", "3", "4"], ["1", "2", "5"], ["3", "4", "6"]]
    result = ScenarioAgent(llm_service=_BatchLLM(list("123456"), covers)).run(_login_state())
    assert _names(result) == ["S2", "S3"]


def test_a_maximum_keeps_the_widest_coverage_and_reports_the_gap():
    llm = _BatchLLM(["C1", "C2", "C3", "C4", "C5", "C6"], [["C1"], ["C2", "C3"], ["C4", "C5", "C6"]])

    result = ScenarioAgent(llm_service=llm, scenario_count=2).run(_login_state())

    assert _names(result) == ["S2", "S3"]
    assert any("not covered: condition C1" in line for line in result.logs)
    assert "at most 2 scenario(s)" in llm.prompt


def test_point_ids_match_whatever_their_spelling():
    result = ScenarioAgent(llm_service=_BatchLLM(["c1", 2], [["C1 "], [2]])).run(_login_state())
    assert _names(result) == ["S1", "S2"]


def test_an_unusable_coverage_map_drops_nothing():
    result = ScenarioAgent(llm_service=_BatchLLM(["C1"], [["X9"], []])).run(_login_state())
    assert _names(result) == ["S1", "S2"]
    assert any("redundancy was not checked" in line for line in result.logs)


def test_existing_scenarios_are_in_the_prompt_and_none_may_be_added():
    state = _login_state(acceptance_criteria=["Lock after 5 failures"])
    old = Scenario(requirement_id=state.requirement.id, scenario_name="Old one", description="d", rejected=True)
    llm = _BatchLLM([], [])

    result = ScenarioAgent(llm_service=llm, existing_scenarios=[old]).run(state)

    assert result.generated_scenarios == []
    assert "Old one: d (rejected by the reviewer)" in llm.prompt
    assert "Acceptance criteria:\n- Lock after 5 failures" in llm.prompt


def test_no_scenarios_for_a_requirement_without_any_is_an_error():
    with pytest.raises(LLMServiceError, match="returned no scenarios"):
        ScenarioAgent(llm_service=_BatchLLM([], [])).run(_login_state())


def test_a_happy_path_does_not_make_the_broken_rules_redundant():
    # Regression: a valid password "covers" every rule, which dropped all but one negative test.
    llm = _BatchLLM(["C1", "C2", "C3"], [["C1", "C2", "C3"], ["C1"], ["C2"], ["C3"], ["C3"]])
    for scenario in llm.batch.scenarios[1:]:
        scenario.path_type = "negative"

    result = ScenarioAgent(llm_service=llm).run(_login_state())

    assert _names(result) == ["S1", "S2", "S3", "S4"]
