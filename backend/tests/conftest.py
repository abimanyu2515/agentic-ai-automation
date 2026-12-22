"""
Shared fixtures for backend/tests/. pytest auto-discovers this file for
every test in this directory - anything used by more than one test file
belongs here, not copy-pasted into each one.
"""

import os
import tempfile
from pathlib import Path

# Set before the app loads its settings, so tests never use the key in .env.
os.environ["BETTER_AUTH_SECRET"] = "test-only-better-auth-secret-0123456789abcdef"
# A fresh vault key each run, so no Fernet key is written in the source.
from cryptography.fernet import Fernet
os.environ["VAULT_ENCRYPTION_KEY"] = Fernet.generate_key().decode()

import pytest
from dotenv import load_dotenv


def use_local_test_services(env) -> None:
    """Spec 0026, AC-20: tests never reach Supabase, whatever .env says. They use
    TEST_DATABASE_URL (a local PostgreSQL) when it is set, else the SQLite
    fallback. Raises ValueError when TEST_DATABASE_URL is a Supabase address."""
    from sqlalchemy.engine import make_url

    test_url = (env.get("TEST_DATABASE_URL") or "").strip()
    if test_url:
        host = (make_url(test_url).host or "").lower().rstrip(".")
        if host.endswith(("supabase.co", "supabase.com")):
            raise ValueError(
                "TEST_DATABASE_URL points at Supabase. Tests change data, so they only run on a "
                "local PostgreSQL. Change it, or remove it to use SQLite."
            )
        env["REPOSITORY_PROVIDER"] = "postgres"
        env["DATABASE_URL"] = test_url
    else:
        env["REPOSITORY_PROVIDER"] = "json"
        # Nothing listens here: a test that switches the provider must not find a real server.
        env["DATABASE_URL"] = "postgresql+psycopg2://tests@127.0.0.1:1/no_test_database"
    env["STORAGE_PROVIDER"] = "local"
    # Set but empty, so loading .env later can't fill them in.
    env["SUPABASE_URL"] = ""
    env["SUPABASE_SECRET_KEY"] = ""
    # No test calls TinyFish with a real key (spec 0025).
    env["TINYFISH_API_KEY"] = ""


# Only to read TEST_DATABASE_URL. Runs before anything imports the settings.
load_dotenv()
try:
    use_local_test_services(os.environ)
except ValueError as exc:
    pytest.exit(str(exc), returncode=4)
# The fallback file of this run only, never the developer's local_fallback.db.
_store_folder = tempfile.TemporaryDirectory(prefix="agentic-tests-", ignore_cleanup_errors=True)
os.environ["SQLITE_FALLBACK_URL"] = f"sqlite:///{Path(_store_folder.name, 'fallback.db').as_posix()}"

from backend.repository import (
    accessibility_repository, bug_report_repository, chat_repository, feedback_repository, golden_repository,
    healing_digest_repository, healing_run_store, project_repository, script_heal_store, visual_repository,
)
from backend.services import report_service, vault_service, workspace_paths

# The same for the JSON stores and the saved passwords: each store reads its path
# constant when it is created, so this must run before any test imports the app.
for _module, _name in (
    (accessibility_repository, "ACCESSIBILITY_STORE_PATH"),
    (bug_report_repository, "BUG_REPORT_STORE_PATH"),
    (chat_repository, "CHAT_STORE_PATH"),
    (feedback_repository, "FEEDBACK_STORE_PATH"),
    (golden_repository, "GOLDEN_STORE_PATH"),
    (healing_digest_repository, "HEALING_DIGEST_STORE_PATH"),
    (healing_run_store, "HEALING_RUN_STORE_PATH"),
    (project_repository, "STORE_PATH"),
    (script_heal_store, "SCRIPT_HEAL_STORE_PATH"),
    (visual_repository, "VISUAL_STORE_PATH"),
    (vault_service, "VAULT_PATH"),
    (workspace_paths, "RUN_FILES_ROOT"),
    (report_service, "PUBLIC_ARTIFACTS_ROOT"),
):
    setattr(_module, _name, Path(_store_folder.name, getattr(_module, _name).name))

