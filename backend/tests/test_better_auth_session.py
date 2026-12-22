"""FastAPI reads Better Auth sessions (spec 0027).

The Next.js app signs people in; FastAPI checks the signed session cookie or
Bearer token, then the session row, then that the user is approved and active.
The vectors below were made with better-auth 1.7.31 itself, so a change in its
formats fails here first.
"""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.config.settings import Settings, get_settings
from backend.database.db import Base
from backend.database.db_models import (
    AuditLogDB, AuthAccountDB, AuthSessionDB, PermissionDB, RoleDB, RolePermissionDB, UserDB,
)
from backend.dependencies import auth_dependencies
from backend.dependencies.auth_dependencies import ACCESS_COOKIE, get_db
from backend.main import app
from backend.services import auth_service

ME = "/api/v1/auth/me"
VECTOR_SECRET = "test-only-better-auth-secret-0123456789abcdef"
# serializeSignedCookie("better-auth.session_token", "abcDEF123token", VECTOR_SECRET), as sent in a Cookie header.
VECTOR_COOKIE = "abcDEF123token.e8l37Lk1UJ%2BIjflTs%2F%2BizzUntOsQY5o4xM4m7KZAblg%3D"
# hashPassword("admin123") from better-auth/crypto.
VECTOR_HASH = (
    "2e09b612550bda21f070a28180d885fb:8f05ddd5b7b9603ece7d1cf5d832b151a3ade4b6e1ed150ea186d023bf9fec20"
    "219a7675994a362c9a0cdc780fe0ffb7c5b4f8282ea72c52524a1ec506bd6447"
)


# ---------------------------------------------------------------- formats


def test_a_cookie_signed_by_better_auth_verifies():
    assert auth_service.verified_token(VECTOR_COOKIE, VECTOR_SECRET) == "abcDEF123token"


def test_our_signature_matches_better_auths():
    signed = auth_service.sign_token("abcDEF123token", VECTOR_SECRET)
    assert signed == "abcDEF123token.e8l37Lk1UJ+IjflTs/+izzUntOsQY5o4xM4m7KZAblg="


@pytest.mark.parametrize("value", [
    "abcDEF123token",
    "abcDEF123token.e8l37Lk1UJ%2BIjflTs%2F%2BizzUntOsQY5o4xM4m7KZAblh%3D",
    "abcDEF123tokeX.e8l37Lk1UJ%2BIjflTs%2F%2BizzUntOsQY5o4xM4m7KZAblg%3D",
    ".e8l37Lk1UJ%2BIjflTs%2F%2BizzUntOsQY5o4xM4m7KZAblg%3D",
    "",
    None,
])
def test_a_wrong_or_missing_signature_is_refused(value):
    assert auth_service.verified_token(value, VECTOR_SECRET) is None


def test_a_cookie_signed_with_another_secret_is_refused():
    assert auth_service.verified_token(VECTOR_COOKIE, "another-secret-of-enough-length-0123456789") is None


def test_password_hashes_work_both_ways():
    assert auth_service.verify_password("admin123", VECTOR_HASH)
    assert not auth_service.verify_password("admin124", VECTOR_HASH)
    assert auth_service.verify_password("admin123", auth_service.hash_password("admin123"))
    assert not auth_service.verify_password("admin123", "not-a-hash")
    assert not auth_service.verify_password("admin123", None)


# ---------------------------------------------------------------- the secret


@pytest.mark.parametrize("secret", ["", "too-short"])
def test_startup_needs_a_long_secret(monkeypatch, secret):
    monkeypatch.setattr(get_settings().auth, "better_auth_secret", secret)
    with pytest.raises(RuntimeError, match="BETTER_AUTH_SECRET") as error:
        auth_service.auth_secret()
    assert secret not in str(error.value) or not secret


def test_the_secret_comes_from_env_only(tmp_path, monkeypatch):
    config = tmp_path / "config.yaml"
    config.write_text("auth:\n  better_auth_secret: from-yaml-0123456789-0123456789-0123\n")
    monkeypatch.setenv("BETTER_AUTH_SECRET", f"  {VECTOR_SECRET}  ")
    assert Settings.from_yaml(config).auth.better_auth_secret == VECTOR_SECRET
    monkeypatch.delenv("BETTER_AUTH_SECRET")
    assert Settings.from_yaml(config).auth.better_auth_secret == ""


# ---------------------------------------------------------------- requests


@pytest.fixture
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    tables = [m.__table__ for m in (UserDB, AuthSessionDB, AuthAccountDB, AuditLogDB, PermissionDB, RoleDB, RolePermissionDB)]
    Base.metadata.create_all(engine, tables=tables)
    session = sessionmaker(bind=engine)()
    for name in ("ann", "bob"):
        session.add(UserDB(id=uuid4(), email=f"{name}@example.com", full_name=name, role="Superadmin", is_active=True))
    session.commit()
    yield session
    session.close()
    engine.dispose()


