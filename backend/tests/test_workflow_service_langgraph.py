import os
from pathlib import Path
import pytest
import unittest.mock as mock
from uuid import uuid4

from backend.models.requirement import Requirement
from backend.models.scenario import Scenario
from backend.models.test_case import TestCase, EvaluationStatus, ScriptValidationStatus, TestCaseStatus
from backend.services.script_trial_service import set_result
from backend.services.workflow_service import (
    WorkflowService,
    active_execution_events,
    run_execution_and_stream,
)
from backend.repository.project_repository import JSONProjectRepository
import backend.repository.project_repository as repo_module
from backend.services.llm import LLMService

TEST_STORE_PATH = Path(__file__).parent / "test_project_store.json"


@pytest.fixture(autouse=True)
def setup_test_db():
    if TEST_STORE_PATH.exists():
        os.remove(TEST_STORE_PATH)
    orig_repo = repo_module._active_project_repo
    test_repo = JSONProjectRepository(file_path=TEST_STORE_PATH)
    repo_module._active_project_repo = test_repo
    yield
    repo_module._active_project_repo = orig_repo
    if TEST_STORE_PATH.exists():
        os.remove(TEST_STORE_PATH)



def test_generate_scenarios_via_langgraph(mock_llm_service):
    ws = WorkflowService()
    project = ws.repo.create_project("LangGraph Project", "Testing LangGraph integration")
    req = ws.repo.create_requirement(project.id, "Req Title", "Req Description", "high", "finance")

    scenarios = ws.generate_scenarios(project.id, req.id, count=3)
    assert len(scenarios) == 3
    assert scenarios[0].scenario_name == "Valid Login"
    assert scenarios[0].requirement_id == req.id

    stored = ws.repo.get_scenarios(req.id)
    assert len(stored) == 3


def test_replace_scenarios_preserves_existing_data_when_generation_fails(monkeypatch):
    ws = WorkflowService()
    project = ws.repo.create_project("Scenario Failure Project", "Testing replacement")
    req = ws.repo.create_requirement(project.id, "Req Title", "Req Description", "high", "finance")
    existing = Scenario(
        requirement_id=req.id,
        scenario_name="Existing scenario",
        description="Keep this if generation fails",
    )
    ws.repo.save_scenarios([existing])
    monkeypatch.setattr(
        "backend.graph.workflow.build_graph",
        lambda **kwargs: (_ for _ in ()).throw(RuntimeError("model unavailable")),
    )

    with pytest.raises(RuntimeError, match="model unavailable"):
        ws.generate_scenarios(project.id, req.id, count=3, mode="replace")

    assert ws.repo.get_scenarios(req.id) == [existing]


def test_append_sends_the_existing_scenarios_and_replace_does_not(mock_llm_service, monkeypatch):
    from backend.agents.scenario_agent import ScenarioAgent

    seen = []

    def spy(**kwargs):
        seen.append({s.scenario_name for s in kwargs["existing_scenarios"]})
        return ScenarioAgent(**kwargs)

    monkeypatch.setattr("backend.services.workflow_service.ScenarioAgent", spy)
    ws = WorkflowService()
    project = ws.repo.create_project("Gap Project", "Testing gaps")
    req = ws.repo.create_requirement(project.id, "Req Title", "Req Description", "high", "finance")
    first, second = (Scenario(requirement_id=req.id, scenario_name=name, description="d") for name in ("First", "Second"))
    ws.repo.save_scenarios([first, second])

    ws.generate_scenarios(project.id, req.id, ignore_ids=frozenset({second.id}))
    ws.generate_scenarios(project.id, req.id, mode="replace")

    assert seen == [{"First"}, set()]
    assert len(ws.repo.get_scenarios(req.id)) == 3


def test_an_empty_answer_never_replaces_the_scenarios(monkeypatch):
    from backend.agents.scenario_agent import _GeneratedScenarioBatch
    from backend.services.llm import LLMServiceError

    monkeypatch.setattr(LLMService, "structured_generate", lambda *args, **kwargs: _GeneratedScenarioBatch(scenarios=[]))
    ws = WorkflowService()
    project = ws.repo.create_project("Empty Project", "Testing an empty answer")
    req = ws.repo.create_requirement(project.id, "Req Title", "Req Description", "high", "finance")
    existing = Scenario(requirement_id=req.id, scenario_name="Existing", description="d")
    ws.repo.save_scenarios([existing])

    assert ws.generate_scenarios(project.id, req.id) == []
    with pytest.raises(LLMServiceError):
        ws.generate_scenarios(project.id, req.id, mode="replace")

    assert ws.repo.get_scenarios(req.id) == [existing]


def test_generate_test_cases_via_langgraph(mock_llm_service):
    ws = WorkflowService()
    project = ws.repo.create_project("LangGraph Project", "Testing LangGraph integration")
    req = ws.repo.create_requirement(project.id, "Req Title", "Req Description", "high", "finance")

    # 1. Save approved scenarios in repository
    sc1 = Scenario(requirement_id=req.id, scenario_name="Valid Login", description="desc", approved=True)
    sc2 = Scenario(requirement_id=req.id, scenario_name="Invalid Login", description="desc", approved=True)
    sc3 = Scenario(requirement_id=req.id, scenario_name="Empty Password", description="desc", approved=True)
    ws.repo.save_scenarios([sc1, sc2, sc3])

    # 2. Generate test cases
    test_cases = ws.generate_test_cases(project.id, req.id)
    # The canned response produces 3 test cases
    assert len(test_cases) == 3
    assert test_cases[0].evaluation_status == EvaluationStatus.NEEDS_REVIEW

    stored = ws.repo.get_test_cases(sc1.id) + ws.repo.get_test_cases(sc2.id) + ws.repo.get_test_cases(sc3.id)
    assert len(stored) == 3