from backend.repository.token_usage_store import InMemoryTokenUsageStore
from backend.services.token_usage_service import TokenUsageService, set_token_usage_service

from backend.agents.evaluation_agent import _EvaluationBatch, _TestCaseEvaluation
from backend.agents.scenario_agent import _GeneratedScenario, _GeneratedScenarioBatch
from backend.agents.test_case_agent import TestCaseListResponse, TestCaseResponse
from backend.services.playwright_runner import PlaywrightRunResult

_CANNED_PLAYWRIGHT_CODE = """import { test, expect } from "@playwright/test";

test("Verify: Valid Login", async ({ page }) => {
  // Step 1: Navigate to the login page
  await page.goto("/login");
  // Step 2: Enter valid credentials - locator is a best guess, no real page to inspect yet
  await page.getByLabel("Username").fill("testuser");
  await page.getByLabel("Password").fill("correct-password");
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page.getByText("Welcome")).toBeVisible();
});
"""


class StubLLMService:
    """Test double for LLMService - never touches litellm.

    structured_generate() is keyed by response_model, so one stub can
    serve multiple JSON-based agents in a single graph-level test, each
    expecting a different schema back.

    generate() has no response_model to key off (PlaywrightAgent's output
    is plain code, not a validated schema) - it just returns a single
    canned string, since only one agent currently uses this method."""

    def __init__(self, responses: dict[type, object] | None = None, generate_response: str | None = None):
        self._responses = responses or {}
        self._generate_response = generate_response if generate_response is not None else _CANNED_PLAYWRIGHT_CODE

    def structured_generate(self, *, user, response_model, **kwargs):
        try:
            return self._responses[response_model]
        except KeyError:
            raise AssertionError(
                f"StubLLMService has no canned response for {response_model.__name__} - "
                f"add one when constructing the stub for this test"
            )

    def generate(self, *, system, user, **kwargs) -> str:
        return self._generate_response


class FakePlaywrightRunner:
    """Test double for PlaywrightRunner - never touches npx/subprocess.
    Returns the same canned result for every call by default; construct
    with result_map={run_id: PlaywrightRunResult} for per-test-case
    control when a test needs different outcomes for different scripts."""

    def __init__(self, default_result: PlaywrightRunResult | None = None, result_map: dict[str, PlaywrightRunResult] | None = None):
        self._default = default_result or PlaywrightRunResult(status="passed", duration_seconds=1.5)
        self._result_map = result_map or {}
        self.calls: list[dict] = []  # the keyword arguments of each run, e.g. target_url

    def run(
        self,
        script: str,
        run_id: str,
        project_id: str | None = None,
        **kwargs,
    ) -> PlaywrightRunResult:
        self.calls.append({"run_id": run_id, "project_id": project_id, **kwargs})
        return self._result_map.get(run_id, self._default)


class HeldRunFileWorker:
    """Never uploads: a background thread would outlive its test."""

    def start(self) -> None:
        pass

    def enqueue(self, file_id) -> None:
        pass

    def shutdown(self) -> None:
        pass


@pytest.fixture(autouse=True)
def held_run_file_uploads():
    from backend.services.run_file_worker import set_run_file_worker

    set_run_file_worker(HeldRunFileWorker())
    yield
    set_run_file_worker(None)


@pytest.fixture(scope="session", autouse=True)
def sqlite_fallback_tables():
    """Startup creates the fallback's tables, and most tests never run startup."""
    import backend.database.db_models  # noqa: F401  (registers the tables)
    from backend.database.db import Base, engine

    if engine.dialect.name == "sqlite":
        Base.metadata.create_all(engine)
    yield
    engine.dispose()


@pytest.fixture
def canned_scenario_batch() -> _GeneratedScenarioBatch:
    return _GeneratedScenarioBatch(
        scenarios=[
            _GeneratedScenario(
                scenario_name="Valid Login",
                description="User logs in with correct username and password",
                priority="high",
                path_type="happy_path",
            ),
            _GeneratedScenario(
                scenario_name="Invalid Login",
                description="User attempts login with an incorrect password",
                priority="medium",
                path_type="negative",
            ),
            _GeneratedScenario(
                scenario_name="Empty Password",
                description="User submits the login form with an empty password field",
                priority="low",
                path_type="edge_case",
            ),
        ]
    )


