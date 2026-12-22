"""Dashboard activity feed, tasks 2 to 5 (spec dashboard-activity-feed).

Every catalog event writes one entry with its summary, record and actor:
runs and batches, authoring, approvals, and quality events. The catalog
reachability check and the exclusion rules (AC-5) are here too."""

import re
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import select

from backend.database.db_models import AuditLogDB
from backend.models.scenario import Scenario
from backend.models.test_case import EvaluationStatus, TestCase
from backend.services import activity_feed
from backend.services.activity_feed import (
    ACTOR_BUG_AGENT, ACTOR_EXECUTION_AGENT, ACTOR_JIRA, ACTOR_SELF_HEALING, FEED_EVENTS, read_feed,
    record_bug_submitted, record_jira_retest, record_jira_story_created, record_script_edited,
    record_script_generated, record_test_case_edited, scan_feed, script_heal_feed, locator_heal_feed,
    visual_feed,
)
from backend.services.audit_service import log_audit
from backend.services.execution_service import ExecutionService
from backend.tests.test_activity_feed import (  # noqa: F401  (fixtures)
    _feed_rows, _saved_case, client, feed_db, feed_on_rbac, json_repo,
)
from backend.tests.test_route_permissions import world  # noqa: F401  (fixture)

BACKEND = Path(__file__).resolve().parents[1]


def _only(rows):
    assert len(rows) == 1, [(r.action, r.module, r.summary) for r in rows]
    return rows[0]


# ---------------------------------------------------------------- task 2: runs and batches


class _Tasks:
    def __init__(self):
        self.tasks = []

    def add_task(self, func, *args):
        self.tasks.append((func, args))


def _batch_world(monkeypatch, project_id, case, *, outcome="passed", crash=False):
    """A batch of one case with the queue, runner and reports replaced."""
    import backend.services.batch_queue_manager as batch_queue_manager
    import backend.services.execution_service as execution_service
    import backend.services.object_repository_harvest as object_repository_harvest
    import backend.services.object_repository_service as object_repository_service
    import backend.services.playwright_runner as playwright_runner
    import backend.services.report_service as report_service

    project = SimpleNamespace(id=project_id, target_url="https://shop.example.com/", framework="playwright")

    class Repo:
        def get_project(self, requested_id):
            return project

        def get_test_cases_for_project(self, _):
            return [case]

        def get_test_case(self, test_case_id):
            return case if test_case_id == case.id else None

        def update_test_case(self, test_case):
            pass

        def save_execution_result(self, project_id, result):
            pass

    class Runner:
        def __init__(self, timeout_seconds: int = 60, a11y_scan: bool = False):
            pass

    class QueueManager:
        def __init__(self, *, repo, runner, on_log):
            pass

        def run_batch(self, context):
            if crash:
                raise RuntimeError("password=hunter2 at /srv/secret")
            item = context.queue[0]
            item.status, item.duration = outcome, 1.0
            setattr(context, outcome, 1)
            context.artifacts[item.task_id] = {"screenshots": [], "timeline": [], "logs": [], "console": []}
            return context

    monkeypatch.setattr("backend.services.execution_service.get_project_repository", lambda: Repo())
    monkeypatch.setattr(execution_service, "active_batch_events", {})
    monkeypatch.setattr(object_repository_service.ObjectRepositoryService, "renderer",
                        lambda self: SimpleNamespace(render=lambda tc: tc.playwright_script))
    monkeypatch.setattr(playwright_runner, "PlaywrightRunner", Runner)
    monkeypatch.setattr(object_repository_harvest, "read_harvest_file", lambda path: [])
    monkeypatch.setattr(report_service.ReportService, "compile_reports_with_engine_selection", lambda *args: None)
    monkeypatch.setattr(ExecutionService, "apply_object_repository_markers", lambda *args: 0)
    monkeypatch.setattr(ExecutionService, "apply_object_repository_harvest", lambda *args: {})
    monkeypatch.setattr(ExecutionService, "apply_accessibility", lambda *args, **kwargs: None)
    monkeypatch.setattr(ExecutionService, "apply_visual", lambda *args, **kwargs: None)
    monkeypatch.setattr(ExecutionService, "_prepare_analysis", lambda *args: False)
    monkeypatch.setattr(ExecutionService, "_queue_failure_knowledge", lambda *args: None)
    monkeypatch.setattr(batch_queue_manager, "BatchQueueManager", QueueManager)


