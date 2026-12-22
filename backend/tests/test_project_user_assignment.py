"""Assigning a user to a JSON store project.

With the JSON store, a project lives only in the JSON file, but memberships
live in the SQL `project_users` table, whose foreign key points at `projects`.
Production's SQLite fallback enforces foreign keys, so these tests do too
(the shared `rbac_db` fixture turns them off, which hid this bug).
"""
from __future__ import annotations

from datetime import datetime, timezone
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

    tables = ["users", "auth_sessions", "auth_accounts", "roles", "permissions", "role_permissions", "projects", "project_users", "audit_logs"]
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
    from backend.services.auth_service import create_session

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
    token = create_session(fk_db, admin.id)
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
    from backend.services.auth_service import create_session

    client = TestClient(app)
    tester = world["user"]("Tester")
    _assign(client, world, tester, "Tester")
    token = create_session(world["db"], tester.id)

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
    Base.metadata.create_all(engine, tables=[Base.metadata.tables[n] for n in ("users", "auth_sessions", "auth_accounts", "roles", "project_users")])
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
    Base.metadata.create_all(engine, tables=[Base.metadata.tables[n] for n in ("users", "auth_sessions", "auth_accounts", "audit_logs")])
    db = sessionmaker(bind=engine)()
    project_id = uuid4()

    log_audit(db, None, project_id, "update", "project", {"name": "Alpha"})

    entry = db.query(AuditLogDB).one()
    assert entry.project_id is None
    assert entry.field_changes == {"name": "Alpha", "project_id": str(project_id)}
    db.close()
    engine.dispose()


def _token_headers(member):
    from sqlalchemy.orm import object_session

    from backend.services.auth_service import create_session

    token = create_session(object_session(member), member.id)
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


# Bad IDs in the assignment body used to answer 500: a malformed ID raised
# ValueError in the route, and an unknown one failed the foreign key.
@pytest.mark.parametrize("field", ["user_id", "role_id"])
def test_a_malformed_id_is_rejected_with_422(world, field):
    tester = world["user"]("Tester")
    body = {"user_id": str(tester.id), "role_id": str(world["role"]("Tester").id), field: "not-a-uuid"}

    response = TestClient(app).post(f"/api/v1/projects/{world['project'].id}/users", headers=world["headers"], json=body)

    assert response.status_code == 422, response.text
    assert response.json()["detail"][0]["loc"] == ["body", field]


@pytest.mark.parametrize("field, detail", [("user_id", "User not found"), ("role_id", "Role not found")])
def test_an_unknown_id_is_not_found_and_writes_nothing(world, field, detail):
    from backend.database.db_models import ProjectUserDB

    tester = world["user"]("Tester")
    body = {"user_id": str(tester.id), "role_id": str(world["role"]("Tester").id), field: str(uuid4())}

    response = TestClient(app).post(f"/api/v1/projects/{world['project'].id}/users", headers=world["headers"], json=body)

    assert response.status_code == 404, response.text
    assert response.json() == {"detail": detail}
    assert world["db"].query(ProjectUserDB).filter(ProjectUserDB.project_id == world["project"].id).count() == 0


def test_a_valid_assignment_still_works_after_a_refused_one(world):
    client = TestClient(app)
    tester = world["user"]("Tester")
    client.post(
        f"/api/v1/projects/{world['project'].id}/users",
        headers=world["headers"],
        json={"user_id": str(uuid4()), "role_id": str(world["role"]("Tester").id)},
    )

    response = _assign(client, world, tester, "Tester")

    assert response.status_code == 200, response.text


# ---------------------------------------------------------------- access (spec 0009)


def _member_manager_role(db):
    """A custom role with Users edit, so access can be tested apart from the permission."""
    from backend.database.db_models import PermissionDB, RoleDB, RolePermissionDB

    role = db.query(RoleDB).filter(RoleDB.name == "Member Manager").first()
    if role is None:
        role = RoleDB(id=uuid4(), name="Member Manager")
        db.add(role)
        for action in ("view", "edit"):
            permission = db.query(PermissionDB).filter(
                PermissionDB.module == "Users", PermissionDB.action == action
            ).one()
            db.add(RolePermissionDB(id=uuid4(), role_id=role.id, permission_id=permission.id))
        db.commit()
    return role


