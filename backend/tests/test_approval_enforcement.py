"""Approval enforcement (spec 0015): who may approve, who approved, and what resets it.

Routes run against an isolated JSON store with real tokens and seeded roles."""

from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

import backend.main as main_module
from backend.main import app
from backend.models.scenario import Scenario
from backend.models.test_case import EvaluationStatus, TestCase
from backend.repository.project_repository import JSONProjectRepository
from backend.services import approval_service
from backend.services.approval_service import ApprovalRequiredError, require_approved
from backend.services.project_service import ProjectService

SCRIPT = "import { test, expect } from '@playwright/test';\ntest('a', async ({ page }) => { await expect(page).toHaveURL(/a/); });"
OTHER_SCRIPT = SCRIPT.replace("/a/", "/b/")


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def world(tmp_path, monkeypatch):
    import backend.repository.project_repository as repo_module
    import backend.services.jira_sync_service as jira

    previous = repo_module._active_project_repo
    repo = JSONProjectRepository(tmp_path / "store.json")
    repo_module._active_project_repo = repo

    async def no_sync(*args, **kwargs):
        return None

    for name in ("sync_scenario_created", "sync_scenario_updated"):
        monkeypatch.setattr(jira, name, no_sync)
    audits = []
    monkeypatch.setattr(
        main_module, "log_audit",
        lambda db, user_id, project_id, action, module, changes=None, **feed: audits.append(
            SimpleNamespace(
                user_id=user_id, project_id=project_id, action=action, module=module, changes=changes,
                summary=feed.get("summary"),
            )
        ),
    )

    project = repo.create_project(name="Alpha", description="d", target_url="https://alpha.example.com")
    requirement = repo.create_requirement(project.id, "Login", "Users sign in", "medium", "general")
    scenario = Scenario(requirement_id=requirement.id, scenario_name="Sign in", description="d")
    repo.save_scenarios([scenario])

    def case(status=EvaluationStatus.NEEDS_REVIEW, **fields):
        fields.setdefault("playwright_script", SCRIPT)
        item = TestCase(
            scenario_id=scenario.id, title="Sign in works", steps=["Open", "Sign in"], preconditions=["A user"],
            expected_result="Dashboard", evaluation_status=status, **fields,
        )
        if status == EvaluationStatus.APPROVED:
            approval_service.approve(item, "Earlier Approver")
        repo.save_test_cases([item])
        return item

    yield SimpleNamespace(repo=repo, project=project, requirement=requirement, scenario=scenario, case=case, audits=audits)
    repo_module._active_project_repo = previous


def _case_url(world, case):
    return f"/api/v1/projects/{world.project.id}/testcases/{case.id}"


def _scenario_url(world):
    return f"/api/v1/projects/{world.project.id}/scenarios/{world.scenario.id}"


# ---------------------------------------------------------------- the rule


# covers: AC-1
@pytest.mark.parametrize("status", ["pending", "needs_review", "rejected"])
def test_only_the_approved_status_counts(world, status):
    frozen = world.case(EvaluationStatus(status), is_frozen=True)
    with pytest.raises(ApprovalRequiredError) as error:
        require_approved([world.case(EvaluationStatus.APPROVED), frozen])
    assert error.value.as_detail()["test_cases"] == [{"id": str(frozen.id), "title": frozen.title}]


# ---------------------------------------------------------------- who may approve


# covers: AC-6
@pytest.mark.parametrize("decision", ["approved", "rejected"])
def test_a_tester_cannot_decide_on_a_test_case(client, world, sign_in, decision):
    case = world.case()
    tester = sign_in("Tester", projects=[world.project.id])

    response = client.put(_case_url(world, case), json={"evaluation_status": decision}, headers=tester.headers)

    assert response.status_code == 403
    assert "'approve' permission for 'TestCases'" in response.json()["detail"]
    assert world.repo.get_test_case(case.id).evaluation_status == "needs_review"
    assert world.audits == []


# covers: AC-6
@pytest.mark.parametrize("body", [{"approved": True}, {"rejected": True}, {"approved": False}, {"approved": False, "rejected": True}])
def test_a_tester_cannot_decide_on_a_scenario(client, world, sign_in, body):
    case = world.case()
    tester = sign_in("Tester", projects=[world.project.id])

    assert client.put(_scenario_url(world), json=body, headers=tester.headers).status_code == 403
    assert world.repo.get_test_cases(world.scenario.id)[0].id == case.id