def _batch_case():
    return SimpleNamespace(
        id=uuid4(), title="Search for a product", playwright_script="saved script", record_video=False,
        scenario_id=uuid4(), status=None, evaluation_status="approved",
    )


# covers: AC-4
@pytest.mark.parametrize("outcome, summary, read_outcome", [
    ("passed", "Batch run finished: 1 passed, 0 failed, 0 skipped", "passed"),
    ("failed", "Batch run finished: 0 passed, 1 failed, 0 skipped", "failed"),
])
def test_a_batch_writes_one_start_and_one_finish_entry_and_none_per_run(
    feed_db, monkeypatch, outcome, summary, read_outcome,
):
    project_id, case, user_id = uuid4(), _batch_case(), uuid4()
    _batch_world(monkeypatch, project_id, case, outcome=outcome)
    tasks = _Tasks()

    batch_id = ExecutionService().start_batch_run(project_id, [case.id], tasks, requested_by_user_id=user_id)
    tasks.tasks[-1][0]()

    rows = sorted(_feed_rows(feed_db, project_id), key=lambda r: r.timestamp)
    assert [(r.action, r.module, r.summary, r.user_id, r.record_type, r.record_id) for r in rows] == [
        ("BATCH_START", "BATCH", "Started a batch run of 1 test case", user_id, "batch_run", str(batch_id)),
        ("BATCH_FINISH", "BATCH", summary, user_id, "batch_run", str(batch_id)),
    ]
    items = read_feed(feed_db, {project_id: "Shop"})["items"]
    assert items[0]["outcome"] == read_outcome and items[0]["category"] == "runs"


# covers: AC-4, AC-10
def test_a_batch_that_crashes_writes_an_error_entry_without_the_exception(feed_db, monkeypatch):
    project_id, case = uuid4(), _batch_case()
    _batch_world(monkeypatch, project_id, case, crash=True)
    tasks = _Tasks()

    ExecutionService().start_batch_run(project_id, [case.id], tasks)
    tasks.tasks[-1][0]()

    actions = {r.action: r.summary for r in _feed_rows(feed_db, project_id)}
    assert actions == {"BATCH_START": "Started a batch run of 1 test case",
                       "BATCH_ERROR": "Batch run stopped with an error"}
    assert read_feed(feed_db, {project_id: "Shop"})["items"][0]["outcome"] == "error"


# covers: AC-4
def test_a_single_run_writes_one_start_entry_by_the_user(feed_db, json_repo, monkeypatch):
    import backend.services.workflow_service as workflow_service

    project, case = _saved_case(json_repo)
    case.evaluation_status = EvaluationStatus.APPROVED
    case.playwright_script = "await page.goto('/')"
    json_repo.update_test_case(case)
    monkeypatch.setattr(ExecutionService, "_capture_snapshot", lambda self, project_id: {})
    monkeypatch.setattr(workflow_service, "run_execution_and_stream", lambda *args, **kwargs: None)
    user_id = uuid4()

    execution_id = ExecutionService().start_test_case_run(
        project.id, case.id, _Tasks(), workflow_service=object(), requested_by_user_id=user_id,
    )

    row = _only(_feed_rows(feed_db, project.id))
    assert (row.action, row.module, row.summary, row.user_id) == (
        "RUN_START", "EXECUTION", "Started a run of US01-TC01", user_id,
    )
    assert row.record_id == str(execution_id)


# ---------------------------------------------------------------- task 3: authoring (routes)


def _req_url(project_id, suffix=""):
    return f"/api/v1/projects/{project_id}/requirements{suffix}"


def _rbac_rows(session, project_id):
    session.expire_all()
    return list(session.execute(
        select(AuditLogDB).where(AuditLogDB.project_ref == project_id, AuditLogDB.summary.is_not(None))
    ).scalars())


# covers: AC-4
def test_adding_a_requirement_writes_an_entry(client, world, feed_on_rbac, sign_in):
    manager = sign_in("Project Manager", projects=[world.a_project])

    response = client.post(_req_url(world.a_project), headers=manager.headers,
                           json={"title": "Checkout", "description": "Pay for the cart"})

    assert response.status_code == 201
    row = _only(_rbac_rows(feed_on_rbac, world.a_project))
    assert (row.action, row.module, row.summary, row.user_id) == (
        "CREATE", "REQUIREMENT", "Added requirement Checkout", manager.id,
    )
    assert (row.record_type, row.record_id) == ("requirement", response.json()["id"])