def _assign_as(client, world, headers, member, role_name, project_id=None):
    return client.post(
        f"/api/v1/projects/{project_id or world['project'].id}/users",
        headers=headers,
        json={"user_id": str(member.id), "role_id": str(world["role"](role_name).id)},
    )


def _memberships(world):
    from backend.database.db_models import ProjectUserDB

    return world["db"].query(ProjectUserDB).filter(ProjectUserDB.project_id == world["project"].id).count()


# covers: AC-3
def test_a_user_outside_the_project_cannot_assign_members(world):
    _member_manager_role(world["db"])
    outsider = world["user"]("Member Manager")
    tester = world["user"]("Tester")

    response = _assign_as(TestClient(app), world, _token_headers(outsider), tester, "Tester")

    assert response.status_code == 403, response.text
    assert _memberships(world) == 0


# covers: AC-3
def test_a_project_member_without_users_edit_cannot_assign_members(world):
    client = TestClient(app)
    tester = world["user"]("Tester")
    _assign(client, world, tester, "Tester")
    newcomer = world["user"]("Tester")

    response = _assign_as(client, world, _token_headers(tester), newcomer, "Tester")

    assert response.status_code == 403, response.text
    assert _memberships(world) == 1


def test_a_project_member_with_users_edit_can_assign_members(world):
    client = TestClient(app)
    _member_manager_role(world["db"])
    manager = world["user"]("Member Manager")
    _assign(client, world, manager, "Member Manager")
    tester = world["user"]("Tester")

    response = _assign_as(client, world, _token_headers(manager), tester, "Tester")

    assert response.status_code == 200, response.text
    assert _memberships(world) == 2


# covers: AC-3
def test_assigning_to_a_missing_project_is_404(world):
    tester = world["user"]("Tester")

    response = _assign_as(TestClient(app), world, world["headers"], tester, "Tester", project_id=uuid4())

    assert response.status_code == 404, response.text


def test_assigning_without_login_is_refused(world, monkeypatch):
    import backend.dependencies.auth_dependencies as auth_module

    monkeypatch.setattr(auth_module, "is_running_tests", lambda: False)
    tester = world["user"]("Tester")

    response = _assign_as(TestClient(app), world, {}, tester, "Tester")

    assert response.status_code == 401, response.text


# ---------------------------------------------------------------- request body and audit


@pytest.mark.parametrize("missing", ["user_id", "role_id"])
def test_a_body_without_an_id_is_rejected_with_422(world, missing):
    tester = world["user"]("Tester")
    body = {"user_id": str(tester.id), "role_id": str(world["role"]("Tester").id)}
    del body[missing]

    response = TestClient(app).post(f"/api/v1/projects/{world['project'].id}/users", headers=world["headers"], json=body)

    assert response.status_code == 422, response.text
    assert _memberships(world) == 0


def test_assigning_and_reassigning_write_create_then_update_audit_entries(world):
    from backend.database.db_models import AuditLogDB

    client = TestClient(app)
    member = world["user"]("Tester")
    tester_role, manager_role = world["role"]("Tester").id, world["role"]("Project Manager").id
    _assign(client, world, member, "Tester")
    _assign(client, world, member, "Project Manager")

    entries = (
        world["db"].query(AuditLogDB)
        .filter(AuditLogDB.project_id == world["project"].id, AuditLogDB.module == "USER")
        .order_by(AuditLogDB.timestamp)
        .all()
    )

    assert [entry.action for entry in entries] == ["CREATE", "UPDATE"]
    assert entries[1].field_changes == {"role_id": {"old": str(tester_role), "new": str(manager_role)}}


def test_a_refused_assignment_writes_no_audit_entry(world):
    from backend.database.db_models import AuditLogDB

    tester = world["user"]("Tester")
    body = {"user_id": str(tester.id), "role_id": str(uuid4())}

    TestClient(app).post(f"/api/v1/projects/{world['project'].id}/users", headers=world["headers"], json=body)

    assert world["db"].query(AuditLogDB).filter(AuditLogDB.project_id == world["project"].id).count() == 0


# ---------------------------------------------------------------- assign_user


