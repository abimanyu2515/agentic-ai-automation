"""GET /api/v1/auth/authorize: the answer the Next.js run guard relies on (spec 0014, AC-7)."""

import logging
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

import backend.dependencies.auth_dependencies as auth_module
from backend.main import app
from backend.models.execution_result import ExecutionResult, ExecutionStatus
from backend.repository.project_repository import JSONProjectRepository

URL = "/api/v1/auth/authorize"
VIEW = {"module": "Executions", "action": "view"}
CREATE = {"module": "Executions", "action": "create"}


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def world(tmp_path, monkeypatch):
    import backend.repository.project_repository as repo_module

    repo = JSONProjectRepository(tmp_path / "store.json")
    monkeypatch.setattr(repo_module, "_active_project_repo", repo)

    class World:
        pass

    state = World()
    state.repo = repo
    state.a = repo.create_project(name="Alpha", description="a", target_url="https://alpha.example.com").id
    state.b = repo.create_project(name="Beta", description="b", target_url="https://beta.example.com").id
    run = ExecutionResult(test_case_id=uuid4(), status=ExecutionStatus.PASSED, duration_seconds=1.0)
    repo.save_execution_result(state.a, run)
    state.run = run.id
    return state


def test_an_assigned_tester_is_allowed_by_project_and_by_execution(client, world, sign_in):
    tester = sign_in("Tester", projects=[world.a])
    for target in ({"project_id": world.a}, {"execution_id": world.run}):
        for check in (VIEW, CREATE):
            response = client.get(URL, params={**check, **target}, headers=tester.headers)
            assert response.status_code == 200
            assert response.json() == {"project_id": str(world.a)}


def test_no_login_is_401(client, world, sign_in, monkeypatch):
    sign_in("Tester")
    monkeypatch.setattr(auth_module, "is_running_tests", lambda: False)
    assert client.get(URL, params={**VIEW, "project_id": world.a}).status_code == 401


def test_a_stakeholder_may_not_start_runs(client, world, sign_in, caplog):
    stakeholder = sign_in("Stakeholder", projects=[world.a])
    with caplog.at_level(logging.WARNING):
        response = client.get(URL, params={**CREATE, "project_id": world.a}, headers=stakeholder.headers)
    assert response.status_code == 403
    assert "Executions" in response.json()["detail"]
    assert "reason=no_permission" in caplog.text


def test_another_projects_execution_is_403(client, world, sign_in):
    outsider = sign_in("Tester", projects=[world.b])
    for target in ({"project_id": world.a}, {"execution_id": world.run}):
        assert client.get(URL, params={**VIEW, **target}, headers=outsider.headers).status_code == 403


def test_unknown_project_or_execution_is_404(client, world, sign_in):
    admin = sign_in("Admin")
    for target in ({"project_id": uuid4()}, {"execution_id": uuid4()}):
        assert client.get(URL, params={**VIEW, **target}, headers=admin.headers).status_code == 404


def test_exactly_one_target_is_needed(client, world, sign_in):
    admin = sign_in("Admin")
    for target in ({}, {"project_id": world.a, "execution_id": world.run}, {"project_id": "nope"}):
        assert client.get(URL, params={**VIEW, **target}, headers=admin.headers).status_code == 422


def test_the_postgres_store_finds_the_project_of_a_run(monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import scoped_session, sessionmaker
    from sqlalchemy.pool import StaticPool

    from backend.database.db_models import ExecutionDB
    from backend.repository import postgres_project_repository as module

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    ExecutionDB.__table__.create(engine)
    session = scoped_session(sessionmaker(bind=engine))
    project_id, execution_id = uuid4(), uuid4()
    session.add(ExecutionDB(id=execution_id, project_id=project_id, test_case_id=uuid4(), status="passed", duration_seconds=1.0))
    session.commit()

    monkeypatch.setattr(module, "db_session", session)
    repo = module.PostgresProjectRepository()
    assert repo.get_execution_project_id(execution_id) == project_id
    assert repo.get_execution_project_id(uuid4()) is None
