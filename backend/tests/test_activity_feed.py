"""Dashboard activity feed, task 1 (spec dashboard-activity-feed).

Schema, the write path, the project feed route, and run finish entries. Rows
are written straight into `audit_logs` where a test needs exact timestamps."""

import logging
import os
from datetime import datetime, timedelta, timezone
from unittest import mock
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import backend.database.request_session as request_session
import backend.dependencies.auth_dependencies as auth_module
from backend.database.db import Base
from backend.database.db_models import AuditLogDB, UserDB
from backend.main import app
from backend.models.scenario import Scenario
from backend.models.test_case import EvaluationStatus, TestCase
from backend.services import activity_feed, execution_service
from backend.services.activity_feed import (
    ACTOR_WORKSPACE, InvalidCursor, encode_cursor, parse_cursor, read_feed, record_feed_event,
    record_run_finished,
)
from backend.services.audit_service import log_audit
from backend.services.execution_service import ExecutionService
from backend.tests.test_route_permissions import world  # noqa: F401  (fixture)

FEED_TABLES = ["projects", "audit_logs"]


# ---------------------------------------------------------------- fixtures


@pytest.fixture
def client():
    return TestClient(app)


def _use_factory(factory):
    previous = request_session._session_factory
    request_session._session_factory = factory
    return previous


@pytest.fixture
def feed_db():
    """An isolated SQLite database with every table; feed writes go to it."""
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    with engine.connect() as conn:
        conn.execute(text("PRAGMA foreign_keys=OFF"))
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    previous = _use_factory(factory)
    session = factory()
    yield session
    session.close()
    request_session._session_factory = previous
    engine.dispose()


@pytest.fixture
def feed_on_rbac(rbac_db):
    """Adds the feed tables to the signed in users' database, so a route reads
    the rows that record_feed_event wrote, and drops them afterwards."""
    from sqlalchemy import inspect

    engine = rbac_db.get_bind()
    existing = set(inspect(engine).get_table_names())
    # Drop only what this fixture adds: rbac_db already holds some feed
    # tables (projects, audit_logs) that later tests rely on.
    tables = [Base.metadata.tables[name] for name in FEED_TABLES if name not in existing]
    Base.metadata.create_all(engine, tables=tables)
    previous = _use_factory(sessionmaker(bind=engine))
    yield rbac_db
    request_session._session_factory = previous
    rbac_db.rollback()
    Base.metadata.drop_all(engine, tables=tables)


def _row(session, project_ref, *, at, action="RUN_PASS", module="EXECUTION", summary="Run of TC passed",
         user_id=None, actor_label=None, record_type="execution", record_id=None, field_changes=None):
    row = AuditLogDB(
        id=uuid4(), user_id=user_id, project_id=None, timestamp=at, action=action, module=module,
        field_changes=field_changes or {}, project_ref=project_ref, record_type=record_type,
        record_id=record_id or str(uuid4()), summary=summary, actor_label=actor_label,
    )
    session.add(row)
    session.commit()
    return row


BASE = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)


# ---------------------------------------------------------------- AC-12: write path and JSON mode


# covers: AC-12
def test_log_audit_keeps_project_ref_when_json_mode_moves_the_project_id(feed_db):
    project_id = uuid4()  # a JSON store project: no projects row

    log_audit(feed_db, None, project_id, "run_pass", "execution", summary="Run of TC passed",
              record_type="execution", record_id=uuid4())

    row = feed_db.execute(select(AuditLogDB)).scalar_one()
    assert row.project_id is None
    assert row.field_changes["project_id"] == str(project_id)
    assert row.project_ref == project_id
    assert row.action == "RUN_PASS"


# covers: AC-12
def test_log_audit_cuts_a_long_summary_to_300_characters(feed_db):
    log_audit(feed_db, None, uuid4(), "RUN_PASS", "EXECUTION", summary="x" * 400)

    assert len(feed_db.execute(select(AuditLogDB)).scalar_one().summary) == 300