def test_generate_test_cases_preserves_existing_cases_when_generation_fails(mock_llm_service):
    ws = WorkflowService()
    project = ws.repo.create_project("LangGraph Project", "Testing LangGraph integration")
    req = ws.repo.create_requirement(project.id, "Req Title", "Req Description", "high", "finance")
    scenario = Scenario(requirement_id=req.id, scenario_name="Valid Login", description="desc", approved=True)
    ws.repo.save_scenarios([scenario])
    existing_case = TestCase(
        scenario_id=scenario.id,
        title="Existing login test",
        steps=["Submit valid credentials"],
        expected_result="The user is logged in",
    )
    ws.repo.save_test_cases([existing_case])

    with mock.patch("backend.graph.workflow.build_graph", side_effect=RuntimeError("LLM unavailable")):
        with pytest.raises(RuntimeError, match="LLM unavailable"):
            ws.generate_test_cases(project.id, req.id)

    assert ws.repo.get_test_cases(scenario.id) == [existing_case]


def _scenarios_with_cases(ws, *cases):
    """One approved scenario per entry; an entry holds TestCase fields, or None for no case."""
    project = ws.repo.create_project("LangGraph Project", "Testing LangGraph integration")
    req = ws.repo.create_requirement(project.id, "Req Title", "Req Description", "high", "finance")
    scenarios, saved = [], []
    for index, fields in enumerate(cases):
        scenario = Scenario(requirement_id=req.id, scenario_name=f"Scenario {index}", description="desc", approved=True)
        scenarios.append(scenario)
        saved.append(None if fields is None else TestCase(
            scenario_id=scenario.id, title=f"Old case {index}", steps=["Step"], expected_result="Result", **fields,
        ))
    ws.repo.save_scenarios(scenarios)
    ws.repo.save_test_cases([case for case in saved if case])
    return project, req, scenarios, saved


class _GraphStub:
    """Writes one new case per scenario it is given, and records those scenarios."""

    def __init__(self, during_run=lambda: None):
        self.scenario_ids = []
        self.during_run = during_run

    def invoke(self, state, config):
        self.scenario_ids = [s.id for s in state.generated_scenarios]
        state.generated_test_cases = [
            TestCase(scenario_id=s.id, title=f"New {s.scenario_name}", steps=["Step"], expected_result="Result")
            for s in state.generated_scenarios
        ]
        self.during_run()
        return dict(state)


def test_generate_test_cases_keeps_approved_and_frozen_cases():
    ws = WorkflowService()
    project, req, scenarios, old = _scenarios_with_cases(
        ws,
        {"evaluation_status": EvaluationStatus.APPROVED, "playwright_script": "// reviewed script"},
        # Spec 0015, AC-9: sent back to review by a hand edit; its script is not thrown away.
        {"evaluation_status": EvaluationStatus.NEEDS_REVIEW, "playwright_script": "// edited script"},
        {"evaluation_status": EvaluationStatus.NEEDS_REVIEW, "is_frozen": True},
        {"evaluation_status": EvaluationStatus.NEEDS_REVIEW},
        {"evaluation_status": EvaluationStatus.REJECTED},
        None,
    )
    graph = _GraphStub()

    with mock.patch("backend.graph.workflow.build_graph", return_value=graph):
        created = ws.generate_test_cases(project.id, req.id)

    assert graph.scenario_ids == [s.id for s in scenarios[3:]]
    assert [case.scenario_id for case in created] == [s.id for s in scenarios[3:]]
    for index in range(3):
        assert ws.repo.get_test_cases(scenarios[index].id) == [old[index]]
    for scenario, case in zip(scenarios[3:], created):
        assert ws.repo.get_test_cases(scenario.id) == [case]


def test_generate_test_cases_does_not_run_when_every_scenario_has_an_approved_case():
    ws = WorkflowService()
    project, req, scenarios, old = _scenarios_with_cases(ws, {"evaluation_status": EvaluationStatus.APPROVED})

    with mock.patch("backend.graph.workflow.build_graph") as build_graph:
        with pytest.raises(ValueError, match="already has an approved test case"):
            ws.generate_test_cases(project.id, req.id)

    build_graph.assert_not_called()
    assert ws.repo.get_test_cases(scenarios[0].id) == [old[0]]


def test_generate_test_cases_keeps_a_case_approved_while_generation_runs():
    ws = WorkflowService()
    project, req, scenarios, old = _scenarios_with_cases(ws, {}, {})

    def approve_first():
        ws.repo.update_test_case(old[0].model_copy(update={"evaluation_status": EvaluationStatus.APPROVED}))

    with mock.patch("backend.graph.workflow.build_graph", return_value=_GraphStub(approve_first)):
        created = ws.generate_test_cases(project.id, req.id)

    assert [case.id for case in ws.repo.get_test_cases(scenarios[0].id)] == [old[0].id]
    assert [case.scenario_id for case in created] == [scenarios[1].id]