# covers: AC-4
def test_generating_scenarios_names_the_requirement_and_keeps_its_id(client, world, feed_on_rbac, sign_in):
    manager = sign_in("Project Manager", projects=[world.a_project])

    response = client.post(_req_url(world.a_project, f"/{world.a_requirement}/generate-scenarios"),
                           headers=manager.headers, json={"count": 2})

    assert response.status_code == 200
    row = _only(_rbac_rows(feed_on_rbac, world.a_project))
    assert (row.action, row.module, row.summary) == ("GENERATE", "SCENARIO", "Generated 0 scenarios for Alpha login")
    assert row.field_changes["requirement_id"] == str(world.a_requirement)
    item = read_feed(feed_on_rbac, {world.a_project: "Alpha"})["items"][0]
    assert item["record"] == {"type": "scenario", "id": None, "requirement_id": str(world.a_requirement)}


def _world_case(world, **extra):
    scenario = Scenario(requirement_id=world.a_requirement, scenario_name="Login", description="d", approved=True)
    world.repo.save_scenarios([scenario])
    case = TestCase(scenario_id=scenario.id, test_case_ref_id="US01-TC01", title="Sign in", steps=["Open"],
                    expected_result="In", **extra)
    world.repo.save_test_cases([case])
    return case


# covers: AC-4
def test_a_test_case_edit_writes_only_when_a_value_changed(client, world, feed_on_rbac, sign_in):
    manager = sign_in("Project Manager", projects=[world.a_project])
    case = _world_case(world)
    url = f"/api/v1/projects/{world.a_project}/testcases/{case.id}"

    assert client.put(url, headers=manager.headers, json={"title": "Sign in"}).status_code == 200
    assert client.put(url, headers=manager.headers, json={"status": "passed"}).status_code == 200
    assert _rbac_rows(feed_on_rbac, world.a_project) == []

    assert client.put(url, headers=manager.headers, json={"title": "Sign in fast", "steps": ["Open"]}).status_code == 200

    row = _only(_rbac_rows(feed_on_rbac, world.a_project))
    assert (row.action, row.module, row.summary) == ("UPDATE", "TESTCASE", "Edited test case US01-TC01 Sign in fast")
    assert row.field_changes["fields"] == ["title"]
    assert row.field_changes["requirement_id"] == str(world.a_requirement)


# covers: AC-4
def test_approving_a_test_case_writes_one_entry_and_a_reset_writes_none(client, world, feed_on_rbac, sign_in):
    manager = sign_in("Project Manager", projects=[world.a_project])
    case = _world_case(world)
    url = f"/api/v1/projects/{world.a_project}/testcases/{case.id}"

    assert client.put(url, headers=manager.headers, json={"evaluation_status": "approved"}).status_code == 200
    # The edit form sends the current status back: not a second decision.
    assert client.put(url, headers=manager.headers, json={"evaluation_status": "approved"}).status_code == 200

    row = _only(_rbac_rows(feed_on_rbac, world.a_project))
    assert (row.action, row.module, row.summary, row.user_id) == (
        "APPROVE", "TESTCASE", "Approved test case US01-TC01 Sign in", manager.id,
    )
    assert (row.record_type, row.record_id) == ("test_case", str(case.id))
    assert row.field_changes["requirement_id"] == str(world.a_requirement)

    # A content edit resets the approval: APPROVAL_RESET has no summary.
    client.put(url, headers=manager.headers, json={"steps": ["Open", "Type"]})
    actions = [r.action for r in _rbac_rows(feed_on_rbac, world.a_project)]
    assert sorted(actions) == ["APPROVE", "UPDATE"]


# ---------------------------------------------------------------- task 3: authoring (helpers)


def _case(**extra):
    values = {"id": uuid4(), "test_case_ref_id": "US01-TC01", "title": "Sign in", "scenario_id": uuid4(),
              "playwright_script": "await page.goto('/')"}
    return SimpleNamespace(**{**values, **extra})


