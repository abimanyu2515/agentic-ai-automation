"""Replacing a role's permissions (POST /admin/permissions).

Regression: bad IDs answered 500. A malformed ID raised ValueError, sometimes
after the old permissions were already deleted in the session, and an unknown
ID failed the foreign key and left the session needing a rollback."""
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend.database.db_models import AuditLogDB, PermissionDB, RoleDB, RolePermissionDB
from backend.main import app
from backend.tests.test_project_user_assignment import fk_db, world  # noqa: F401  (fixtures)

URL = "/api/v1/admin/permissions"


@pytest.fixture
def role(world):
    """A role holding the first two permissions, plus a third it does not hold."""
    db = world["db"]
    role = RoleDB(id=uuid4(), name=f"Reviewer {uuid4().hex[:8]}")
    db.add(role)
    permissions = [p.id for p in db.query(PermissionDB).order_by(PermissionDB.module, PermissionDB.action).limit(3)]
    for permission_id in permissions[:2]:
        db.add(RolePermissionDB(id=uuid4(), role_id=role.id, permission_id=permission_id))
    db.commit()
    role.held, role.spare = set(permissions[:2]), permissions[2]
    return role


def _held(world, role):
    return {rp.permission_id for rp in world["db"].query(RolePermissionDB).filter(RolePermissionDB.role_id == role.id)}


def _audits(world, role):
    return [
        entry for entry in world["db"].query(AuditLogDB).filter(AuditLogDB.module == "PERMISSION")
        if entry.field_changes.get("role_name") == role.name
    ]


def test_the_role_gets_exactly_the_sent_permissions(world, role):
    sent = [*role.held, role.spare][1:]

    response = TestClient(app).post(URL, headers=world["headers"], json={
        "role_id": str(role.id), "permission_ids": [str(p) for p in sent],
    })

    assert response.status_code == 200, response.text
    assert _held(world, role) == set(sent)
    assert [entry.field_changes["permission_count"] for entry in _audits(world, role)] == [2]


@pytest.mark.parametrize("field", ["role_id", "permission_ids"])
def test_a_malformed_id_is_rejected_with_422_and_changes_nothing(world, role, field):
    body = {"role_id": str(role.id), "permission_ids": [str(role.spare)]}
    body[field] = "not-a-uuid" if field == "role_id" else [str(role.spare), "not-a-uuid"]

    response = TestClient(app).post(URL, headers=world["headers"], json=body)
    world["db"].commit()  # what the next request on a reused session would do

    assert response.status_code == 422, response.text
    assert _held(world, role) == role.held


@pytest.mark.parametrize("permission_ids", [["spare"], []])
def test_an_unknown_role_is_not_found(world, role, permission_ids):
    body = {"role_id": str(uuid4()), "permission_ids": [str(role.spare) for _ in permission_ids]}

    response = TestClient(app).post(URL, headers=world["headers"], json=body)

    assert response.status_code == 404, response.text
    assert response.json() == {"detail": "Role not found"}


def test_an_unknown_permission_is_not_found_and_changes_nothing(world, role):
    body = {"role_id": str(role.id), "permission_ids": [str(role.spare), str(uuid4())]}

    response = TestClient(app).post(URL, headers=world["headers"], json=body)
    world["db"].commit()

    assert response.status_code == 404, response.text
    assert response.json() == {"detail": "Permission not found"}
    assert _held(world, role) == role.held
    assert _audits(world, role) == []


def test_the_session_still_works_after_a_refused_update(world, role):
    client = TestClient(app)
    client.post(URL, headers=world["headers"], json={"role_id": str(role.id), "permission_ids": [str(uuid4())]})

    response = client.post(URL, headers=world["headers"], json={
        "role_id": str(role.id), "permission_ids": [str(role.spare)],
    })

    assert response.status_code == 200, response.text
    assert _held(world, role) == {role.spare}


# ---------------------------------------------------------------- access and request body


def _headers_for(user):
    from sqlalchemy.orm import object_session

    from backend.services.auth_service import create_session

    return {"Authorization": f"Bearer {create_session(object_session(user), user.id)}"}