def _canned_test_case_batch() -> TestCaseListResponse:
    return TestCaseListResponse(
        test_cases=[
            TestCaseResponse(
                scenario_number=1,
                title="Verify: Valid Login",
                preconditions=["Application is running"],
                steps=["Execute scenario: Valid Login"],
                expected_result="System behaves correctly for 'Valid Login'",
            ),
            TestCaseResponse(
                scenario_number=2,
                title="Verify: Invalid Login",
                preconditions=["Application is running"],
                steps=["Execute scenario: Invalid Login"],
                expected_result="System behaves correctly for 'Invalid Login'",
            ),
            TestCaseResponse(
                scenario_number=3,
                title="Verify: Empty Password",
                preconditions=["Application is running"],
                steps=["Execute scenario: Empty Password"],
                expected_result="System behaves correctly for 'Empty Password'",
            ),
        ]
    )

@pytest.fixture
def canned_evaluation_batch(canned_scenario_batch: _GeneratedScenarioBatch) -> _EvaluationBatch:
    return _EvaluationBatch(
        evaluations=[
            _TestCaseEvaluation(test_case_number=i, relevance=0.9, completeness=0.9, reason="Looks solid")
            for i in range(1, len(canned_scenario_batch.scenarios) + 1)
        ]
    )


@pytest.fixture
def stub_llm_service(
    canned_scenario_batch: _GeneratedScenarioBatch,
    canned_evaluation_batch: _EvaluationBatch,
) -> StubLLMService:
    from backend.agents.requirement_analyst_agent import RequirementEnrichment
    from backend.agents.backlog_creation_agent import UserStoryResponse, EpicResponse, FeatureBlock, StoryBlock
    from backend.agents.qa_story_analyzer_agent import TestingContextResponse, TestStrategyDetails, TestScopeDetails, RiskItem
    from backend.agents.automation_orchestrator_agent import OrchestrationResponse

    return StubLLMService(
        responses={
            _GeneratedScenarioBatch: canned_scenario_batch,
            TestCaseListResponse: _canned_test_case_batch(),
            _EvaluationBatch: canned_evaluation_batch,
            RequirementEnrichment: RequirementEnrichment(
                title="Enriched Requirement Title",
                description="This is an enriched requirement description detailing the full flow.",
                priority="high",
                business_domain="Finance"
            ),
            UserStoryResponse: UserStoryResponse(
                user_story="As a financial user, I want to perform a login so that I can access my accounts.",
                acceptance_criteria=["Verify successful login redirects to dashboard.", "Verify error message on incorrect password."]
            ),
            EpicResponse: EpicResponse(
                title="Canned Epic Title",
                description="Canned Epic Description",
                features=[
                    FeatureBlock(
                        title="Canned Feature Title",
                        description="Canned Feature Description",
                        user_stories=[
                            StoryBlock(
                                title="Canned User Story Title",
                                description="As a user, I want to authenticate, so that I can see the dashboard.",
                                acceptance_criteria=["AC 1", "AC 2"]
                            )
                        ]
                    )
                ]
            ),
            TestingContextResponse: TestingContextResponse(
                risk_analysis=[
                    RiskItem(area="canned risk", risk_level="low", mitigation="canned mitigation")
                ],
                test_strategy=TestStrategyDetails(approach="standard automation", environment="QA"),
                test_scope=TestScopeDetails(in_scope=["auth"], out_scope=[]),
                coverage_suggestions=["verify correct logins"]
            ),
            OrchestrationResponse: OrchestrationResponse(
                test_case_title="Verify: Valid Login",
                execution_type="UI Automation",
                reason="Canned orchestration routing"
            )
        },
        generate_response=_CANNED_PLAYWRIGHT_CODE,
    )


@pytest.fixture
def fake_playwright_runner() -> FakePlaywrightRunner:
    return FakePlaywrightRunner()

