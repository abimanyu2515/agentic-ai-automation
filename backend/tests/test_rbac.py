import pytest
from fastapi.testclient import TestClient
from uuid import uuid4
from backend.main import app
from backend.database.db import SessionLocal
from backend.database.db_models import AuthAccountDB, UserDB
from backend.services.auth_service import create_session, verify_password
from backend.database.db_seeder import DEVELOPMENT_USER_PASSWORD

client = TestClient(app)

@pytest.fixture(scope="module")
def setup_db():
    db = SessionLocal()
    from backend.database.db_seeder import seed_database
    seed_database(db)
    yield db
    db.close()


def signed_in(db, email):
    """Bearer headers for a seeded user. Sign in itself is Better Auth's, in Next.js (spec 0027)."""
    user = db.query(UserDB).filter(UserDB.email == email).one()
    return {"Authorization": f"Bearer {create_session(db, user.id)}"}


def test_seeded_users_share_admin_password_and_include_requested_admin(setup_db):
    emails = [
        "dev@agenticai.com",
        "admin@agenticai.com",
        "pm@agenticai.com",
        "tester@agenticai.com",
        "stakeholder@agenticai.com",
        "bmw250406@gmail.com",
    ]
    users = setup_db.query(UserDB).filter(UserDB.email.in_(emails)).all()
    users_by_email = {user.email: user for user in users}

    assert set(users_by_email) == set(emails)
    for user in users:
        assert user.approval_status == "approved" and user.email_verified
        account = setup_db.query(AuthAccountDB).filter(
            AuthAccountDB.user_id == user.id, AuthAccountDB.provider_id == "credential"
        ).one()
        assert verify_password(DEVELOPMENT_USER_PASSWORD, account.password)
    assert users_by_email["bmw250406@gmail.com"].role == "Admin"

    response = client.get("/api/v1/auth/me", headers=signed_in(setup_db, "bmw250406@gmail.com"))
    assert response.status_code == 200
    assert response.json()["role"] == "Admin"


def test_the_old_login_routes_are_gone(setup_db):
    for path in ("/api/v1/auth/login", "/api/v1/auth/refresh", "/api/v1/auth/logout"):
        assert client.post(path, json={}).status_code in (404, 405)


def test_admin_list_users_forbidden(setup_db):
    # Log in as a stakeholder who has restricted permissions
    headers = signed_in(setup_db, "stakeholder@agenticai.com")
    response = client.get("/api/v1/admin/users", headers=headers)
    assert response.status_code == 403

def test_admin_list_users_success(setup_db):
    # Log in as Superadmin
    headers = signed_in(setup_db, "dev@agenticai.com")
    response = client.get("/api/v1/admin/users", headers=headers)
    assert response.status_code == 200
    users = response.json()
    assert len(users) >= 5
    assert any(u["email"] == "dev@agenticai.com" for u in users)

def test_admin_roles_and_permissions(setup_db):
    headers = signed_in(setup_db, "dev@agenticai.com")

    # 1. List roles
    response = client.get("/api/v1/admin/roles", headers=headers)
    assert response.status_code == 200
    roles = response.json()
    assert any(r["name"] == "Tester" for r in roles)

    # 2. Get permissions matrix
    response = client.get("/api/v1/admin/permissions", headers=headers)
    assert response.status_code == 200
    matrix = response.json()
    assert "permissions" in matrix
    assert "role_permissions" in matrix

    # 3. Create a new custom role
    custom_role_name = f"CustomRole-{uuid4()}"
    response = client.post(
        "/api/v1/admin/roles",
        json={"name": custom_role_name},
        headers=headers
    )
    assert response.status_code == 200
    role_id = response.json()["role_id"]

    # Verify custom role appears in list
    response = client.get("/api/v1/admin/roles", headers=headers)
    assert any(r["id"] == role_id for r in response.json())

def test_audit_logs_retrieval(setup_db):
    headers = signed_in(setup_db, "dev@agenticai.com")

    response = client.get("/api/v1/admin/audit-logs", headers=headers)
    assert response.status_code == 200
    logs = response.json()
    assert isinstance(logs, list)
