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


def test_assigning_when_the_project_row_already_exists_adds_no_second_row(world):
    """The PostgreSQL case: the projects row is already there."""
    from sqlalchemy import func, select

    from backend.database.db_models import ProjectDB
    from backend.services.project_membership import ensure_project_row

    db, project = world["db"], world["project"]
    ensure_project_row(db, project)
    db.commit()

    response = _assign(TestClient(app), world, world["user"]("Tester"), "Tester")

    assert response.status_code == 200, response.text
    assert db.execute(select(func.count()).select_from(ProjectDB.__table__)
                      .where(ProjectDB.__table__.c.id == project.id)).scalar() == 1


def test_a_placeholder_inserted_meanwhile_by_another_request_is_not_an_error(world):
    """Two assignments to a fresh project at once: both may try to insert."""
    from sqlalchemy import func, select

    from backend.database.db_models import ProjectDB
    from backend.services.project_membership import _insert_placeholder

    db, project = world["db"], world["project"]
    _insert_placeholder(db, project)

    _insert_placeholder(db, project)
    db.commit()

    assert db.execute(select(func.count()).select_from(ProjectDB.__table__)
                      .where(ProjectDB.__table__.c.id == project.id)).scalar() == 1


# The projects table of an install made before the bug, self healing,
# accessibility and visual columns were added. create_all never adds them.
OLD_PROJECTS_DDL = """
CREATE TABLE projects (
    id CHAR(32) NOT NULL PRIMARY KEY,
    owner_id CHAR(32), created_by CHAR(32),
    name VARCHAR(200) NOT NULL, description TEXT NOT NULL,
    line_of_business VARCHAR(100) NOT NULL, framework VARCHAR(100) NOT NULL,
    jira_project_key VARCHAR(100), target_url VARCHAR(500),
    target_username VARCHAR(255), target_password_enc VARCHAR(500),
    is_safe_test_environment BOOLEAN NOT NULL DEFAULT false, rag_dataset_id VARCHAR(100),
    created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL,
    is_deleted BOOLEAN NOT NULL, deleted_at DATETIME, deleted_by CHAR(32)
)
"""


def test_assigning_works_on_an_older_sqlite_schema(tmp_path):
    from types import SimpleNamespace

    from sqlalchemy import text

    import backend.database.db_models  # noqa: F401
    from backend.database.db import Base
    from backend.database.db_models import ProjectUserDB, RoleDB, UserDB
    from backend.services.project_membership import assign_user

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    @event.listens_for(engine, "connect")
    def _foreign_keys_on(dbapi_connection, _record):
        dbapi_connection.execute("PRAGMA foreign_keys=ON")

    with engine.begin() as conn:
        conn.execute(text(OLD_PROJECTS_DDL))
    Base.metadata.create_all(engine, tables=[Base.metadata.tables[n] for n in ("users", "roles", "project_users")])
    db = sessionmaker(bind=engine)()
    role = RoleDB(id=uuid4(), name="Tester")
    member = UserDB(id=uuid4(), email=f"{uuid4().hex}@example.com", full_name="T", role="Tester",
                    password_hash="unused", is_active=True)
    db.add_all([role, member])
    db.commit()
    project = SimpleNamespace(id=uuid4(), name="Alpha", framework="playwright")

    action, _ = assign_user(db, project, member.id, role.id)

    assert action == "CREATE"
    assert db.query(ProjectUserDB).filter(ProjectUserDB.user_id == member.id).one().project_id == project.id
    db.close()
    engine.dispose()


def test_audit_entry_is_kept_on_an_older_sqlite_schema():
    """The project check must not load every model column, or an older
    `projects` table fails the query and the audit entry is silently lost."""
    from sqlalchemy import text

    import backend.database.db_models  # noqa: F401
    from backend.database.db import Base
    from backend.database.db_models import AuditLogDB
    from backend.services.audit_service import log_audit

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    @event.listens_for(engine, "connect")
    def _foreign_keys_on(dbapi_connection, _record):
        dbapi_connection.execute("PRAGMA foreign_keys=ON")

    with engine.begin() as conn:
        conn.execute(text(OLD_PROJECTS_DDL))
    Base.metadata.create_all(engine, tables=[Base.metadata.tables[n] for n in ("users", "audit_logs")])
    db = sessionmaker(bind=engine)()
    project_id = uuid4()

    log_audit(db, None, project_id, "update", "project", {"name": "Alpha"})

    entry = db.query(AuditLogDB).one()
    assert entry.project_id is None
    assert entry.field_changes == {"name": "Alpha", "project_id": str(project_id)}
    db.close()
    engine.dispose()


def _token_headers(member):
    from backend.services.auth_service import create_access_token

    token = create_access_token(data={"sub": member.email, "role": member.role})
    return {"Authorization": f"Bearer {token}"}


def _team_lead_role(db):
    """A custom role an admin made, with Users view. No seeded role has that
    permission except Superadmin and Admin, who may open every project."""
    from backend.database.db_models import PermissionDB, RoleDB, RolePermissionDB

    role = db.query(RoleDB).filter(RoleDB.name == "Team Lead").first()
    if role is None:
        role = RoleDB(id=uuid4(), name="Team Lead")
        db.add(role)
        permission = db.query(PermissionDB).filter(
            PermissionDB.module == "Users", PermissionDB.action == "view"
        ).one()
        db.add(RolePermissionDB(id=uuid4(), role_id=role.id, permission_id=permission.id))
        db.commit()
    return role


def test_the_member_list_is_refused_to_a_user_outside_the_project(world):
    client = TestClient(app)
    _assign(client, world, world["user"]("Tester"), "Tester")
    _team_lead_role(world["db"])
    outsider = world["user"]("Team Lead")

    response = client.get(f"/api/v1/projects/{world['project'].id}/users", headers=_token_headers(outsider))

    assert response.status_code == 403, response.text


def test_a_project_member_can_list_the_members(world):
    client = TestClient(app)
    tester = world["user"]("Tester")
    _team_lead_role(world["db"])
    lead = world["user"]("Team Lead")
    _assign(client, world, tester, "Tester")
    _assign(client, world, lead, "Team Lead")

    response = client.get(f"/api/v1/projects/{world['project'].id}/users", headers=_token_headers(lead))

    assert response.status_code == 200, response.text
    assert {row["user_id"] for row in response.json()} == {str(tester.id), str(lead.id)}


def test_the_member_list_of_a_missing_project_is_404(world):
    response = TestClient(app).get(f"/api/v1/projects/{uuid4()}/users", headers=world["headers"])

    assert response.status_code == 404, response.text