@pytest.fixture
def mock_llm_service(stub_llm_service):
    import unittest.mock as mock
    from backend.services.llm import LLMService
    with mock.patch.object(LLMService, "structured_generate", side_effect=stub_llm_service.structured_generate) as m1, \
         mock.patch.object(LLMService, "generate", side_effect=stub_llm_service.generate) as m2:
        yield stub_llm_service

@pytest.fixture(autouse=True)
def token_usage_service(tmp_path):
    """Every test records LLM token usage into memory, never into
    backend/database/token_usage.jsonl. Tests that care read it from here."""
    service = TokenUsageService(
        store=InMemoryTokenUsageStore(),
        settings_path=tmp_path / "token_usage_settings.json",
        async_writes=False,
    )
    set_token_usage_service(service)
    yield service
    set_token_usage_service(None)


class OfflineAnalysisLLM:
    """The default log analyser LLM in tests: fails fast, never touches litellm.
    LogAnalysisService then takes its documented fallback path."""

    def structured_generate(self, *, user, response_model, **kwargs):
        raise RuntimeError("No LLM in tests: inject a StubLLMService into LogAnalysisService")


@pytest.fixture(autouse=True)
def offline_log_analysis():
    """Batch and webhook runs triage failures with LogAnalysisService. Unless a
    test injects an LLM, its default LLM is OfflineAnalysisLLM, so no test calls
    a live provider. Restores by hand for the reason given in webhook_secrets."""
    from backend.services.log_analysis_service import LogAnalysisService

    original = LogAnalysisService.__dict__["llm_service"]

    def offline(self):
        if self._llm_service is None:
            self._llm_service = OfflineAnalysisLLM()
        return self._llm_service

    LogAnalysisService.llm_service = property(offline)
    yield
    LogAnalysisService.llm_service = original


class RecordingFailureAnalysisQueue:
    """Spec 0024: stands in for the failure analysis queue. It records what
    was queued and runs nothing, so no test starts background analyses or the
    startup sweep. A test that needs the real queue builds a FailureAnalysisQueue."""

    def __init__(self):
        self.enqueued = []

    def enqueue(self, project_id, execution_id):
        if execution_id in self.enqueued:
            return False
        self.enqueued.append(execution_id)
        return True

    def is_in_flight(self, execution_id):
        return execution_id in self.enqueued

    def count_in_flight(self, execution_ids):
        return sum(1 for execution_id in set(execution_ids) if execution_id in self.enqueued)

    def shutdown(self):
        pass

    def sweep_pending(self, repo=None):
        return 0, 0

    def start_sweep(self):
        return None


@pytest.fixture(autouse=True)
def failure_analysis_queue():
    """Every test gets a RecordingFailureAnalysisQueue. Restored by hand, like
    offline_log_analysis."""
    from backend.services import failure_analysis_queue as module

    previous = module._queue
    queue = RecordingFailureAnalysisQueue()
    module.set_failure_analysis_queue(queue)
    try:
        yield queue
    finally:
        module.set_failure_analysis_queue(previous)


@pytest.fixture(autouse=True)
def offline_accessibility_enrichment():
    """Spec 0021, AC-4: unless a test injects an LLM, AccessibilityService uses
    OfflineAnalysisLLM, so enrichment takes its axe fallback and no test calls a
    live provider. Restored by hand, like offline_log_analysis."""
    from backend.services.accessibility_service import AccessibilityService

    original = AccessibilityService.__dict__["llm_service"]

    def offline(self):
        if self._llm_service is None:
            self._llm_service = OfflineAnalysisLLM()
        return self._llm_service

    AccessibilityService.llm_service = property(offline)
    yield
    AccessibilityService.llm_service = original