@pytest.mark.parametrize("unknown", ["user", "role"])
def test_assign_user_checks_ids_before_adding_a_placeholder_project_row(fk_db, unknown):
    from types import SimpleNamespace

    from sqlalchemy import func, select

    from backend.database.db_models import ProjectDB, RoleDB, UserDB
    from backend.services.project_membership import assign_user

    member = UserDB(id=uuid4(), email=f"{uuid4().hex}@example.com", full_name="m", role="Tester",
                    password_hash="unused", is_active=True)
    fk_db.add(member)
    fk_db.commit()
    role_id = fk_db.query(RoleDB).filter(RoleDB.name == "Tester").one().id
    project = SimpleNamespace(id=uuid4(), name="Gamma", framework="playwright")
    user_id = uuid4() if unknown == "user" else member.id
    role_id = uuid4() if unknown == "role" else role_id

    with pytest.raises(LookupError, match=f"{unknown.capitalize()} not found"):
        assign_user(fk_db, project, user_id, role_id)

    rows = fk_db.execute(select(func.count()).select_from(ProjectDB).where(ProjectDB.id == project.id)).scalar()
    assert rows == 0
    fk_db.rollback()


# ---------------------------------------------------------------- one membership per user and project


def _member_and_roles(db):
    from backend.database.db_models import RoleDB, UserDB

    member = UserDB(id=uuid4(), email=f"{uuid4().hex}@example.com", full_name="m", role="Tester",
                    password_hash="unused", is_active=True)
    db.add(member)
    db.commit()
    role = lambda name: db.query(RoleDB).filter(RoleDB.name == name).one().id  # noqa: E731
    return member, role("Tester"), role("Project Manager")


def test_the_database_refuses_a_second_membership_for_the_same_user(fk_db):
    from types import SimpleNamespace

    from sqlalchemy.exc import IntegrityError

    from backend.database.db_models import ProjectUserDB
    from backend.services.project_membership import ensure_project_row

    member, tester, manager = _member_and_roles(fk_db)
    project = SimpleNamespace(id=uuid4(), name="Delta", framework="playwright")
    ensure_project_row(fk_db, project)
    fk_db.add(ProjectUserDB(project_id=project.id, user_id=member.id, role_id=tester))
    fk_db.commit()

    fk_db.add(ProjectUserDB(project_id=project.id, user_id=member.id, role_id=manager))
    with pytest.raises(IntegrityError):
        fk_db.commit()
    fk_db.rollback()

    assert fk_db.query(ProjectUserDB).filter(ProjectUserDB.user_id == member.id).count() == 1


def test_a_membership_added_meanwhile_by_another_request_becomes_a_role_change(fk_db, monkeypatch):
    """Two assignments of one user at once: both see no membership, one inserts
    first, and the other must change that row's role instead of failing."""
    from types import SimpleNamespace

    import backend.services.project_membership as membership
    from backend.database.db_models import ProjectUserDB

    member, tester, manager = _member_and_roles(fk_db)
    project = SimpleNamespace(id=uuid4(), name="Epsilon", framework="playwright")
    membership.ensure_project_row(fk_db, project)
    fk_db.add(ProjectUserDB(project_id=project.id, user_id=member.id, role_id=tester))
    fk_db.commit()
    real_lookup, calls = membership._membership, []

    def lookup_that_missed_the_other_request(db, project_id, user_id):
        calls.append(user_id)
        return None if len(calls) == 1 else real_lookup(db, project_id, user_id)

    monkeypatch.setattr(membership, "_membership", lookup_that_missed_the_other_request)

    action, changes = membership.assign_user(fk_db, project, member.id, manager)

    assert action == "UPDATE"
    assert changes == {"role_id": {"old": str(tester), "new": str(manager)}}
    rows = fk_db.query(ProjectUserDB).filter(ProjectUserDB.user_id == member.id).all()
    assert [row.role_id for row in rows] == [manager]


# ---------------------------------------------------------------- deleting a project
# Regression: deleting a JSON store project left its SQL placeholder `projects`
# row live and its `project_users` memberships behind.