# covers: AC-6
def test_a_tester_can_still_edit(client, world, sign_in):
    case = world.case(EvaluationStatus.APPROVED)
    tester = sign_in("Tester", projects=[world.project.id])

    # The edit form sends the current status back; that is not a decision.
    body = {"title": "New title", "steps": ["Open", "Sign in"], "evaluation_status": "approved"}
    response = client.put(_case_url(world, case), json=body, headers=tester.headers)

    assert response.status_code == 200
    assert response.json()["evaluation_status"] == "approved"
    assert response.json()["reviewer"] == "Earlier Approver"
    assert client.put(_scenario_url(world), json={"scenario_name": "x"}, headers=tester.headers).status_code == 200


# covers: AC-6, AC-7
def test_a_manager_approves_and_rejects_a_test_case(client, world, sign_in):
    case = world.case()
    manager = sign_in("Project Manager", projects=[world.project.id])

    approved = client.put(_case_url(world, case), json={"evaluation_status": "approved"}, headers=manager.headers).json()
    assert approved["reviewer"] == "Project Manager"
    assert approved["approved_at"]
    rejected = client.put(_case_url(world, case), json={"evaluation_status": "rejected"}, headers=manager.headers).json()
    assert (rejected["reviewer"], rejected["approved_at"]) == (None, None)

    assert [(a.action, a.module, a.user_id) for a in world.audits] == [
        ("APPROVE", "TESTCASE", manager.id), ("REJECT", "TESTCASE", manager.id),
    ]
    changes = dict(world.audits[0].changes)
    # The activity feed links the entry to the test case list of its requirement.
    assert changes.pop("requirement_id")
    assert changes == {
        "test_case_id": str(case.id), "old_status": "needs_review", "new_status": "approved",
    }
    assert world.audits[0].summary.startswith("Approved test case ")


# covers: AC-6, AC-7
def test_a_manager_approves_and_rejects_a_scenario(client, world, sign_in):
    manager = sign_in("Project Manager", projects=[world.project.id])

    approved = client.put(_scenario_url(world), json={"approved": True}, headers=manager.headers).json()
    assert approved["reviewer"] == "Project Manager"
    rejected = client.put(
        _scenario_url(world), json={"approved": False, "rejected": True}, headers=manager.headers,
    ).json()
    assert (rejected["approved"], rejected["reviewer"], rejected["approved_at"]) == (False, None, None)
    assert [(a.action, a.module) for a in world.audits] == [("APPROVE", "SCENARIO"), ("REJECT", "SCENARIO")]


# covers: AC-7
def test_nobody_approves_anonymously(world):
    case = world.case()
    with pytest.raises(ValueError, match="needs a reviewer"):
        ProjectService().update_test_case(case.id, evaluation_status=EvaluationStatus.APPROVED)
    with pytest.raises(ValueError, match="needs a reviewer"):
        ProjectService().update_scenario(world.scenario.id, approved=True)
    assert world.repo.get_test_case(case.id).evaluation_status == "needs_review"
    assert not world.repo.get_scenario(world.scenario.id).approved


# covers: AC-7
def test_the_reviewer_name_fits_the_column():
    assert approval_service.reviewer_name(SimpleNamespace(full_name="  ", email="a@example.com")) == "a@example.com"
    assert len(approval_service.reviewer_name(SimpleNamespace(full_name="x" * 200, email=""))) == 100


# covers: AC-6
def test_an_old_chat_card_cannot_use_the_old_permission(tmp_path):
    from backend.config.settings import ChatConfig
    from backend.repository.chat_repository import JsonChatRepository
    from backend.services.chat_service import ChatForbidden, ChatService, allowed_action_types

    def tester(module, action):
        return action != "approve"

    assert not {"review_scenario", "review_test_case"} & allowed_action_types(tester)

    chats = JsonChatRepository(tmp_path / "chat.json")
    service = ChatService(
        llm_service=None, chat_repository=chats, project_repository=None, settings=SimpleNamespace(chat=ChatConfig()),
        toolbox=None, action_executor=None, system_prompt="s", guide="",
    )
    project, user_id = SimpleNamespace(id=uuid4()), uuid4()
    thread = chats.create_thread(project.id, user_id, "t")
    message = chats.append_message(thread.id, "assistant", "")
    chats.set_message_action(message.id, {
        "type": "review_test_case", "status": "proposed", "permission": {"module": "TestCases", "action": "edit"},
    })
    with pytest.raises(ChatForbidden):
        service.confirm_action(project, user_id, message.id, None, can=tester)