# covers: AC-4
def test_a_script_edit_writes_only_when_the_script_changed(feed_db):
    project_id, case = uuid4(), _case()

    record_script_edited(project_id, "await page.goto('/')\n", case, user_id=uuid4())
    assert _feed_rows(feed_db, project_id) == []

    record_script_edited(project_id, "old", case, user_id=uuid4())
    row = _only(_feed_rows(feed_db, project_id))
    assert (row.action, row.module, row.summary) == ("UPDATE", "PLAYWRIGHT", "Edited the script of US01-TC01")


# covers: AC-4
def test_a_script_generation_job_records_who_started_it(feed_db):
    from backend.services.script_generation_jobs import ScriptGenerationJobs

    project_id, case, user_id = uuid4(), _case(), uuid4()
    jobs = ScriptGenerationJobs(lambda *args: case)
    job = jobs.start(project_id, case.id, "Playwright", user_id=user_id)
    jobs._run(job)  # the thread may not have finished; run the worker body again directly

    rows = _feed_rows(feed_db, project_id)
    assert rows and all(r.summary == "Generated a Playwright script for US01-TC01" for r in rows)
    assert {(r.action, r.module, r.user_id) for r in rows} == {("GENERATE", "PLAYWRIGHT", user_id)}


# covers: AC-11
def test_a_feed_helper_that_fails_never_raises(feed_db, caplog):
    record_test_case_edited(uuid4(), object(), object(), ["title"], user_id=None)
    record_script_generated(uuid4(), None, "Playwright", user_id=None)
    assert "Could not build the activity feed entry" in caplog.text


# ---------------------------------------------------------------- task 5: quality


# covers: AC-4
def test_scan_feed_values():
    assert scan_feed("accessibility", None, {"pages": 3}) == {
        "summary": "Ran an accessibility scan of 3 pages", "actor_label": ACTOR_EXECUTION_AGENT,
    }
    assert scan_feed("visual", uuid4(), {"pages": 1}) == {"summary": "Ran a visual scan of 1 page"}
    assert scan_feed("object_repository", uuid4(), {"added": 2, "updated": 1, "marked_missing": 0}) == {
        "summary": "Ran an object repository scan: 2 added, 1 updated, 0 marked missing",
        "record_type": "object_repository",
    }
    assert scan_feed("object_repository", uuid4(), {"status": "failed"})["summary"] == (
        "Ran an object repository scan, which failed"
    )


# covers: AC-4
def test_visual_and_heal_feed_values():
    assert visual_feed("APPROVE", ["/cart"]) == {"summary": "Approved the visual baseline of /cart"}
    assert visual_feed("APPROVE", ["/a", "/b"], approve_all=True) == {"summary": "Approved 2 visual baselines"}
    assert visual_feed("REVERT", ["/cart"]) == {"summary": "Reverted the visual baseline of /cart"}
    assert locator_heal_feed("heal_applied", "Login.username", automatic=True) == {
        "summary": "Self healing updated a locator on Login", "record_type": "object_repository",
        "actor_label": ACTOR_SELF_HEALING,
    }
    assert locator_heal_feed("heal_rejected", "Login.username", automatic=False)["summary"] == (
        "Rejected a locator heal on Login"
    )
    case = _case()
    feed = script_heal_feed("script_heal_applied", case, automatic=True)
    assert feed["summary"] == "Self healing repaired the script of US01-TC01"
    assert (feed["actor_label"], feed["record_type"], feed["record_id"]) == (ACTOR_SELF_HEALING, "test_case", str(case.id))
    assert script_heal_feed("script_heal_accepted", case, automatic=False)["summary"] == (
        "Accepted a script heal of US01-TC01"
    )


# covers: AC-4
def test_a_visual_approval_writes_a_feed_entry_through_the_default_audit(feed_db):
    from backend.services.visual_regression_service import _default_audit

    project_id = uuid4()
    _default_audit(project_id, None, "APPROVE", {"pages": ["/cart"]}, **visual_feed("APPROVE", ["/cart"]))

    row = _only(_feed_rows(feed_db, project_id))
    assert (row.action, row.module, row.summary) == ("APPROVE", "VISUAL", "Approved the visual baseline of /cart")
    assert read_feed(feed_db, {project_id: "Shop"})["items"][0]["category"] == "quality"


