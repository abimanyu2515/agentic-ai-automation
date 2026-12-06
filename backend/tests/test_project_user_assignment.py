"""Assigning a user to a JSON store project.

With the JSON store, a project lives only in the JSON file, but memberships
live in the SQL `project_users` table, whose foreign key points at `projects`.
Production's SQLite fallback enforces foreign keys, so these tests do too
(the shared `rbac_db` fixture turns them off, which hid this bug).
"""
from __future__ import annotations

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.main import app
from backend.repository.project_repository import JSONProjectRepository


@pytest.fixture(scope="module")
def fk_db():
    """SQLite with foreign keys ON and a `projects` table, like the real fallback."""
    import backend.database.db_models  # noqa: F401  (registers the tables)
    from backend.database.db import Base
    from backend.database.db_seeder import seed_database

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    @event.listens_for(engine, "connect")
    def _foreign_keys_on(dbapi_connection, _record):
        dbapi_connection.execute("PRAGMA foreign_keys=ON")

    tables = ["users", "roles", "permissions", "role_permissions", "projects", "project_users", "audit_logs"]
    Base.metadata.create_all(engine, tables=[Base.metadata.tables[name] for name in tables])
    session = sessionmaker(bind=engine)()
    seed_database(session)
    yield session
    session.close()
    engine.dispose()


@pytest.fixture
def world(tmp_path, fk_db):
    import backend.repository.project_repository as repo_module
    from backend.database.db_models import RoleDB, UserDB
    from backend.dependencies.auth_dependencies import get_db
    from backend.services.auth_service import create_access_token

    previous = repo_module._active_project_repo
    repo = JSONProjectRepository(tmp_path / "store.json")
    repo_module._active_project_repo = repo
    app.dependency_overrides[get_db] = lambda: fk_db

    def user(role):
        u = UserDB(id=uuid4(), email=f"{uuid4().hex}@example.com", full_name=role, role=role,
                   password_hash="unused", is_active=True)
        fk_db.add(u)
        fk_db.commit()
        return u

    admin = user("Superadmin")
    token = create_access_token(data={"sub": admin.email, "role": admin.role})
    project = repo.create_project(name="Alpha", description="d", target_url="https://alpha.example.com")
    yield {
        "db": fk_db, "project": project, "user": user,
        "headers": {"Authorization": f"Bearer {token}"},
        "role": lambda name: fk_db.query(RoleDB).filter(RoleDB.name == name).one(),
    }
    app.dependency_overrides.pop(get_db, None)
    repo_module._active_project_repo = previous


def _assign(client, world, member, role_name):
    return client.post(
        f"/api/v1/projects/{world['project'].id}/users",
        headers=world["headers"],
        json={"user_id": str(member.id), "role_id": str(world["role"](role_name).id)},
    )


def test_a_user_can_be_assigned_to_a_json_store_project(world):
    from backend.database.db_models import ProjectUserDB

    tester = world["user"]("Tester")

    response = _assign(TestClient(app), world, tester, "Tester")

    assert response.status_code == 200, response.text
    membership = world["db"].query(ProjectUserDB).filter(ProjectUserDB.user_id == tester.id).one()
    assert membership.project_id == world["project"].id


def test_reassigning_changes_the_role_without_a_second_membership(world):
    from backend.database.db_models import ProjectUserDB

    client = TestClient(app)
    member = world["user"]("Tester")
    _assign(client, world, member, "Tester")

    response = _assign(client, world, member, "Project Manager")

    assert response.status_code == 200, response.text
    rows = world["db"].query(ProjectUserDB).filter(ProjectUserDB.user_id == member.id).all()
    assert [row.role_id for row in rows] == [world["role"]("Project Manager").id]


def test_an_assigned_tester_can_open_the_project(world):
    from backend.services.auth_service import create_access_token

    client = TestClient(app)
    tester = world["user"]("Tester")
    _assign(client, world, tester, "Tester")
    token = create_access_token(data={"sub": tester.email, "role": tester.role})

    response = client.get(f"/api/v1/projects/{world['project'].id}",
                          headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 200, response.text