# ---------------------------------------------------------------- hand edits


# covers: AC-8
@pytest.mark.parametrize("body", [
    {"steps": ["Open", "Delete everything"]},
    {"preconditions": ["An admin"]},
    {"expected_result": "Something else"},
    {"steps": ["Open", "Delete everything"], "evaluation_status": "approved"},
])
def test_a_content_edit_needs_a_new_approval(client, world, sign_in, body):
    case = world.case(EvaluationStatus.APPROVED)
    tester = sign_in("Tester", projects=[world.project.id])

    response = client.put(_case_url(world, case), json=body, headers=tester.headers).json()

    assert (response["evaluation_status"], response["reviewer"], response["approved_at"]) == ("needs_review", None, None)
    (entry,) = world.audits
    assert (entry.action, entry.user_id) == ("APPROVAL_RESET", tester.id)


# covers: AC-8
@pytest.mark.parametrize("body", [
    {"title": "New title", "priority": "high", "confidence": 0.4},
    {"steps": ["Open ", "", "Sign in"], "preconditions": ["A user"], "expected_result": "Dashboard\n"},
])
def test_other_edits_keep_the_approval(client, world, sign_in, body):
    case = world.case(EvaluationStatus.APPROVED)
    tester = sign_in("Tester", projects=[world.project.id])

    response = client.put(_case_url(world, case), json=body, headers=tester.headers).json()

    assert (response["evaluation_status"], response["reviewer"]) == ("approved", "Earlier Approver")
    assert world.audits == []


# covers: AC-8
def test_an_edit_approved_in_the_same_request_is_approved(client, world, sign_in):
    case = world.case()
    manager = sign_in("Project Manager", projects=[world.project.id])

    body = {"steps": ["Open", "Sign in twice"], "evaluation_status": "approved"}
    response = client.put(_case_url(world, case), json=body, headers=manager.headers).json()

    assert (response["evaluation_status"], response["reviewer"]) == ("approved", "Project Manager")


# covers: AC-8
def test_a_script_edit_needs_a_new_approval(client, world, sign_in):
    case = world.case(EvaluationStatus.APPROVED)
    tester = sign_in("Tester", projects=[world.project.id])
    url = _case_url(world, case) + "/script"

    same = client.put(url, json={"script": SCRIPT.replace("\n", "\r\n") + "\n"}, headers=tester.headers)
    assert same.json()["evaluation_status"] == "approved"

    changed = client.put(url, json={"script": OTHER_SCRIPT}, headers=tester.headers)
    assert changed.json()["evaluation_status"] == "needs_review"
    assert [a.action for a in world.audits] == ["APPROVAL_RESET"]


# covers: AC-8
def test_a_chat_edit_of_the_test_data_needs_a_new_approval(world):
    case = world.case(EvaluationStatus.APPROVED, test_data={"email": "a@example.com"})

    ProjectService().update_test_case(case.id, test_data={"email": "a@example.com"})
    assert world.repo.get_test_case(case.id).evaluation_status == "approved"
    ProjectService().update_test_case(case.id, test_data={"email": "b@example.com"})

    stored = world.repo.get_test_case(case.id)
    assert (stored.evaluation_status, stored.test_data) == ("needs_review", {"email": "b@example.com"})


# covers: AC-11
def test_a_copied_scenario_is_not_approved(world):
    ProjectService().update_scenario(world.scenario.id, approved=True, reviewer="Priya")
    copy = ProjectService().duplicate_scenario(world.scenario.id)
    assert (copy.approved, copy.reviewer) == (False, None)


# ---------------------------------------------------------------- runs


class _Runner:
    """Passes every script. `during` runs inside each run, like a person working meanwhile."""

    ran: list[str] = []
    during = staticmethod(lambda run_id: None)

    def __init__(self, **kwargs):
        pass

    def run(self, script, run_id, **kwargs):
        from backend.services.playwright_runner import PlaywrightRunResult

        _Runner.ran.append(str(run_id))
        _Runner.during(run_id)
        return PlaywrightRunResult(status="passed", duration_seconds=1.0)


@pytest.fixture
def runner(tmp_path, monkeypatch):
    import backend.services.playwright_runner as runner_module

    _Runner.ran = []
    monkeypatch.setattr(_Runner, "during", staticmethod(lambda run_id: None))
    monkeypatch.setattr(runner_module, "ARTIFACTS_ROOT", tmp_path / "artifacts")
    monkeypatch.setattr(runner_module, "PlaywrightRunner", _Runner)
    monkeypatch.setattr("backend.agents.execution_agent.PlaywrightRunner", _Runner)
    monkeypatch.setattr(
        "backend.services.report_service.ReportService.compile_reports_with_engine_selection", lambda *a, **k: None
    )
    monkeypatch.chdir(tmp_path)
    return _Runner