# covers: AC-11
def test_a_failed_audit_commit_rolls_back_and_logs_a_warning(feed_db, caplog):
    with mock.patch.object(feed_db, "commit", side_effect=RuntimeError("disk full")):
        with caplog.at_level(logging.WARNING, logger="backend.services.audit_service"):
            log_audit(feed_db, None, uuid4(), "RUN_PASS", "EXECUTION", summary="Run of TC passed")

    assert any("Failed to record audit log" in r.getMessage() for r in caplog.records)
    assert feed_db.execute(select(AuditLogDB)).first() is None


# covers: AC-11
def test_record_feed_event_never_raises_when_no_session_opens(caplog):
    def broken():
        raise RuntimeError("no database")

    previous = _use_factory(broken)
    try:
        with caplog.at_level(logging.WARNING, logger="backend.services.activity_feed"):
            record_feed_event(uuid4(), "RUN_PASS", "EXECUTION", summary="Run of TC passed")
    finally:
        request_session._session_factory = previous

    assert any("Could not write the activity feed entry" in r.getMessage() for r in caplog.records)


# covers: AC-3
def test_record_feed_event_drops_the_actor_label_when_a_user_is_set(feed_db):
    record_feed_event(uuid4(), "RUN_PASS", "EXECUTION", summary="s", user_id=uuid4(), actor_label=ACTOR_WORKSPACE)

    assert feed_db.execute(select(AuditLogDB)).scalar_one().actor_label is None


# ---------------------------------------------------------------- run finish entries


def _case(**extra):
    return TestCase(scenario_id=uuid4(), test_case_ref_id="US01-TC01", title="Sign in", steps=["s"],
                    expected_result="e", **extra)


# covers: AC-3, AC-10
@pytest.mark.parametrize("status, duration, summary", [
    ("passed", 12.4, "Run of US01-TC01 passed in 12 s"),
    ("failed", 185, "Run of US01-TC01 failed in 3 min"),
    ("error", None, "Run of US01-TC01 stopped with an error"),
])
def test_run_finish_summaries(feed_db, status, duration, summary):
    project_id, execution_id = uuid4(), uuid4()

    record_run_finished(project_id, execution_id, _case(), status, duration, user_id=uuid4())

    row = feed_db.execute(select(AuditLogDB)).scalar_one()
    assert row.summary == summary
    assert (row.record_type, row.record_id) == ("execution", str(execution_id))


def test_a_skipped_run_writes_no_entry(feed_db):
    record_run_finished(uuid4(), uuid4(), _case(), "skipped", 3)

    assert feed_db.execute(select(AuditLogDB)).first() is None


@pytest.fixture
def json_repo(tmp_path):
    import backend.repository.project_repository as repo_module
    from backend.repository.project_repository import JSONProjectRepository

    previous = repo_module._active_project_repo
    repo_module._active_project_repo = JSONProjectRepository(tmp_path / "store.json")
    yield repo_module._active_project_repo
    repo_module._active_project_repo = previous


@pytest.fixture
def quiet_webhook(monkeypatch):
    monkeypatch.setattr(execution_service, "emit_execution_completed", lambda *args: None)
    monkeypatch.setattr(ExecutionService, "apply_object_repository_markers", lambda *args: 0)
    monkeypatch.setattr(ExecutionService, "apply_accessibility", lambda *args, **kwargs: None)
    monkeypatch.setattr(ExecutionService, "apply_visual", lambda *args, **kwargs: None)


def _saved_case(repo):
    project = repo.create_project("Shop", "", framework="playwright", target_url="https://shop.example.test")
    requirement = repo.create_requirement(project.id, "Req", "Desc", "high", "general")
    scenario = Scenario(requirement_id=requirement.id, scenario_name="Login", description="d", approved=True)
    repo.save_scenarios([scenario])
    case = TestCase(scenario_id=scenario.id, test_case_ref_id="US01-TC01", title="Sign in", steps=["s"],
                    expected_result="e")
    repo.save_test_cases([case])
    return project, case


def _feed_rows(session, project_id):
    return list(session.execute(select(AuditLogDB).where(AuditLogDB.project_ref == project_id)).scalars())