def _data_driven_case(ws, *, safe=False):
    project = ws.repo.create_project(
        "LangGraph Project",
        "Testing LangGraph integration",
        target_url="https://coupons.example.test",
    )
    if safe:
        project.is_safe_test_environment = True
        ws.repo.update_project(project)
    req = ws.repo.create_requirement(project.id, "Coupons", "Expired coupons are rejected.", "high", "retail")
    sc = Scenario(
        requirement_id=req.id,
        scenario_name="Expired coupon",
        description="Apply an expired coupon at checkout.",
        path_type="negative",
        approved=True,
    )
    ws.repo.save_scenarios([sc])
    tc = TestCase(
        scenario_id=sc.id,
        title="Checkout rejects an expired coupon",
        steps=["Open the checkout page", "Enter the coupon code 'OLD-2020'", "Apply the coupon"],
        expected_result="The message 'Coupon expired' is shown",
        evaluation_status=EvaluationStatus.APPROVED,
        confidence=0.9,
    )
    ws.repo.save_test_cases([tc])
    return project, tc


def _coupon_datasets():
    from backend.agents.test_data_agent import TestCaseDataBatchResponse, TestCaseDataResponse

    return TestCaseDataBatchResponse(datasets=[
        TestCaseDataResponse(
            test_data={"coupon_code": f"OLD-{index:03d}"},
            targeted_validation_rule="Expired coupons are rejected.",
            # The accepted rows sit inside the first 5, the ones that get scripted.
            test_type="positive" if index in (3, 4) else "invalid",
        )
        for index in range(20)
    ])


class _TemplateLLM:
    """Returns a marker template; tags the one written for the accepted rows."""

    def __init__(self):
        self.prompts = []

    def generate(self, *, system, user, **kwargs):
        self.prompts.append(user)
        tag = "// accepted-template\n" if "accepts the supplied values" in user else ""
        return (
            "import { test, expect } from '@playwright/test';\n"
            "const BASE_URL = process.env.TARGET_URL || 'https://coupons.example.test';\n"
            f"{tag}"
            "test('__TEST_DATA_ID__ [__TEST_TYPE__] coupon', async ({ page }) => {\n"
            "  await page.goto(BASE_URL);\n"
            "  await page.getByLabel('Coupon').fill('__TEST_DATA_01__');\n"
            "  await expect(page.getByText('Coupon expired')).toBeVisible();\n"
            "});"
        )


def test_generate_playwright_script_adds_20_datasets_and_scripts_the_first_5():
    ws = WorkflowService()
    project, tc = _data_driven_case(ws)
    llm = _TemplateLLM()

    with mock.patch.object(LLMService, "structured_generate", return_value=_coupon_datasets()), \
         mock.patch.object(LLMService, "generate", side_effect=llm.generate):
        updated_tc = ws._generate_data_driven_script(
            project.id, ws.repo.get_scenario(tc.scenario_id).requirement_id, tc, "Playwright"
        )

    script = updated_tc.playwright_script
    assert len(updated_tc.test_data_sets) == 20
    assert [p["expected_outcome"] for p in updated_tc.test_data_profiles].count("accepted") == 2
    # One loop per outcome group, each with a single test body.
    assert script.count("test(") == 2
    assert "for (const row of datasets)" in script
    assert "for (const row of acceptedDatasets)" in script
    assert script.count("import { test, expect }") == 1
    assert all(f"OLD-{index:03d}" in script for index in range(5))
    assert "OLD-005" not in script
    assert all(f"TD-{tc.id.hex[:8].upper()}-{index:02d}" in script for index in range(1, 6))
    # Real steps reach the model, and the two valid rows get their own template.
    assert "Enter the coupon code" in llm.prompts[0]
    assert len(llm.prompts) == 2
    accepted_section = script.split("const acceptedDatasets")[1]
    assert accepted_section.count('{"coupon_code"') == 2
    assert "// accepted-template" in accepted_section
    saved = ws.repo.get_test_case(tc.id)
    assert saved.playwright_script == script


def test_generate_playwright_script_uses_read_only_evidence_and_repairs_once():
    evidence = {"pages": [{"url": "https://coupons.example.test/", "forms": [], "elements": []}]}

    class Inspector:
        def __init__(self):
            self.calls = []

        def inspect_project(self, project_id, test_cases, allow_invalid_login_probe):
            self.calls.append(allow_invalid_login_probe)
            return evidence

    inspector = Inspector()
    ws = WorkflowService(inspector=inspector)
    project, tc = _data_driven_case(ws, safe=True)
    llm = _TemplateLLM()
    issues = iter([["TypeScript compilation failed"], []])

    with mock.patch.object(LLMService, "structured_generate", return_value=_coupon_datasets()), \
         mock.patch.object(LLMService, "generate", side_effect=llm.generate), \
         mock.patch(
             "backend.services.workflow_service.validate_playwright_script",
             side_effect=lambda script, dom_context: next(issues),
         ):
        updated_tc = ws._generate_data_driven_script(
            project.id, ws.repo.get_scenario(tc.scenario_id).requirement_id, tc, "Playwright"
        )

    assert inspector.calls == [False]
    assert all("LIVE PAGE EVIDENCE" in prompt for prompt in llm.prompts)
    assert any("REPAIR FEEDBACK" in prompt for prompt in llm.prompts)
    assert all(f"TD-{tc.id.hex[:8].upper()}-{index:02d}" in updated_tc.playwright_script for index in range(1, 6))
    assert updated_tc.script_validation_status == "unverified"