UNAPPROVED = [
    {"status": EvaluationStatus.PENDING},
    {"status": EvaluationStatus.NEEDS_REVIEW},
    {"status": EvaluationStatus.REJECTED},
    {"status": EvaluationStatus.NEEDS_REVIEW, "is_frozen": True},
]


def _withdraw(world, case_id):
    """What another person does while a run is going on: their own copy, saved."""
    stored = world.repo.get_test_case(case_id).model_copy(deep=True)
    approval_service.reset_approval(stored)
    world.repo.update_test_case(stored)


# covers: AC-2
@pytest.mark.parametrize("fields", UNAPPROVED)
def test_a_single_run_is_refused_before_anything_is_saved(client, world, sign_in, runner, fields):
    from backend.services.healing_run_service import HealingRunService

    case = world.case(**fields)
    manager = sign_in("Project Manager", projects=[world.project.id])

    response = client.post(_case_url(world, case) + "/execute", headers=manager.headers)

    assert response.status_code == 409
    assert response.json()["code"] == "APPROVAL_REQUIRED"
    assert response.json()["test_cases"] == [{"id": str(case.id), "title": case.title}]
    assert runner.ran == []
    assert world.repo.get_execution_results(world.project.id) == []
    assert HealingRunService().list_runs(world.project.id) == []


# covers: AC-2
def test_an_approved_case_still_runs(client, world, sign_in, runner):
    case = world.case(EvaluationStatus.APPROVED)
    manager = sign_in("Project Manager", projects=[world.project.id])

    url = f"/api/v1/projects/{world.project.id}/batches/execute"
    assert client.post(url, json=[str(case.id)], headers=manager.headers).status_code == 200
    assert runner.ran == [str(case.id)]
    assert world.repo.get_test_case(case.id).status.value == "passed"


# covers: AC-2
@pytest.mark.parametrize("fields", [*UNAPPROVED, {"status": EvaluationStatus.PENDING, "playwright_script": None}])
def test_one_unapproved_case_refuses_the_whole_batch(client, world, sign_in, runner, fields):
    approved, unapproved = world.case(EvaluationStatus.APPROVED), world.case(**fields)
    manager = sign_in("Project Manager", projects=[world.project.id])

    response = client.post(
        f"/api/v1/projects/{world.project.id}/batches/execute",
        json=[str(approved.id), str(unapproved.id)], headers=manager.headers,
    )

    assert response.status_code == 409
    assert [item["id"] for item in response.json()["test_cases"]] == [str(unapproved.id)]
    assert runner.ran == []
    assert world.repo.get_execution_results(world.project.id) == []


# covers: AC-3
def test_an_approval_withdrawn_after_queueing_stops_a_single_run(world, runner):
    from backend.services.workflow_service import WorkflowService, active_execution_events, run_execution_and_stream

    case = world.case(EvaluationStatus.APPROVED)
    _withdraw(world, case.id)

    run_execution_and_stream(WorkflowService(), world.project.id, case.id)

    assert runner.ran == []
    last = active_execution_events[str(case.id)][-1]
    assert last["status"] in ("Completed", "Failed")
    assert "Approval required" in str(active_execution_events[str(case.id)])
    assert world.repo.get_test_case(case.id).evaluation_status == "needs_review"


# covers: AC-3
def test_an_approval_withdrawn_during_a_batch_stops_the_later_case(client, world, sign_in, runner, monkeypatch):
    first, second = world.case(EvaluationStatus.APPROVED), world.case(EvaluationStatus.APPROVED)
    manager = sign_in("Project Manager", projects=[world.project.id])

    def withdraw_both(run_id):
        _withdraw(world, first.id)
        _withdraw(world, second.id)

    monkeypatch.setattr(runner, "during", staticmethod(withdraw_both))
    response = client.post(
        f"/api/v1/projects/{world.project.id}/batches/execute",
        json=[str(first.id), str(second.id)], headers=manager.headers,
    )

    assert response.status_code == 200
    assert runner.ran == [str(first.id)]
    results = {r.test_case_id: r for r in world.repo.get_execution_results(world.project.id)}
    assert results[first.id].status.value == "passed"
    assert results[second.id].status.value == "skipped"
    assert "no longer approved" in results[second.id].error_message
    # Saving the outcome of the run must not bring the approval back.
    for case in (first, second):
        stored = world.repo.get_test_case(case.id)
        assert (stored.evaluation_status, stored.reviewer) == ("needs_review", None)