# covers: AC-4, AC-12
def test_a_workspace_run_writes_one_finish_entry_by_the_workspace(feed_db, json_repo, quiet_webhook):
    project, case = _saved_case(json_repo)
    payload = {"execution_id": str(uuid4()), "test_case_id": str(case.id), "status": "failed",
               "duration_seconds": 8, "error_message": "Timeout 30000ms exceeded at secret.example"}

    ExecutionService().finalize_execution(project.id, payload)
    ExecutionService().finalize_execution(project.id, payload)  # the webhook repeats

    rows = _feed_rows(feed_db, project.id)
    assert len(rows) == 1
    row = rows[0]
    assert (row.action, row.module, row.user_id, row.actor_label) == ("RUN_FAIL", "EXECUTION", None, ACTOR_WORKSPACE)
    assert row.summary == "Run of US01-TC01 failed in 8 s"
    assert row.record_id == payload["execution_id"]


# covers: AC-4
def test_a_batch_member_from_the_workspace_writes_no_entry(feed_db, json_repo, quiet_webhook):
    project, case = _saved_case(json_repo)

    ExecutionService().finalize_execution(project.id, {
        "execution_id": str(uuid4()), "test_case_id": str(case.id), "status": "passed", "batch_id": str(uuid4()),
    })

    assert _feed_rows(feed_db, project.id) == []


def _backend_case(ws):
    project = ws.repo.create_project("Run", "Testing", target_url="https://run.example.com")
    req = ws.repo.create_requirement(project.id, "Req", "Desc", "high", "finance")
    sc = Scenario(requirement_id=req.id, scenario_name="Login", description="desc", approved=True)
    ws.repo.save_scenarios([sc])
    tc = TestCase(scenario_id=sc.id, test_case_ref_id="US01-TC01", title="Verify Login", steps=["Step 1"],
                  expected_result="In", evaluation_status=EvaluationStatus.APPROVED,
                  playwright_script="await page.goto('/')")
    ws.repo.save_test_cases([tc])
    return project, tc


# covers: AC-4
def test_a_backend_run_writes_one_finish_entry_by_the_user_who_started_it(
    feed_db, mock_llm_service, fake_playwright_runner,
):
    from backend.services.workflow_service import WorkflowService, run_execution_and_stream

    ws = WorkflowService()
    project, tc = _backend_case(ws)
    user_id = uuid4()
    # The legacy report builder trips on the fake runner's timeline, which would
    # send this passed run down the error path; reports are not under test here.
    with mock.patch("backend.agents.execution_agent.PlaywrightRunner", return_value=fake_playwright_runner), \
            mock.patch("backend.services.report_service.ReportService.compile_reports_with_engine_selection"):
        run_execution_and_stream(ws, project.id, tc.id, requested_by_user_id=user_id)

    rows = _feed_rows(feed_db, project.id)
    assert len(rows) == 1
    assert (rows[0].action, rows[0].user_id) == ("RUN_PASS", user_id)
    assert rows[0].summary.startswith("Run of US01-TC01 passed")
    saved = ws.repo.get_execution_results(project.id)[0]
    assert rows[0].record_id == str(saved.id)


# covers: AC-4, AC-10
def test_a_backend_run_that_errors_writes_an_error_entry_without_the_exception(feed_db, mock_llm_service):
    from backend.services.workflow_service import WorkflowService, run_execution_and_stream

    ws = WorkflowService()
    project, tc = _backend_case(ws)
    execution_id = uuid4()
    with mock.patch("backend.services.workflow_service.require_approved",
                    side_effect=RuntimeError("password=hunter2 at /srv/secret")):
        run_execution_and_stream(ws, project.id, tc.id, execution_id=execution_id)

    rows = _feed_rows(feed_db, project.id)
    assert [(r.action, r.summary, r.record_id) for r in rows] == [
        ("RUN_ERROR", "Run of US01-TC01 stopped with an error", str(execution_id)),
    ]


# ---------------------------------------------------------------- read path: AC-3, AC-5, AC-6, AC-10