def test_generate_playwright_script_uses_live_verified_generator_for_target_url():
    calls = []

    async def fake_generator(target_url, steps, test_title, username=None, password=None, **kwargs):
        calls.append((target_url, steps, test_title, username, password))
        return "import { test, expect } from '@playwright/test';\ntest('live', async () => {});"

    class FakeVaultService:
        def get_credentials(self, project_id):
            return "vault-user", "vault-pass"

    ws = WorkflowService(script_generator=fake_generator)
    project, tc = _data_driven_case(ws)

    with mock.patch("backend.services.vault_service.VaultService", FakeVaultService):
        updated_tc = ws.generate_playwright_script(project.id, tc.id)

    assert calls == [
        ("https://coupons.example.test", list(tc.steps), tc.title, "vault-user", "vault-pass")
    ]
    assert updated_tc.playwright_script.startswith("import { test, expect }")
    assert updated_tc.script_validation_status == "unverified"
    assert ws.repo.get_test_case(tc.id).playwright_script == updated_tc.playwright_script
    # The live path does not generate datasets.
    assert updated_tc.test_data_sets == []


def test_live_verified_generator_gets_an_object_key_resolver_and_unknown_keys_are_flagged():
    from backend.services.object_repository_matcher import ObjectKeyResolver
    from backend.services.object_repository_service import ObjectRepositoryService

    resolvers = []

    async def fake_generator(target_url, steps, test_title, username=None, password=None, **kwargs):
        resolvers.append(kwargs.get("object_resolver"))
        return "\n".join([
            "import { test, expect } from '@playwright/test';",
            "test('live', async ({ page }) => {",
            "  await (await orx(page, 'home.username')).fill('x');",
            "  await (await orx(page, 'home.ghost')).click();",
            "});",
        ])

    class FakeVaultService:
        def get_credentials(self, project_id):
            return "vault-user", "vault-pass"

    ws = WorkflowService(script_generator=fake_generator)
    project, tc = _data_driven_case(ws)
    objects = ObjectRepositoryService(project_repo=ws.repo)
    home = objects.create_page(project.id, "home", "/")
    objects.create_element(project.id, home.id, "username", "input", [{"strategy": "css", "value": "#user"}])

    with mock.patch("backend.services.vault_service.VaultService", FakeVaultService):
        updated_tc = ws.generate_playwright_script(project.id, tc.id)

    assert len(resolvers) == 1 and isinstance(resolvers[0], ObjectKeyResolver)
    assert updated_tc.script_validation_status == "unverified"
    assert updated_tc.script_validation_diagnostic == "Unknown object repository keys: home.ghost"


def _object_repository_settings(**overrides):
    from backend.config.settings import ObjectRepositoryConfig

    return ObjectRepositoryConfig(**overrides)


def test_live_verified_generator_gets_no_resolver_when_the_repository_is_empty_and_harvest_is_off():
    received = []

    async def fake_generator(target_url, steps, test_title, username=None, password=None, **kwargs):
        received.append(kwargs)
        return "import { test, expect } from '@playwright/test';\ntest('live', async () => {});"

    class FakeVaultService:
        def get_credentials(self, project_id):
            return None, None

    ws = WorkflowService(script_generator=fake_generator)
    project, tc = _data_driven_case(ws)

    with mock.patch("backend.services.vault_service.VaultService", FakeVaultService), \
         mock.patch(
             "backend.services.object_repository_service._settings",
             return_value=_object_repository_settings(harvest_enabled=False),
         ):
        updated_tc = ws.generate_playwright_script(project.id, tc.id)

    assert received == [{}]
    assert updated_tc.script_validation_diagnostic is None


def test_empty_repository_gets_a_harvesting_resolver_that_redacts_and_ingests():
    from backend.services.object_repository_matcher import ObjectKeyResolver
    from backend.services.object_repository_service import ObjectRepositoryService

    resolvers = []

    async def fake_generator(target_url, steps, test_title, username=None, password=None, **kwargs):
        resolvers.append(kwargs.get("object_resolver"))
        return "import { test, expect } from '@playwright/test';\ntest('live', async () => {});"

    ws = WorkflowService(script_generator=fake_generator)
    project, tc = _data_driven_case(ws)
    tc.test_data = {"coupon_code": "SECRET-COUPON"}
    ws.repo.save_test_cases([tc])

    with mock.patch("backend.services.vault_service.VaultService", _FakeVaultService), \
         mock.patch(
             "backend.services.object_repository_service._settings",
             return_value=_object_repository_settings(harvest_page_budget_ms=4000, harvest_max_pages=7),
         ):
        ws.generate_playwright_script(project.id, tc.id)

        resolver = resolvers[0]
        assert isinstance(resolver, ObjectKeyResolver)
        assert resolver.harvest is not None
        assert resolver.harvest_budget_seconds == 4.0 and resolver.max_pages == 7

        repository = resolver.harvest("/checkout", [
            {"element_type": "input", "label": "Coupon", "placeholder": "", "attributes": {"id": "coupon"},
             "locators": [{"strategy": "css", "value": "#coupon", "options": {}, "match_count": 1}]},
            {"element_type": "input", "label": "vault-user", "placeholder": "", "attributes": {},
             "locators": [{"strategy": "label", "value": "vault-user", "options": {}, "match_count": 1}]},
            {"element_type": "button", "label": "SECRET-COUPON", "placeholder": "", "attributes": {},
             "locators": [{"strategy": "role", "value": "button", "options": {"name": "SECRET-COUPON"}, "match_count": 1}]},
        ])

    stored = ObjectRepositoryService(project_repo=ws.repo).load(project.id)
    pages = stored.active_pages()
    assert [page.url_pattern for page in pages] == ["/checkout"]
    values = [loc.value for element in pages[0].active_elements() for loc in element.locators]
    assert values == ["#coupon"]
    assert [page.url_pattern for page in repository.active_pages()] == ["/checkout"]