@pytest.fixture(autouse=True)
def offline_bug_reports(request):
    """Every test gets an empty in memory bug report store, and BugReportService's
    default LLM is OfflineAnalysisLLM, so drafting takes its deterministic fallback
    unless a test injects an LLM. Yields the store for tests that inspect it.
    test_llm_roles keeps the real default, since it checks that default's role
    and never drafts."""
    from backend.repository.bug_report_repository import (
        InMemoryBugReportRepository,
        set_bug_report_repository,
    )
    from backend.services.bug_report_service import BugReportService

    store = InMemoryBugReportRepository()
    set_bug_report_repository(store)
    original = BugReportService.__dict__["llm_service"]
    keep_real_llm = request.module.__name__.endswith("test_llm_roles")

    def offline(self):
        if self._llm_service is None:
            self._llm_service = OfflineAnalysisLLM()
        return self._llm_service

    if not keep_real_llm:
        BugReportService.llm_service = property(offline)
    yield store
    BugReportService.llm_service = original
    set_bug_report_repository(None)


@pytest.fixture(autouse=True)
def offline_accessibility_reports():
    """Every test gets an empty in memory accessibility report store (spec 0021), so
    graph runs never write reports to the dev database. Yields the store."""
    from backend.repository.accessibility_repository import (
        InMemoryAccessibilityReportRepository,
        set_accessibility_repository,
    )

    store = InMemoryAccessibilityReportRepository()
    set_accessibility_repository(store)
    yield store
    set_accessibility_repository(None)


@pytest.fixture(autouse=True)
def offline_healing_runs():
    """Every test gets an empty in memory healing run store (spec 0011), so runs
    started in tests never show up in the dev Execution Workspace. Yields the store."""
    from backend.repository.healing_run_store import InMemoryHealingRunStore, set_healing_run_store

    store = InMemoryHealingRunStore()
    set_healing_run_store(store)
    yield store
    set_healing_run_store(None)


@pytest.fixture(autouse=True)
def offline_visual_store(tmp_path):
    """Every test gets an empty in memory visual regression store (spec 0013) and
    an image folder under tmp_path, so no test writes baselines to the dev
    database or the real artifacts folder. Yields the store.

    Sets and restores the override by hand instead of using `monkeypatch`: an
    autouse fixture that requests `monkeypatch` makes it set up before every
    module fixture, so its undo runs last and can bring back a value a module
    fixture already restored (this leaked test_api's temporary repository)."""
    from backend.repository.visual_repository import InMemoryVisualRepository, set_visual_repository
    from backend.services import visual_regression_service

    store = InMemoryVisualRepository()
    set_visual_repository(store)
    previous_override = visual_regression_service.DEFAULT_STORAGE_OVERRIDE
    visual_regression_service.DEFAULT_STORAGE_OVERRIDE = tmp_path / "visual"
    try:
        yield store
    finally:
        visual_regression_service.DEFAULT_STORAGE_OVERRIDE = previous_override
        set_visual_repository(None)


@pytest.fixture(autouse=True)
def offline_public_artifacts(tmp_path):
    """Published run screenshots go under tmp_path, never the real artifacts
    folder. Restores by hand for the reason given in `offline_visual_store`."""
    from backend.services import artifact_manager

    previous = artifact_manager.PUBLIC_ARTIFACTS_ROOT
    artifact_manager.PUBLIC_ARTIFACTS_ROOT = tmp_path / "public-artifacts"
    try:
        yield artifact_manager.PUBLIC_ARTIFACTS_ROOT
    finally:
        artifact_manager.PUBLIC_ARTIFACTS_ROOT = previous


# ---------------------------------------------------------------- spec 0009: users, roles, and secrets

TEST_WORKSPACE_SECRET = "test-workspace-secret"
TEST_JIRA_SECRET = "test-jira-secret"


@pytest.fixture(autouse=True)
def webhook_secrets():
    """Both webhook secrets are set for every test, so the machine routes
    behave as configured. Tests of the unset case clear one with monkeypatch.
    This restores by hand on purpose: an autouse fixture that requests
    `monkeypatch` makes it set up first and tear down last, which undoes
    other fixtures' restores (for example a swapped project repository)."""
    from backend.config.settings import get_settings

    webhooks = get_settings().webhooks
    saved = (webhooks.workspace_secret, webhooks.jira_secret)
    webhooks.workspace_secret, webhooks.jira_secret = TEST_WORKSPACE_SECRET, TEST_JIRA_SECRET
    yield webhooks
    webhooks.workspace_secret, webhooks.jira_secret = saved