@pytest.mark.parametrize("role_name", ["Tester", "Project Manager"])
def test_a_role_without_permissions_edit_cannot_change_permissions(world, role, role_name):
    caller = world["user"](role_name)

    response = TestClient(app).post(URL, headers=_headers_for(caller), json={
        "role_id": str(role.id), "permission_ids": [str(role.spare)],
    })

    assert response.status_code == 403, response.text
    assert _held(world, role) == role.held


def test_changing_permissions_without_login_is_refused(world, role, monkeypatch):
    import backend.dependencies.auth_dependencies as auth_module

    monkeypatch.setattr(auth_module, "is_running_tests", lambda: False)

    response = TestClient(app).post(URL, json={"role_id": str(role.id), "permission_ids": []})

    assert response.status_code == 401, response.text
    assert _held(world, role) == role.held


@pytest.mark.parametrize("body", [
    {"permission_ids": []},
    {"role_id": "ROLE"},
    {"role_id": "ROLE", "permission_ids": "not a list"},
])
def test_an_incomplete_body_is_rejected_with_422(world, role, body):
    body = {key: str(role.id) if value == "ROLE" else value for key, value in body.items()}

    response = TestClient(app).post(URL, headers=world["headers"], json=body)

    assert response.status_code == 422, response.text
    assert _held(world, role) == role.held


def test_an_empty_list_removes_every_permission(world, role):
    response = TestClient(app).post(URL, headers=world["headers"], json={"role_id": str(role.id), "permission_ids": []})

    assert response.status_code == 200, response.text
    assert _held(world, role) == set()


def test_the_audit_entry_names_the_role_and_the_caller(world, role):
    from backend.database.db_models import UserDB

    TestClient(app).post(URL, headers=world["headers"], json={
        "role_id": str(role.id), "permission_ids": [str(role.spare)],
    })

    [entry] = _audits(world, role)
    admin_email = _email_from(world)
    assert entry.action == "UPDATE"
    assert entry.project_id is None
    assert entry.user_id == world["db"].query(UserDB).filter(UserDB.email == admin_email).one().id
    assert entry.field_changes == {"role_name": role.name, "permission_count": 1}


def _email_from(world):
    from backend.dependencies.auth_dependencies import session_user

    return session_user(world["db"], world["headers"]["Authorization"].split()[1]).email


# ---------------------------------------------------------------- replace_role_permissions


def test_the_service_returns_the_role_it_changed(world, role):
    from backend.services.role_permissions import replace_role_permissions

    changed = replace_role_permissions(world["db"], role.id, [role.spare])

    assert changed.id == role.id
    assert _held(world, role) == {role.spare}


def test_other_roles_keep_their_permissions(world, role):
    from backend.services.role_permissions import replace_role_permissions

    tester = world["role"]("Tester")
    before = _held(world, tester)

    replace_role_permissions(world["db"], role.id, [role.spare])

    assert _held(world, tester) == before


def test_a_repeated_permission_id_is_stored_once(world, role):
    from backend.services.role_permissions import replace_role_permissions

    replace_role_permissions(world["db"], role.id, [role.spare, role.spare])

    rows = world["db"].query(RolePermissionDB).filter(RolePermissionDB.role_id == role.id).count()
    assert rows == 1


def test_a_database_error_rolls_back_and_keeps_the_old_permissions(world, role, monkeypatch):
    from sqlalchemy.exc import OperationalError

    from backend.services.role_permissions import replace_role_permissions

    db = world["db"]

    def failing_commit():
        raise OperationalError("COMMIT", {}, Exception("database went away"))

    monkeypatch.setattr(db, "commit", failing_commit)
    with pytest.raises(OperationalError):
        replace_role_permissions(db, role.id, [role.spare])
    monkeypatch.undo()

    assert _held(world, role) == role.held


def test_a_repeated_permission_id_is_counted_once_in_the_audit(world, role):
    TestClient(app).post(URL, headers=world["headers"], json={
        "role_id": str(role.id), "permission_ids": [str(role.spare), str(role.spare)],
    })

    [entry] = _audits(world, role)
    assert entry.field_changes["permission_count"] == 1