def test_template_recorder_builds_a_resolver_per_recording_with_its_dataset_as_secrets():
    ws = WorkflowService(template_recorder=lambda **kwargs: None)
    project, _ = _data_driven_case(ws, safe=True)
    seen = []

    async def recorder(**kwargs):
        return "script"

    ws.template_recorder = recorder
    with mock.patch("backend.services.vault_service.VaultService", _FakeVaultService), \
         mock.patch.object(
             WorkflowService, "_object_key_resolver",
             side_effect=lambda project_id, secrets=None: seen.append(secrets),
         ):
        record = ws._live_template_recorder(project)
        record(sample_data={"coupon_code": "OLD-000"})
        record(sample_data={"coupon_code": "OLD-003"})

    assert seen == [["OLD-000"], ["OLD-003"]]


def test_generate_playwright_script_uses_saved_datasets_over_live_generator():
    async def fake_generator(*args, **kwargs):
        raise AssertionError("A case with saved datasets must not use the live generator")

    ws = WorkflowService(script_generator=fake_generator)
    project, tc = _data_driven_case(ws)
    requirement_id = ws.repo.get_scenario(tc.scenario_id).requirement_id
    llm = _TemplateLLM()

    with mock.patch.object(LLMService, "structured_generate", return_value=_coupon_datasets()), \
         mock.patch.object(LLMService, "generate", side_effect=llm.generate):
        ws.generate_test_data_for_test_case(project.id, requirement_id, tc.id)
        updated_tc = ws.generate_playwright_script(project.id, tc.id)

    script = updated_tc.playwright_script
    assert all(f"TD-{tc.id.hex[:8].upper()}-{index:02d}" in script for index in range(1, 6))
    assert all(f"OLD-{index:03d}" in script for index in range(5))
    assert ws.repo.get_test_case(tc.id).playwright_script == script


class _NoEvidenceInspector:
    def inspect_project(self, project_id, test_cases, allow_invalid_login_probe):
        return {"pages": []}


class _FakeVaultService:
    def get_credentials(self, project_id):
        return "vault-user", "vault-pass"


def test_safe_project_records_each_template_live_with_a_sample_dataset():
    calls = []

    async def fake_recorder(**kwargs):
        calls.append(kwargs)
        marker = kwargs["markers"]["coupon_code"]
        return (
            "import { test, expect } from '@playwright/test';\n"
            f"test('{kwargs['test_title']}', async ({{ page }}) => {{\n"
            "  await page.goto(BASE_URL);\n"
            f"  await page.locator('#coupon').fill('{marker}');\n"
            "  await expect(page.getByText('Coupon expired')).toBeVisible();\n"
            "});"
        )

    ws = WorkflowService(inspector=_NoEvidenceInspector(), template_recorder=fake_recorder)
    project, tc = _data_driven_case(ws, safe=True)
    requirement_id = ws.repo.get_scenario(tc.scenario_id).requirement_id

    with mock.patch.object(LLMService, "structured_generate", return_value=_coupon_datasets()), \
         mock.patch.object(
             LLMService, "generate",
             side_effect=AssertionError("templates must come from the live recording"),
         ), \
         mock.patch("backend.services.vault_service.VaultService", _FakeVaultService):
        ws.generate_test_data_for_test_case(project.id, requirement_id, tc.id)
        updated_tc = ws.generate_playwright_script(project.id, tc.id)

    # One recording per outcome group, each run with that group's first dataset.
    assert [call["sample_data"] for call in calls] == [
        {"coupon_code": "OLD-000"},
        {"coupon_code": "OLD-003"},
    ]
    assert all(call["markers"] == {"coupon_code": "__TEST_DATA_01__"} for call in calls)
    assert all(call["username"] == "vault-user" for call in calls)
    assert calls[0]["expected_result"] == tc.expected_result
    assert calls[0]["test_title"].startswith("__TEST_DATA_ID__ [__TEST_TYPE__]")

    script = updated_tc.playwright_script
    assert "const BASE_URL = process.env.TARGET_URL" in script
    assert script.count("page.locator('#coupon').fill(row.data[\"coupon_code\"])") == 2
    assert all(f"OLD-{index:03d}" in script for index in range(5))
    assert "__TEST_DATA_" not in script


def test_failed_live_recording_falls_back_to_page_evidence_template():
    async def failing_recorder(**kwargs):
        raise RuntimeError("browser crashed")

    ws = WorkflowService(inspector=_NoEvidenceInspector(), template_recorder=failing_recorder)
    project, tc = _data_driven_case(ws, safe=True)
    requirement_id = ws.repo.get_scenario(tc.scenario_id).requirement_id
    llm = _TemplateLLM()

    with mock.patch.object(LLMService, "structured_generate", return_value=_coupon_datasets()), \
         mock.patch.object(LLMService, "generate", side_effect=llm.generate), \
         mock.patch("backend.services.vault_service.VaultService", _FakeVaultService):
        ws.generate_test_data_for_test_case(project.id, requirement_id, tc.id)
        updated_tc = ws.generate_playwright_script(project.id, tc.id)

    assert len(llm.prompts) == 2
    assert "getByLabel('Coupon').fill(row.data[\"coupon_code\"])" in updated_tc.playwright_script