def _project_row(db, project_id):
    from sqlalchemy import select

    from backend.services.project_membership import _projects_table

    projects = _projects_table(["id", "is_deleted", "deleted_at"])
    return db.execute(select(projects.c.is_deleted, projects.c.deleted_at).where(projects.c.id == project_id)).one()


def _delete(client, world, project_id=None):
    return client.delete(f"/api/v1/projects/{project_id or world['project'].id}", headers=world["headers"])


def test_deleting_a_json_project_removes_its_memberships(world):
    client = TestClient(app)
    _assign(client, world, world["user"]("Tester"), "Tester")
    _assign(client, world, world["user"]("Tester"), "Tester")

    response = _delete(client, world)

    assert response.status_code == 200, response.text
    assert _memberships(world) == 0


def test_deleting_a_json_project_marks_its_placeholder_row_deleted(world):
    client = TestClient(app)
    _assign(client, world, world["user"]("Tester"), "Tester")

    _delete(client, world)

    is_deleted, deleted_at = _project_row(world["db"], world["project"].id)
    assert is_deleted is True
    assert deleted_at is not None


def test_deleting_one_project_keeps_another_projects_memberships(world, tmp_path):
    from backend.database.db_models import ProjectUserDB
    from backend.repository.project_repository import get_project_repository

    client = TestClient(app)
    other = get_project_repository().create_project(name="Beta", description="d", target_url="https://beta.example.com")
    member = world["user"]("Tester")
    _assign(client, world, member, "Tester")
    _assign_as(client, world, world["headers"], member, "Tester", project_id=other.id)

    _delete(client, world)

    remaining = world["db"].query(ProjectUserDB).filter(ProjectUserDB.user_id == member.id).all()
    assert [row.project_id for row in remaining] == [other.id]
    assert _project_row(world["db"], other.id)[0] is False


def test_a_deleted_project_no_longer_counts_toward_a_members_projects(world):
    from backend.dependencies.auth_dependencies import accessible_project_ids

    client = TestClient(app)
    member = world["user"]("Tester")
    _assign(client, world, member, "Tester")

    _delete(client, world)

    assert world["project"].id not in accessible_project_ids(member, world["db"])


def test_a_cleanup_failure_still_answers_that_the_project_was_deleted(world, monkeypatch, caplog):
    import backend.main as main_module

    def broken(db, project_id):
        raise RuntimeError("database went away")

    monkeypatch.setattr(main_module, "release_deleted_project", broken)

    response = _delete(TestClient(app), world)

    assert response.status_code == 200, response.text
    assert "Project memberships were not removed" in caplog.text


def test_release_keeps_the_first_deleted_at_of_a_row_already_marked(fk_db):
    from types import SimpleNamespace

    from sqlalchemy import update

    from backend.services.project_membership import _projects_table, ensure_project_row, release_deleted_project

    project = SimpleNamespace(id=uuid4(), name="Gamma", framework="playwright")
    ensure_project_row(fk_db, project)
    first = datetime(2026, 1, 2, tzinfo=timezone.utc)
    projects = _projects_table(["id", "is_deleted", "deleted_at"])
    fk_db.execute(update(projects).where(projects.c.id == project.id).values(is_deleted=True, deleted_at=first))
    fk_db.commit()

    release_deleted_project(fk_db, project.id)

    assert _project_row(fk_db, project.id)[1].replace(tzinfo=timezone.utc) == first


def test_release_works_on_a_projects_table_without_deleted_at():
    from sqlalchemy import text

    import backend.database.db_models  # noqa: F401
    from backend.database.db import Base
    from backend.services.project_membership import release_deleted_project

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE projects (id CHAR(32) PRIMARY KEY, name VARCHAR(200), is_deleted BOOLEAN NOT NULL)"))
    Base.metadata.create_all(engine, tables=[Base.metadata.tables[n] for n in ("users", "auth_sessions", "auth_accounts", "roles", "project_users")])
    db = sessionmaker(bind=engine)()
    project_id = uuid4()
    db.execute(text("INSERT INTO projects (id, name, is_deleted) VALUES (:i, 'Old', 0)"), {"i": project_id.hex})
    db.commit()

    release_deleted_project(db, project_id)

    assert db.execute(text("SELECT is_deleted FROM projects")).scalar() == 1
    db.close()
    engine.dispose()