# covers: AC-4
@pytest.mark.parametrize("report, user_id, label, summary, actor", [
    (SimpleNamespace(id=uuid4(), jira_key="QA-7", duplicate_of_jira_key=None), "user", None,
     "Filed bug QA-7 in Jira for US01-TC01", "user"),
    (SimpleNamespace(id=uuid4(), jira_key=None, duplicate_of_jira_key="QA-3"), None, None,
     "Linked bug for US01-TC01 to existing Jira issue QA-3", ACTOR_BUG_AGENT),
    (SimpleNamespace(id=uuid4(), jira_key="QA-8", duplicate_of_jira_key=None), None, ACTOR_JIRA,
     "Filed bug QA-8 in Jira for US01-TC01", ACTOR_JIRA),
])
def test_a_submitted_bug_writes_one_entry(feed_db, report, user_id, label, summary, actor):
    project_id = uuid4()
    user = uuid4() if user_id else None

    record_bug_submitted(project_id, report, _case(), user_id=user, actor_label=label)

    row = _only(_feed_rows(feed_db, project_id))
    assert (row.action, row.module, row.summary) == ("SUBMIT", "BUG_REPORT", summary)
    assert (row.record_type, row.record_id) == ("bug_report", str(report.id))
    if actor == "user":
        assert (row.user_id, row.actor_label) == (user, None)
    else:
        assert (row.user_id, row.actor_label) == (None, actor)


# covers: AC-4
def test_jira_entries(feed_db):
    project_id = uuid4()
    scenario = SimpleNamespace(id=uuid4(), scenario_name="Login", requirement_id=uuid4())

    record_jira_story_created(project_id, scenario, "QA-1", user_id=None)
    record_jira_retest(project_id, _case(), "QA-2")

    summaries = {(r.action, r.module): (r.summary, r.actor_label) for r in _feed_rows(feed_db, project_id)}
    assert summaries == {
        ("JIRA_CREATE", "SCENARIO"): ("Jira created issue QA-1 for scenario Login", ACTOR_JIRA),
        ("JIRA_UPDATE", "TESTCASE"): ("Jira marked QA-2 for retest on US01-TC01", ACTOR_JIRA),
    }


# ---------------------------------------------------------------- AC-5: catalog and exclusions


def _source_outside_the_catalog() -> str:
    """Every backend source file except tests, with the FEED_EVENTS table removed."""
    parts = []
    for path in BACKEND.rglob("*.py"):
        if "tests" in path.parts or "alembic" in path.parts:
            continue
        text = path.read_text(encoding="utf-8")
        if path.name == "activity_feed.py":
            text = re.sub(r"FEED_EVENTS: dict.*?\n}\n", "", text, flags=re.S)
        parts.append(text)
    return "\n".join(parts)


# covers: AC-5
def test_every_catalog_pair_has_a_writer():
    """Grep based, like the route audit: each pair's action and module are
    named by some writer outside the catalog itself."""
    source = _source_outside_the_catalog()
    missing = [
        pair for pair in FEED_EVENTS
        if not re.search(rf"[\"']({pair[0]}|{pair[0].lower()})[\"']", source)
        or not re.search(rf"[\"']{pair[1]}[\"']", source)
    ]
    assert missing == []


# covers: AC-5
@pytest.mark.parametrize("action, module", [
    ("LOGIN", "USER"), ("LOGOUT", "USER"), ("UPDATE", "ROLE"), ("UPDATE", "PERMISSION"),
    ("ASSIGN", "PROJECT"), ("UPDATE", "OBJECT_REPOSITORY"), ("CREATE", "GOLDEN_DATASET"),
    ("APPROVAL_RESET", "TESTCASE"), ("APPROVAL_RESET", "SCENARIO"),
])
def test_excluded_events_never_appear_even_with_a_summary(feed_db, action, module):
    assert (action, module) not in FEED_EVENTS
    project_id = uuid4()
    log_audit(feed_db, None, project_id, action, module, {}, summary="Something happened")

    assert read_feed(feed_db, {project_id: "Shop"})["items"] == []


# covers: AC-5
def test_a_catalog_pair_without_a_summary_never_appears(feed_db):
    project_id = uuid4()
    log_audit(feed_db, uuid4(), project_id, "APPROVE", "TESTCASE", {"test_case_id": "x"})

    assert read_feed(feed_db, {project_id: "Shop"})["items"] == []


def test_every_catalog_category_is_known():
    assert {event.category for event in FEED_EVENTS.values()} == {"authoring", "approvals", "runs", "quality"}
    assert activity_feed.feed_summary("requirements_imported", n=1, filename="a.csv") == (
        "Imported 1 requirement from a.csv"
    )