@pytest.fixture
def browser(db, monkeypatch):
    """`browser()` is a client with its own cookie jar. The test login bypass is
    off, so a request without a session is really refused."""
    monkeypatch.setattr(auth_dependencies, "is_running_tests", lambda: False)
    app.dependency_overrides[get_db] = lambda: db
    yield lambda base_url="http://testserver": TestClient(app, base_url=base_url)
    app.dependency_overrides.pop(get_db, None)


def user(db, name) -> UserDB:
    return db.query(UserDB).filter(UserDB.email == f"{name}@example.com").one()


def signed_in(db, client, name="ann"):
    client.cookies.set(ACCESS_COOKIE, auth_service.create_session(db, user(db, name).id))
    return client


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def test_the_session_cookie_signs_the_browser_in(browser, db):
    client = browser()
    assert client.get(ME).status_code == 401
    signed_in(db, client)
    assert client.get(ME).json()["email"] == "ann@example.com"


def test_the_https_cookie_name_works_too(browser, db):
    client = browser("https://testserver")
    client.cookies.set(auth_service.SECURE_SESSION_COOKIE, auth_service.create_session(db, user(db, "ann").id))
    assert client.get(ME).status_code == 200


def test_the_bearer_token_decides_when_both_are_sent(browser, db):
    client = signed_in(db, browser(), "ann")
    bob = auth_service.create_session(db, user(db, "bob").id)
    assert client.get(ME, headers=bearer(bob)).json()["email"] == "bob@example.com"
    assert client.get(ME, headers=bearer("expired")).status_code == 401  # no fallback to ann


def test_an_unsigned_token_is_refused(browser, db):
    signed = auth_service.create_session(db, user(db, "ann").id)
    raw = signed.rsplit(".", 1)[0]
    assert browser().get(ME, headers=bearer(raw)).status_code == 401


def test_an_expired_session_is_refused(browser, db):
    token = auth_service.create_session(db, user(db, "ann").id, days=-1)
    assert browser().get(ME, headers=bearer(token)).status_code == 401


def test_a_deleted_session_is_refused(browser, db):
    token = auth_service.create_session(db, user(db, "ann").id)
    db.query(AuthSessionDB).delete()
    db.commit()
    assert browser().get(ME, headers=bearer(token)).status_code == 401


@pytest.mark.parametrize("change", [{"approval_status": "pending"}, {"is_active": False}])
def test_a_pending_or_deactivated_user_is_refused(browser, db, change):
    ann = user(db, "ann")
    token = auth_service.create_session(db, ann.id)
    for field, value in change.items():
        setattr(ann, field, value)
    db.commit()
    assert browser().get(ME, headers=bearer(token)).status_code == 401


def test_session_dates_written_by_better_auth_on_sqlite_are_read(db):
    """Better Auth writes ISO text on SQLite; the session check must still read it."""
    from sqlalchemy import text

    ann = user(db, "ann")
    soon = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    db.execute(
        text("INSERT INTO auth_sessions (id, user_id, token, expires_at, created_at, updated_at) "
             "VALUES (:id, :user_id, 'iso-token', :soon, :soon, :soon)"),
        {"id": uuid4().hex, "user_id": ann.id.hex, "soon": soon},
    )
    db.commit()
    assert auth_dependencies.session_user(db, auth_service.sign_token("iso-token")).email == "ann@example.com"


CROSS_ORIGIN = [
    {"Sec-Fetch-Site": "cross-site", "Origin": "https://evil.example"},
    {"Sec-Fetch-Site": "same-site", "Origin": "http://testserver:3000"},
    {"Origin": "https://evil.example"},
    {"Origin": "null"},
]
SAME_ORIGIN = [
    {},
    {"Origin": "http://testserver"},
    {"Sec-Fetch-Site": "same-origin", "Origin": "http://localhost:3001"},
]
# Any write that needs a login: rejecting an unknown sign up request answers 404 once signed in.
WRITE = f"/api/v1/admin/users/{uuid4()}/reject"


@pytest.mark.parametrize("headers", CROSS_ORIGIN)
def test_another_origin_cannot_write_with_the_cookie(browser, db, headers):
    assert signed_in(db, browser()).post(WRITE, headers=headers).status_code == 403


@pytest.mark.parametrize("headers", SAME_ORIGIN)
def test_our_own_pages_can_write_with_the_cookie(browser, db, headers):
    assert signed_in(db, browser()).post(WRITE, headers=headers).status_code == 404


def test_bearer_writes_work_from_any_origin(browser, db):
    token = auth_service.create_session(db, user(db, "ann").id)
    assert browser().post(WRITE, headers={**bearer(token), **CROSS_ORIGIN[0]}).status_code == 404


def test_no_other_origin_may_read_the_api(browser, db):
    response = signed_in(db, browser()).get(ME, headers={"Origin": "http://testserver:3000"})
    assert "access-control-allow-origin" not in response.headers
