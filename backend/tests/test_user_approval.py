"""Sign up requests (spec 0027): an Admin approves a pending user with a role,
or rejects them, which deletes them. The applicant gets an email either way,
and a failed email never undoes the decision."""
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend.database.db_models import AuditLogDB, AuthAccountDB, AuthSessionDB, UserDB
from backend.main import app
from backend.services import user_approval_service
from backend.services.auth_service import create_session


class FakeSender:
    configured = True

    def __init__(self, fail=False):
        self.sent = []
        self.fail = fail

    def send(self, to, subject, text, html=None):
        if self.fail:
            raise RuntimeError("smtp down")
        self.sent.append((to, subject, text))


@pytest.fixture
def sender(monkeypatch):
    fake = FakeSender()
    import backend.main as main_module

    monkeypatch.setattr(
        main_module, "_approval_service",
        lambda: user_approval_service.UserApprovalService(fake, "http://localhost:3000"),
    )
    return fake


@pytest.fixture
def pending(rbac_db):
    def make(name="Pat"):
        user = UserDB(
            id=uuid4(), email=f"{uuid4().hex}@example.com", full_name=name,
            role=None, is_active=True, approval_status="pending",
        )
        rbac_db.add(user)
        rbac_db.add(AuthAccountDB(user_id=user.id, account_id=str(user.id), provider_id="credential", password="x:y"))
        rbac_db.commit()
        return user
    return make


client = TestClient(app)


def test_a_pending_user_is_listed_and_cannot_use_the_api(sign_in, pending, rbac_db):
    admin = sign_in("Admin")
    pat = pending()
    listed = client.get("/api/v1/admin/users/pending", headers=admin.headers).json()
    assert [(p["email"], p["providers"]) for p in listed if p["id"] == str(pat.id)] == [(pat.email, ["email"])]
    assert pat.email not in [u["email"] for u in client.get("/api/v1/admin/users", headers=admin.headers).json()]
    token = create_session(rbac_db, pat.id)
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_approving_gives_the_role_and_sends_an_email(sign_in, pending, rbac_db, sender):
    admin = sign_in("Admin")
    pat = pending()
    response = client.post(f"/api/v1/admin/users/{pat.id}/approve", json={"role": "Tester"}, headers=admin.headers)
    assert response.status_code == 200
    rbac_db.refresh(pat)
    assert (pat.approval_status, pat.role) == ("approved", "Tester")
    assert sender.sent[0][0] == [pat.email] and "approved" in sender.sent[0][1]
    token = create_session(rbac_db, pat.id)
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}).json()["role"] == "Tester"
    assert rbac_db.query(AuditLogDB).filter(AuditLogDB.action == "APPROVE").count() >= 1


def test_the_default_role_is_stakeholder(sign_in, pending, rbac_db, sender):
    pat = pending()
    client.post(f"/api/v1/admin/users/{pat.id}/approve", json={}, headers=sign_in("Admin").headers)
    rbac_db.refresh(pat)
    assert pat.role == "Stakeholder"


def test_rejecting_deletes_the_user_and_their_sessions(sign_in, pending, rbac_db, sender):
    pat = pending()
    pat_id = pat.id
    create_session(rbac_db, pat_id)
    response = client.post(f"/api/v1/admin/users/{pat_id}/reject", headers=sign_in("Admin").headers)
    assert response.status_code == 200
    rbac_db.expire_all()
    assert rbac_db.query(UserDB).filter(UserDB.id == pat_id).first() is None
    assert rbac_db.query(AuthAccountDB).filter(AuthAccountDB.user_id == pat_id).count() == 0
    assert rbac_db.query(AuthSessionDB).filter(AuthSessionDB.user_id == pat_id).count() == 0
    assert "request" in sender.sent[0][1]


def test_a_failed_email_does_not_undo_the_approval(sign_in, pending, rbac_db, sender):
    sender.fail = True
    pat = pending()
    response = client.post(f"/api/v1/admin/users/{pat.id}/approve", json={"role": "Tester"}, headers=sign_in("Admin").headers)
    assert response.status_code == 200
    rbac_db.refresh(pat)
    assert pat.approval_status == "approved"


def test_only_a_superadmin_approves_a_superadmin(sign_in, pending, rbac_db, sender):
    pat = pending()
    url = f"/api/v1/admin/users/{pat.id}/approve"
    assert client.post(url, json={"role": "Superadmin"}, headers=sign_in("Admin").headers).status_code == 403
    assert client.post(url, json={"role": "Superadmin"}, headers=sign_in("Superadmin").headers).status_code == 200


def test_an_unknown_role_or_a_decided_request_is_refused(sign_in, pending, sender):
    admin = sign_in("Admin")
    pat = pending()
    url = f"/api/v1/admin/users/{pat.id}/approve"
    assert client.post(url, json={"role": "Wizard"}, headers=admin.headers).status_code == 400
    assert client.post(url, json={"role": "Tester"}, headers=admin.headers).status_code == 200
    assert client.post(url, json={"role": "Tester"}, headers=admin.headers).status_code == 400
    assert client.post(f"/api/v1/admin/users/{pat.id}/reject", headers=admin.headers).status_code == 400
    assert client.post(f"/api/v1/admin/users/{uuid4()}/reject", headers=admin.headers).status_code == 404


@pytest.mark.parametrize("role", ["Tester", "Stakeholder"])
def test_other_roles_cannot_decide(sign_in, pending, role, sender):
    pat = pending()
    headers = sign_in(role).headers
    assert client.post(f"/api/v1/admin/users/{pat.id}/approve", json={"role": "Tester"}, headers=headers).status_code == 403
    assert client.post(f"/api/v1/admin/users/{pat.id}/reject", headers=headers).status_code == 403