def test_unsafe_project_does_not_record_templates_live():
    async def unexpected_recorder(**kwargs):
        raise AssertionError("recording submits forms, so unsafe projects must not record")

    ws = WorkflowService(template_recorder=unexpected_recorder)
    project, tc = _data_driven_case(ws)
    requirement_id = ws.repo.get_scenario(tc.scenario_id).requirement_id
    llm = _TemplateLLM()

    with mock.patch.object(LLMService, "structured_generate", return_value=_coupon_datasets()), \
         mock.patch.object(LLMService, "generate", side_effect=llm.generate):
        ws.generate_test_data_for_test_case(project.id, requirement_id, tc.id)
        updated_tc = ws.generate_playwright_script(project.id, tc.id)

    assert len(llm.prompts) == 2
    assert updated_tc.playwright_script.count("test(") == 2


def test_run_execution_and_stream_via_langgraph(mock_llm_service, fake_playwright_runner):
    ws = WorkflowService()
    project = ws.repo.create_project("LangGraph Project", "Testing", target_url="https://langgraph.example.com")
    req = ws.repo.create_requirement(project.id, "Req", "Desc", "high", "finance")

    sc = Scenario(requirement_id=req.id, scenario_name="Valid Login", description="desc", approved=True)
    ws.repo.save_scenarios([sc])

    tc = TestCase(
        scenario_id=sc.id,
        title="Verify Login",
        steps=["Step 1"],
        expected_result="LoggedIn",
        evaluation_status=EvaluationStatus.APPROVED,
        confidence=0.9,
        playwright_script="await page.goto('/')"
    )
    ws.repo.save_test_cases([tc])

    # Execute and capture event stream
    with mock.patch("backend.agents.execution_agent.PlaywrightRunner", return_value=fake_playwright_runner):
        run_execution_and_stream(ws, project.id, tc.id)

    # Check execution results stored in database
    results = ws.repo.get_execution_results(project.id)
    assert len(results) == 1, active_execution_events[str(tc.id)][-1]
    assert results[0].status.value == "passed"
    # Spec 0001, AC-4: the run used and saved the project snapshot, and the
    # runner got TARGET_URL from it (captured here because no caller passed one).
    assert results[0].project_config_snapshot["target_url"] == "https://langgraph.example.com"
    assert fake_playwright_runner.calls[-1]["target_url"] == "https://langgraph.example.com"

    # Spec 0011: the stream reports the self healing outcome once, and the
    # final event carries it for the live indicator.
    events = active_execution_events[str(tc.id)]
    healing_events = [e for e in events if e["status"] == "Self Healing" and "healing" in e]
    assert len(healing_events) == 1
    assert healing_events[0]["healing"]["outcome"] == "not_needed"
    assert events[-1]["status"] == "Completed" and events[-1]["healing"]["outcome"] == "not_needed"


def _single_run_case(ws):
    project = ws.repo.create_project("Run", "Testing", target_url="https://run.example.com")
    req = ws.repo.create_requirement(project.id, "Req", "Desc", "high", "finance")
    sc = Scenario(requirement_id=req.id, scenario_name="Login", description="desc", approved=True)
    ws.repo.save_scenarios([sc])
    tc = TestCase(scenario_id=sc.id, title="Verify Login", steps=["Step 1"], expected_result="In",
                  evaluation_status=EvaluationStatus.APPROVED, playwright_script="await page.goto('/')")
    ws.repo.save_test_cases([tc])
    return project, tc


def _activity(tc):
    return [event["activity"] for event in active_execution_events[str(tc.id)] if "activity" in event]


def test_single_run_streams_the_steps_of_its_agents(mock_llm_service, fake_playwright_runner):
    ws = WorkflowService()
    project, tc = _single_run_case(ws)
    with mock.patch("backend.agents.execution_agent.PlaywrightRunner", return_value=fake_playwright_runner):
        run_execution_and_stream(ws, project.id, tc.id)

    steps = _activity(tc)
    assert [step["seq"] for step in steps] == list(range(1, len(steps) + 1))
    messages = [f"{step['agent']}: {step['message']}" for step in steps]
    assert messages[0].startswith("Test Runner: Running 1 script(s) in Playwright: 1 lines")
    assert messages[1].startswith('Test Runner: "Verify Login": passed in 1.5 s')
    assert messages[-1].startswith("Report Writer: Report ready: 1/1 passed (100%)")
    assert not any("Failure Analyst" in message or "Self Healer" in message for message in messages)
    assert active_execution_events[str(tc.id)][-1]["status"] == "Completed"


def test_failed_run_explains_triage_without_the_error_text_or_ids(mock_llm_service):
    from backend.services.llm import LLMServiceError
    from backend.services.playwright_runner import PlaywrightRunResult
    from backend.tests.conftest import FakePlaywrightRunner

    ws = WorkflowService()
    project, tc = _single_run_case(ws)
    runner = FakePlaywrightRunner(PlaywrightRunResult(status="failed", duration_seconds=2.0, error_message="secret-value missing"))
    with mock.patch("backend.agents.execution_agent.PlaywrightRunner", return_value=runner), \
         mock.patch.object(LLMService, "structured_generate", side_effect=LLMServiceError("sk-secret rejected")):
        run_execution_and_stream(ws, project.id, tc.id)

    steps = _activity(tc)
    text = " | ".join(f"{step['agent']}: {step['message']}" for step in steps)
    assert 'Failure Analyst: "Verify Login": the LLM analysis failed' in text
    assert "Self Healer: The failure analysis could not run" in text
    assert "Bug Reporter: " in text and "Report Writer: The LLM summary failed" in text
    assert not any(step["ai"] for step in steps)
    for hidden in ("secret", str(tc.id), str(project.id)):
        assert hidden not in text