# covers: AC-3, AC-10
def test_an_item_carries_actor_outcome_record_and_no_field_changes(feed_db):
    project_id = uuid4()
    user = UserDB(id=uuid4(), email="ana@example.com", full_name="Ana Silva", role="Tester",
                  password_hash="x", is_active=True)
    feed_db.add(user)
    feed_db.commit()
    requirement_id = uuid4()
    _row(feed_db, project_id, at=BASE, user_id=user.id, action="RUN_FAIL",
         field_changes={"requirement_id": str(requirement_id), "secret": "do not send"})
    _row(feed_db, project_id, at=BASE + timedelta(seconds=1), actor_label=ACTOR_WORKSPACE)
    _row(feed_db, project_id, at=BASE + timedelta(seconds=2), action="RUN_ERROR")

    items = read_feed(feed_db, {project_id: "Shop"})["items"]

    assert [(i["actor"]["kind"], i["actor"]["name"], i["outcome"]) for i in items] == [
        ("system", "System", "error"),
        ("source", ACTOR_WORKSPACE, "passed"),
        ("user", "Ana Silva", "failed"),
    ]
    assert items[2]["record"]["requirement_id"] == str(requirement_id)
    assert items[2]["category"] == "runs"
    assert items[2]["project"] == {"id": project_id, "name": "Shop"}
    assert all("field_changes" not in item for item in items)
    assert items[0]["timestamp"].tzinfo is not None


def test_a_user_without_a_full_name_shows_the_email(feed_db):
    project_id = uuid4()
    user = UserDB(id=uuid4(), email="bo@example.com", full_name=None, role="Tester", password_hash="x", is_active=True)
    feed_db.add(user)
    feed_db.commit()
    _row(feed_db, project_id, at=BASE, user_id=user.id)

    assert read_feed(feed_db, {project_id: "Shop"})["items"][0]["actor"]["name"] == "bo@example.com"


# covers: AC-5
def test_only_catalog_rows_with_a_summary_and_project_appear(feed_db):
    project_id = uuid4()
    shown = _row(feed_db, project_id, at=BASE)
    _row(feed_db, project_id, at=BASE, summary=None)  # written before this release
    _row(feed_db, project_id, at=BASE, action="LOGIN", module="USER")
    _row(feed_db, project_id, at=BASE, action="EXECUTE", module="EXECUTION")
    _row(feed_db, project_id, at=BASE, action="APPROVAL_RESET", module="TESTCASE")
    _row(feed_db, None, at=BASE)
    _row(feed_db, uuid4(), at=BASE)  # another project

    assert [i["id"] for i in read_feed(feed_db, {project_id: "Shop"})["items"]] == [shown.id]


# covers: AC-6
def test_paging_has_no_repeats_or_gaps_while_new_entries_arrive(feed_db):
    project_id = uuid4()
    rows = [_row(feed_db, project_id, at=BASE + timedelta(seconds=i)) for i in range(45)]
    # Two rows share one timestamp, so the id breaks the tie.
    rows.append(_row(feed_db, project_id, at=BASE + timedelta(seconds=20)))
    expected = [r.id for r in sorted(rows, key=lambda r: (r.timestamp, str(r.id)), reverse=True)]
    projects = {project_id: "Shop"}

    first = read_feed(feed_db, projects, limit=20)
    for i in range(3):
        _row(feed_db, project_id, at=BASE + timedelta(hours=1, seconds=i))
    second = read_feed(feed_db, projects, first["next_cursor"], limit=20)
    third = read_feed(feed_db, projects, second["next_cursor"], limit=20)

    seen = [i["id"] for page in (first, second, third) for i in page["items"]]
    assert len(seen) == len(set(seen)) == 46
    assert seen == expected
    assert third["next_cursor"] is None


def test_an_exact_page_has_no_next_cursor(feed_db):
    project_id = uuid4()
    for i in range(20):
        _row(feed_db, project_id, at=BASE + timedelta(seconds=i))

    assert read_feed(feed_db, {project_id: "Shop"}, limit=20)["next_cursor"] is None