@pytest.fixture
def webhook_headers():
    """`webhook_headers()` for the workspace, `webhook_headers("jira")` for Jira."""
    def headers(caller: str = "workspace") -> dict[str, str]:
        secret = TEST_JIRA_SECRET if caller == "jira" else TEST_WORKSPACE_SECRET
        return {"X-Webhook-Secret": secret}
    return headers


@pytest.fixture(scope="session")
def rbac_db():
    """An isolated SQLite database with only the auth tables, seeded with the
    real roles and permissions. Session scope: seeding hashes the dev
    passwords, which is slow. Tests only add users with unique emails."""
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    import backend.database.db_models  # noqa: F401  (registers the tables)
    from backend.database.db import Base
    from backend.database.db_seeder import seed_database

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    with engine.connect() as conn:
        # Users are assigned to JSON store projects that have no projects row.
        conn.execute(text("PRAGMA foreign_keys=OFF"))
    auth_tables = ["users", "auth_sessions", "auth_accounts", "roles", "permissions", "role_permissions", "projects", "project_users", "audit_logs"]
    Base.metadata.create_all(engine, tables=[Base.metadata.tables[name] for name in auth_tables])
    session = sessionmaker(bind=engine)()
    seed_database(session)
    yield session
    session.close()
    engine.dispose()


class SignedInUser:
    def __init__(self, user, token: str):
        self.user = user
        self.id = user.id
        self.role = user.role
        self.headers = {"Authorization": f"Bearer {token}"}


@pytest.fixture
def sign_in(rbac_db):
    """`sign_in(role, projects=[...], project_role=None)` creates a user with
    that global role, assigns it to each project (as `project_role`, default
    the same role), points the app at the seeded RBAC database, and returns
    the user with real bearer token headers."""
    from uuid import UUID, uuid4

    from backend.database.db_models import ProjectUserDB, RoleDB, UserDB
    from backend.dependencies.auth_dependencies import get_db
    from backend.main import app
    from backend.services.auth_service import create_session

    app.dependency_overrides[get_db] = lambda: rbac_db

    def make(role: str, projects=(), project_role: str | None = None) -> SignedInUser:
        user = UserDB(
            id=uuid4(), email=f"{uuid4().hex}@example.com", full_name=role,
            role=role, password_hash="unused", is_active=True,
        )
        rbac_db.add(user)
        assigned_role = rbac_db.query(RoleDB).filter(RoleDB.name == (project_role or role)).one()
        for project_id in projects:
            rbac_db.add(ProjectUserDB(project_id=UUID(str(project_id)), user_id=user.id, role_id=assigned_role.id))
        rbac_db.commit()
        token = create_session(rbac_db, user.id)
        return SignedInUser(user, token)

    yield make
    app.dependency_overrides.pop(get_db, None)


@pytest.fixture(autouse=True)
def _no_script_trials():
    """New scripts are not tried in a real browser (spec 0025). A test of trials passes `enabled=True`."""
    from backend.services.script_trial_service import ScriptTrialService

    original = ScriptTrialService.enabled
    ScriptTrialService.enabled = property(lambda self: bool(self._enabled))
    yield
    ScriptTrialService.enabled = original


@pytest.fixture(autouse=True)
def _no_quality_refinement():
    """Generated output is not scored or refined (spec 0028), so the stub LLMs need no
    judge answers. A test of refinement passes `QualityRefinementService(enabled=True)`."""
    from backend.services.quality_refinement.engine import QualityRefinementService

    original = QualityRefinementService.enabled
    QualityRefinementService.enabled = property(lambda self: bool(self._enabled))
    yield
    QualityRefinementService.enabled = original


@pytest.fixture(autouse=True)
def _no_site_reads():
    """Generation never reads the target site in a real browser (spec 0025). A test of site
    content passes its own `SiteContentService` to `WorkflowService(site_content=...)`."""
    from backend.services import site_content_service

    class _NoSiteContent:
        def read(self, project, test_cases):
            return None

        def forget_project(self, project_id):
            pass

    original = site_content_service.get_site_content_service
    site_content_service.get_site_content_service = lambda: _NoSiteContent()
    yield
    site_content_service.get_site_content_service = original