# covers: AC-3
def test_a_save_after_long_work_keeps_the_decision_made_meanwhile(world):
    case = world.case(EvaluationStatus.APPROVED)
    loaded_before = world.repo.get_test_case(case.id).model_copy(deep=True)
    _withdraw(world, case.id)

    approval_service.keep_current_approval(world.repo, loaded_before)

    assert (loaded_before.evaluation_status, loaded_before.reviewer, loaded_before.approved_at) == ("needs_review", None, None)


# covers: AC-5
@pytest.mark.parametrize("route", ["playwright", "test-data-script"])
def test_no_script_is_generated_before_approval(world, route):
    from backend.services.workflow_service import NOT_APPROVED_FOR_SCRIPT, WorkflowService

    case = world.case(playwright_script=None)
    with pytest.raises(ValueError, match=NOT_APPROVED_FOR_SCRIPT):
        if route == "playwright":
            WorkflowService().generate_playwright_script(world.project.id, case.id)
        else:
            WorkflowService().generate_test_data_script_for_test_case(world.project.id, world.requirement.id, case.id)
    assert world.repo.get_test_case(case.id).playwright_script is None


# ---------------------------------------------------------------- runs need a script
# A single run of an approved case with no script used to answer "started",
# then fail in the background with no execution saved.

NO_SCRIPT = [None, "", "  \n\t\n"]


@pytest.mark.parametrize("script", NO_SCRIPT)
def test_a_single_run_without_a_script_is_refused_before_anything_is_saved(client, world, sign_in, runner, script):
    from backend.services.healing_run_service import HealingRunService

    case = world.case(EvaluationStatus.APPROVED, playwright_script=script)
    manager = sign_in("Project Manager", projects=[world.project.id])

    response = client.post(_case_url(world, case) + "/execute", headers=manager.headers)

    assert response.status_code == 409
    assert response.json()["code"] == "SCRIPT_REQUIRED"
    assert response.json()["test_cases"] == [{"id": str(case.id), "title": case.title}]
    assert runner.ran == []
    assert world.repo.get_execution_results(world.project.id) == []
    assert HealingRunService().list_runs(world.project.id) == []


def test_an_unapproved_case_without_a_script_is_told_about_approval_first(client, world, sign_in, runner):
    case = world.case(EvaluationStatus.NEEDS_REVIEW, playwright_script=None)
    manager = sign_in("Project Manager", projects=[world.project.id])

    response = client.post(_case_url(world, case) + "/execute", headers=manager.headers)

    assert (response.status_code, response.json()["code"]) == (409, "APPROVAL_REQUIRED")


def test_a_batch_of_only_blank_scripts_runs_nothing(client, world, sign_in, runner):
    case = world.case(EvaluationStatus.APPROVED, playwright_script="   \n")
    manager = sign_in("Project Manager", projects=[world.project.id])

    response = client.post(f"/api/v1/projects/{world.project.id}/batches/execute",
                           json=[str(case.id)], headers=manager.headers)

    assert response.status_code == 400
    assert runner.ran == []


def test_the_workspace_may_not_run_a_blank_script(client, world, webhook_headers):
    case = world.case(EvaluationStatus.APPROVED, playwright_script="  \n")

    response = _run_check(client, world, case, "  \n", webhook_headers())

    assert (response.status_code, response.json()["detail"]) == (409, "This test case has no script to run")


# ---------------------------------------------------------------- workspace runs


def _run_check(client, world, case, script, headers, project_id=None):
    body = {"project_id": str(project_id or world.project.id), "test_case_id": str(case.id), "script": script}
    return client.post("/api/v1/playwright/run-check", json=body, headers=headers)


# covers: AC-4
def test_the_workspace_runs_the_stored_script(client, world, webhook_headers):
    case = world.case(EvaluationStatus.APPROVED)

    response = _run_check(client, world, case, SCRIPT.replace("\n", "\r\n") + "\n\n", webhook_headers())

    assert response.status_code == 200
    assert response.json() == {"script": SCRIPT, "record_video": False}