def test_script_issues_ignore_unobserved_locators_but_catch_placeholders():
    """Live failure: repairing against login-page-only evidence produced
    locator('// TODO: locator for FirstName field') in every test."""
    evidence = {"pages": [{"url": "https://app.example.test/", "forms": [], "elements": []}]}
    unobserved = ["Selector locator '#first-name' is not uniquely observed"]

    with mock.patch(
        "backend.services.workflow_service.validate_playwright_script",
        return_value=unobserved,
    ):
        good = WorkflowService._script_issues("await page.locator('#first-name').fill('A');", evidence)
        bad = WorkflowService._script_issues(
            "await page.locator('// TODO: locator for FirstName field').fill('A');", evidence
        )

    assert good == []
    assert len(bad) == 1 and "TODO" in bad[0]
    # Placeholders are caught even when no page evidence was collected.
    assert WorkflowService._script_issues("page.getByText('TODO confirm text')", None)
    assert WorkflowService._script_issues("page.locator('//button')", None) == []


def test_script_issues_catch_scripts_that_cannot_test_the_app():
    """Live failure: page.locator('getByLabel') timed out in every checkout test."""
    good = (
        "test('checkout', async ({ page }) => {\n"
        "  await page.getByLabel('First Name').fill('A');\n"
        "  await page.locator('#continue').click();\n"
        "  await expect(page.getByText('Thank you')).toBeVisible();\n"
        "});"
    )
    assert WorkflowService._script_issues(good, None) == []

    def issues(snippet):
        return " ".join(WorkflowService._script_issues(snippet, None))

    assert "method name" in issues("await page.locator('getByLabel').fill('A');")
    assert "method name" in issues("await page.locator(\"page.getByRole('button')\").click();")
    assert "selector string" in issues("await page.click('#continue');")
    assert "on purpose" in issues("expect(false).toBeTruthy();")
    assert "on purpose" in issues("test.skip(true, 'locator not observed');")
    assert "waitForTimeout" in issues("await page.waitForTimeout(3000);")
    assert "does not assert" in issues("test('x', async ({ page }) => { await page.goto('/'); });")


def test_live_verified_generator_gets_the_site_content():
    """Spec 0025: recording gets at most 3,000 characters of site content, as untrusted data."""
    from backend.services.site_content_service import SiteContent, SitePage

    received = []

    async def fake_generator(target_url, steps, test_title, username=None, password=None, **kwargs):
        received.append(kwargs.get("site_content", ""))
        return "import { test, expect } from '@playwright/test';\ntest('live', async () => {});"

    class FakeVaultService:
        def get_credentials(self, project_id):
            return "vault-user", "vault-pass"

    class StubSiteContent:
        def read(self, project, test_cases):
            return SiteContent(pages=[SitePage(url=project.target_url, names=[f"Coupon {i}" for i in range(900)])])

    ws = WorkflowService(script_generator=fake_generator, site_content=StubSiteContent())
    project, tc = _data_driven_case(ws)

    with mock.patch("backend.services.vault_service.VaultService", FakeVaultService):
        ws.generate_playwright_script(project.id, tc.id)

    assert received[0].count("<<<UNTRUSTED_SITE_CONTENT>>>") == 1
    body = received[0].split("<<<UNTRUSTED_SITE_CONTENT>>>\n", 1)[1]
    assert "Coupon 0" in body and len(body) <= 3_100


class _ScriptJudge:
    """Scores every script it sees, and counts the calls (spec 0028)."""

    def __init__(self, score):
        self.score, self.calls = score, 0

    def structured_generate(self, *, user, response_model, **kwargs):
        from backend.services.quality_refinement.engine import _JudgeBatch, _JudgeResult

        self.calls += 1
        return _JudgeBatch(results=[_JudgeResult(item_number=1, score=self.score, gaps=["Assert the cart badge"])])


class _NoVault:
    def get_credentials(self, project_id):
        return None, None


RECORDED = "import { test, expect } from '@playwright/test';\ntest('live', async () => {});"


async def _recorder(target_url, steps, test_title, username=None, password=None, **kwargs):
    return RECORDED


class _ScoresJudge:
    """Gives the scores in turn, one per judge call (spec 0028)."""

    def __init__(self, *scores):
        self.scores, self.calls = list(scores), 0

    def structured_generate(self, *, user, response_model, **kwargs):
        from backend.services.quality_refinement.engine import _JudgeBatch, _JudgeResult

        self.calls += 1
        return _JudgeBatch(results=[_JudgeResult(item_number=1, score=self.scores.pop(0), gaps=["Assert the badge"])])


class _PassedTrial:
    """The recorded script passed its trial; each refined one passes or not, as told."""

    def __init__(self, refined_passes):
        self.refined_passes, self.tried = refined_passes, []

    def check(self, project, requirement, test_case, started):
        set_result(test_case, ScriptValidationStatus.VALIDATED, 1)

    def passes(self, project, test_case, script, started):
        self.tried.append(script)
        # The trial runs the candidate, never the test case's own script.
        assert test_case.playwright_script == RECORDED
        return self.refined_passes


class _Rewriter:
    def __init__(self):
        self.calls = 0

    def generate(self, *, system, user, **kwargs):
        self.calls += 1
        return f"```ts\n{REFINED}\n```"


REFINED = (
    "import { test, expect } from '@playwright/test';\n"
    "test('live', async ({ page }) => { await expect(page.getByTestId('badge')).toHaveText('1'); });"
)