def test_the_cursor_round_trips_in_naive_utc():
    row_id = uuid4()
    aware = datetime(2026, 12, 1, 10, 30, 0, 123456, tzinfo=timezone(timedelta(hours=2)))

    assert parse_cursor(encode_cursor(aware, row_id)) == (datetime(2026, 12, 1, 8, 30, 0, 123456), row_id)


@pytest.mark.parametrize("cursor", ["%%%", "bm90LWEtY3Vyc29y", encode_cursor(BASE, uuid4())[:-6] + "AAAA"])
def test_a_bad_cursor_raises(cursor):
    with pytest.raises(InvalidCursor):
        parse_cursor(cursor)


# ---------------------------------------------------------------- route: AC-9, AC-6, AC-12


def _url(project_id, **query):
    suffix = "&".join(f"{k}={v}" for k, v in query.items())
    return f"/api/v1/projects/{project_id}/activity" + (f"?{suffix}" if suffix else "")


# covers: AC-9, AC-12
def test_a_member_reads_the_project_feed(client, world, feed_on_rbac, sign_in):
    tester = sign_in("Tester", projects=[world.a_project])
    record_run_finished(world.a_project, uuid4(), _case(), "passed", 5, user_id=tester.id)
    record_run_finished(world.b_project, uuid4(), _case(), "passed", 5, user_id=tester.id)

    response = client.get(_url(world.a_project), headers=tester.headers)

    assert response.status_code == 200
    body = response.json()
    assert [i["summary"] for i in body["items"]] == ["Run of US01-TC01 passed in 5 s"]
    assert body["items"][0]["actor"] == {"kind": "user", "name": "Tester"}
    assert body["items"][0]["project"]["name"] == "Alpha"
    assert "field_changes" not in response.text
    assert body["next_cursor"] is None


# covers: AC-9
def test_the_project_feed_refuses_without_a_login(client, world, feed_on_rbac, monkeypatch):
    monkeypatch.setattr(auth_module, "is_running_tests", lambda: False)

    assert client.get(_url(world.a_project)).status_code == 401


# covers: AC-9
def test_the_project_feed_refuses_a_user_outside_the_project(client, world, feed_on_rbac, sign_in):
    tester = sign_in("Tester", projects=[world.b_project])

    assert client.get(_url(world.a_project), headers=tester.headers).status_code == 403


# covers: AC-9
def test_the_project_feed_answers_404_for_a_missing_project(client, world, feed_on_rbac, sign_in):
    admin = sign_in("Admin")

    assert client.get(_url(uuid4()), headers=admin.headers).status_code == 404


# covers: AC-6, AC-9
@pytest.mark.parametrize("query", [{"cursor": "%%%"}, {"limit": 0}, {"limit": 51}, {"limit": "x"}])
def test_the_project_feed_answers_422_for_a_bad_cursor_or_limit(client, world, feed_on_rbac, sign_in, query):
    admin = sign_in("Admin")

    assert client.get(_url(world.a_project, **query), headers=admin.headers).status_code == 422


# ---------------------------------------------------------------- AC-2 and AC-9: the all projects feed

ALL_URL = "/api/v1/dashboard/activity"


def _summaries(response):
    return [(i["project"]["name"], i["summary"]) for i in response.json()["items"]]


# covers: AC-2, AC-9
def test_an_admin_reads_every_project_in_the_all_projects_feed(client, world, feed_on_rbac, sign_in):
    admin = sign_in("Admin")
    record_run_finished(world.a_project, uuid4(), _case(), "passed", 5, user_id=admin.id)
    record_run_finished(world.b_project, uuid4(), _case(), "failed", 7, user_id=admin.id)

    response = client.get(ALL_URL, headers=admin.headers)

    assert response.status_code == 200
    assert _summaries(response) == [
        ("Beta", "Run of US01-TC01 failed in 7 s"),
        ("Alpha", "Run of US01-TC01 passed in 5 s"),
    ]
    assert "field_changes" not in response.text