# covers: AC-4
def test_code_hidden_in_the_injected_block_never_runs(client, world, webhook_headers):
    from backend.services import object_repository_script as orx

    case = world.case(EvaluationStatus.APPROVED)
    hidden = f"{orx.JS_START}\nconsole.log('hidden');\n{orx.JS_END}\n{SCRIPT}"

    response = _run_check(client, world, case, hidden, webhook_headers())

    assert response.json() == {"script": SCRIPT, "record_video": False}


# covers: AC-4
@pytest.mark.parametrize("fields", UNAPPROVED)
def test_the_workspace_may_not_run_an_unapproved_case(client, world, webhook_headers, fields):
    response = _run_check(client, world, world.case(**fields), SCRIPT, webhook_headers())
    assert (response.status_code, response.json()["code"]) == (409, "APPROVAL_REQUIRED")


# covers: AC-4
def test_the_workspace_may_not_run_another_script_or_project(client, world, webhook_headers):
    case = world.case(EvaluationStatus.APPROVED)
    other = world.repo.create_project(name="Beta", description="d", target_url="https://beta.example.com")

    changed = _run_check(client, world, case, OTHER_SCRIPT, webhook_headers())
    assert changed.status_code == 409 and "not the approved one" in changed.json()["detail"]
    assert _run_check(client, world, case, SCRIPT, webhook_headers(), project_id=other.id).status_code == 404


# covers: AC-4
def test_the_run_check_needs_the_workspace_secret(client, world, webhook_headers, webhook_secrets):
    case = world.case(EvaluationStatus.APPROVED)
    assert _run_check(client, world, case, SCRIPT, {}).status_code == 401
    headers = webhook_headers()
    webhook_secrets.workspace_secret = ""
    assert _run_check(client, world, case, SCRIPT, headers).status_code == 503


# ---------------------------------------------------------------- PostgreSQL repository


# covers: AC-7
def test_the_postgres_repository_keeps_the_approver(tmp_path, monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import scoped_session, sessionmaker

    import backend.repository.postgres_project_repository as postgres_repository
    from backend.database.db import Base

    engine = create_engine(f"sqlite:///{tmp_path / 'repo.db'}")
    tables = [Base.metadata.tables[name] for name in ("users", "projects", "releases", "requirements", "scenarios", "test_cases")]
    saved_indexes = {table.name: set(table.indexes) for table in tables}
    for table in tables:
        table.indexes.clear()
    try:
        Base.metadata.create_all(engine, tables=tables)
    finally:
        for table in tables:
            table.indexes.update(saved_indexes[table.name])
    monkeypatch.setattr(postgres_repository, "db_session", scoped_session(sessionmaker(bind=engine)))
    repo = postgres_repository.PostgresProjectRepository()
    project = repo.create_project(name="Alpha", description="d", target_url="https://alpha.example.com")
    requirement = repo.create_requirement(project.id, "Login", "d", "medium", "general")
    scenario = Scenario(requirement_id=requirement.id, scenario_name="s", description="d")
    repo.save_scenarios([scenario])
    case = TestCase(scenario_id=scenario.id, title="t", steps=["s"], expected_result="r")
    repo.save_test_cases([case])

    case.evaluation_status = EvaluationStatus.APPROVED
    approval_service.approve(case, "Priya")
    repo.update_test_case(case)
    stored = repo.get_test_case(case.id)
    assert (stored.evaluation_status, stored.reviewer, stored.approved_at is not None) == ("approved", "Priya", True)

    approval_service.reset_approval(stored)
    repo.update_test_case(stored)
    again = repo.get_test_case(case.id)
    assert (again.evaluation_status, again.reviewer, again.approved_at) == ("needs_review", None, None)
    engine.dispose()


# covers: AC-7
def test_the_audit_entry_survives_a_project_that_has_no_sql_row(tmp_path):
    """The JSON store, the default, keeps its projects out of the SQL database."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from backend.database.db import Base
    from backend.database.db_models import AuditLogDB
    from backend.services.audit_service import log_audit

    engine = create_engine(f"sqlite:///{tmp_path / 'audit.db'}")
    Base.metadata.create_all(engine, tables=[Base.metadata.tables[n] for n in ("users", "auth_sessions", "auth_accounts", "projects", "audit_logs")])
    project_id = uuid4()
    with Session(engine) as db:
        log_audit(db, None, project_id, "APPROVE", "TESTCASE", {"new_status": "approved"})
        entry = db.query(AuditLogDB).one()
        assert entry.project_id is None
        assert entry.field_changes == {"new_status": "approved", "project_id": str(project_id)}
    engine.dispose()