def _recorded_refinement(judge, trial):
    from backend.services.quality_refinement import QualityRefinementService

    rewriter = _Rewriter()
    ws = WorkflowService(
        script_generator=_recorder, trial_service=trial, script_refine_llm=rewriter,
        quality_refiner=QualityRefinementService(judge, enabled=True, target_score=95, max_iterations=3, min_gain=1),
    )
    project, tc = _data_driven_case(ws)
    with mock.patch("backend.services.vault_service.VaultService", _NoVault):
        return ws, rewriter, ws.generate_playwright_script(project.id, tc.id)


def test_a_verified_recorded_script_is_refined_and_the_rewrite_kept_once_its_trial_passes():
    """Spec 0028, AC-8a: a rewrite that scores higher and passes its own trial run replaces the recording."""
    from backend.models.quality import StopReason

    trial = _PassedTrial(refined_passes=True)
    ws, rewriter, updated = _recorded_refinement(_ScoresJudge(74, 96), trial)

    assert rewriter.calls == 1 and trial.tried == [REFINED]
    assert updated.playwright_script == REFINED
    assert updated.script_validation_status == ScriptValidationStatus.VALIDATED
    report = updated.script_quality_report
    assert (report.initial_score, report.final_score, report.best_iteration) == (74, 96, 1)
    assert report.stopped_reason == StopReason.TARGET_REACHED
    stored = ws.repo.get_test_case(updated.id)
    assert stored.playwright_script == REFINED and stored.script_quality_report.final_score == 96


def test_a_rewrite_that_fails_its_trial_run_is_never_saved():
    from backend.models.quality import StopReason

    trial = _PassedTrial(refined_passes=False)
    ws, _, updated = _recorded_refinement(_ScoresJudge(74, 96), trial)

    assert trial.tried == [REFINED]
    assert updated.playwright_script == RECORDED
    report = updated.script_quality_report
    assert (report.initial_score, report.final_score, report.best_iteration) == (74, 74, 0)
    assert report.stopped_reason == StopReason.NO_IMPROVEMENT
    assert report.rounds[1].accepted is False and "failed its trial run" in report.rounds[1].gaps[0]


def test_a_rewrite_that_scores_no_higher_is_never_tried_on_the_site():
    trial = _PassedTrial(refined_passes=True)
    _, _, updated = _recorded_refinement(_ScoresJudge(74, 74), trial)

    assert trial.tried == []
    assert updated.playwright_script == RECORDED and updated.script_quality_report.final_score == 74


def test_a_recorded_script_is_scored_but_kept_exactly_as_recorded():
    """Spec 0028, AC-8a: a recording that did not pass a trial (conftest turns
    trials off) has nothing to check a rewrite against: one judge call, no
    refine call, the script unchanged."""
    from backend.models.quality import StopReason
    from backend.services.quality_refinement import QualityRefinementService

    judge = _ScriptJudge(82)
    ws = WorkflowService(script_generator=_recorder, quality_refiner=QualityRefinementService(judge, enabled=True))
    project, tc = _data_driven_case(ws)

    with mock.patch("backend.services.vault_service.VaultService", _NoVault), \
         mock.patch.object(LLMService, "generate", side_effect=AssertionError("a recorded script is never rewritten")):
        updated = ws.generate_playwright_script(project.id, tc.id)

    assert judge.calls == 1
    assert updated.playwright_script == RECORDED
    report = updated.script_quality_report
    assert (report.initial_score, report.final_score, report.best_iteration) == (82, 82, 0)
    assert report.stopped_reason == StopReason.SCORE_ONLY
    assert report.remaining_gaps == ["Assert the cart badge"]
    assert ws.repo.get_test_case(tc.id).script_quality_report.final_score == 82


def test_a_recorded_script_at_the_target_says_so_and_a_judge_failure_never_blocks_the_save():
    from backend.models.quality import StopReason
    from backend.services.quality_refinement import QualityRefinementService

    ws = WorkflowService(script_generator=_recorder, quality_refiner=QualityRefinementService(_ScriptJudge(97), enabled=True))
    project, tc = _data_driven_case(ws)
    with mock.patch("backend.services.vault_service.VaultService", _NoVault):
        updated = ws.generate_playwright_script(project.id, tc.id)
    assert updated.script_quality_report.stopped_reason == StopReason.TARGET_REACHED

    class BrokenJudge:
        def structured_generate(self, **kwargs):
            raise RuntimeError("provider down")

    ws.quality_refiner = QualityRefinementService(BrokenJudge(), enabled=True)
    with mock.patch("backend.services.vault_service.VaultService", _NoVault):
        again = ws.generate_playwright_script(project.id, tc.id)
    assert again.playwright_script == RECORDED
    # The old report described the earlier script, so it is cleared.
    assert again.script_quality_report is None
    assert ws.repo.get_test_case(tc.id).script_quality_report is None


def test_a_recorded_script_is_not_scored_with_refinement_off():
    """conftest turns refinement off: no judge call, no report."""
    judge = _ScriptJudge(50)
    from backend.services.quality_refinement import QualityRefinementService

    ws = WorkflowService(script_generator=_recorder, quality_refiner=QualityRefinementService(judge))
    project, tc = _data_driven_case(ws)
    with mock.patch("backend.services.vault_service.VaultService", _NoVault):
        updated = ws.generate_playwright_script(project.id, tc.id)
    assert judge.calls == 0 and updated.script_quality_report is None