# covers: AC-2, AC-9
def test_a_tester_reads_only_their_own_projects_in_the_all_projects_feed(client, world, feed_on_rbac, sign_in):
    tester = sign_in("Tester", projects=[world.a_project])
    record_run_finished(world.a_project, uuid4(), _case(), "passed", 5, user_id=tester.id)
    record_run_finished(world.b_project, uuid4(), _case(), "passed", 5, user_id=tester.id)

    response = client.get(ALL_URL, headers=tester.headers)

    assert response.status_code == 200
    assert _summaries(response) == [("Alpha", "Run of US01-TC01 passed in 5 s")]


# covers: AC-2
def test_a_deleted_project_drops_out_of_the_all_projects_feed(client, world, feed_on_rbac, sign_in):
    admin = sign_in("Admin")
    record_run_finished(world.a_project, uuid4(), _case(), "passed", 5, user_id=admin.id)
    record_run_finished(world.b_project, uuid4(), _case(), "passed", 5, user_id=admin.id)
    record_run_finished(uuid4(), uuid4(), _case(), "passed", 5, user_id=admin.id)  # a project long gone
    world.repo.delete_project(world.b_project)

    response = client.get(ALL_URL, headers=admin.headers)

    assert _summaries(response) == [("Alpha", "Run of US01-TC01 passed in 5 s")]


# covers: AC-2, AC-6
def test_the_all_projects_feed_pages_across_projects(client, world, feed_on_rbac, sign_in):
    admin = sign_in("Admin")
    for minute in range(3):
        _row(feed_on_rbac, world.a_project, at=BASE + timedelta(minutes=2 * minute), summary=f"a{minute}")
        _row(feed_on_rbac, world.b_project, at=BASE + timedelta(minutes=2 * minute + 1), summary=f"b{minute}")

    first = client.get(f"{ALL_URL}?limit=4", headers=admin.headers).json()
    second = client.get(f"{ALL_URL}?limit=4&cursor={first['next_cursor']}", headers=admin.headers).json()

    assert [i["summary"] for i in first["items"]] == ["b2", "a2", "b1", "a1"]
    assert [i["summary"] for i in second["items"]] == ["b0", "a0"]
    assert second["next_cursor"] is None


# covers: AC-9
def test_the_all_projects_feed_refuses_without_a_login(client, world, feed_on_rbac, monkeypatch):
    monkeypatch.setattr(auth_module, "is_running_tests", lambda: False)

    assert client.get(ALL_URL).status_code == 401


# covers: AC-9
@pytest.mark.parametrize("query", ["cursor=%25%25%25", "limit=0", "limit=51"])
def test_the_all_projects_feed_answers_422_for_a_bad_cursor_or_limit(client, world, feed_on_rbac, sign_in, query):
    admin = sign_in("Admin")

    assert client.get(f"{ALL_URL}?{query}", headers=admin.headers).status_code == 422


# ---------------------------------------------------------------- AC-6 and AC-12 on PostgreSQL


@pytest.mark.skipif(not os.environ.get("TEST_DATABASE_URL"), reason="needs TEST_DATABASE_URL (a local PostgreSQL)")
def test_paging_on_postgresql():
    engine = create_engine(os.environ["TEST_DATABASE_URL"])
    if engine.dialect.name != "postgresql":
        pytest.skip("TEST_DATABASE_URL is not PostgreSQL")
    Base.metadata.create_all(engine, tables=[Base.metadata.tables[name] for name in ["users", "auth_sessions", "auth_accounts", *FEED_TABLES]])
    session = sessionmaker(bind=engine)()
    project_id = uuid4()
    try:
        rows = [_row(session, project_id, at=BASE + timedelta(microseconds=i * 7)) for i in range(25)]
        rows.append(_row(session, project_id, at=rows[10].timestamp))
        expected = [r.id for r in sorted(rows, key=lambda r: (r.timestamp, r.id), reverse=True)]

        first = read_feed(session, {project_id: "Shop"}, limit=20)
        second = read_feed(session, {project_id: "Shop"}, first["next_cursor"], limit=20)

        assert [i["id"] for i in first["items"] + second["items"]] == expected
        assert second["next_cursor"] is None
    finally:
        session.rollback()
        session.execute(AuditLogDB.__table__.delete().where(AuditLogDB.project_ref == project_id))
        session.commit()
        session.close()
        engine.dispose()
