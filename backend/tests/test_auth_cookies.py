"""Cookie login: a browser signs in without its scripts holding a token, next to
the Bearer tokens the existing UI uses."""

from http.cookies import SimpleCookie
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.database.db import Base
from backend.database.db_models import AuditLogDB, PermissionDB, RefreshTokenDB, UserDB
from backend.dependencies import auth_dependencies
from backend.dependencies.auth_dependencies import ACCESS_COOKIE, REFRESH_COOKIE, get_db
from backend.main import app
from backend.services import auth_service

ME = "/api/v1/auth/me"
LOGIN = "/api/v1/auth/login"
REFRESH = "/api/v1/auth/refresh"
LOGOUT = "/api/v1/auth/logout"
PASSWORD = "a-password"


@pytest.fixture
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    tables = [m.__table__ for m in (UserDB, RefreshTokenDB, AuditLogDB, PermissionDB)]
    Base.metadata.create_all(engine, tables=tables)
    session = sessionmaker(bind=engine)()
    password_hash = auth_service.hash_password(PASSWORD)
    for name in ("ann", "bob"):
        session.add(UserDB(
            id=uuid4(), email=f"{name}@example.com", full_name=name, role="Superadmin",
            password_hash=password_hash, is_active=True,
        ))
    session.commit()
    yield session
    session.close()
    engine.dispose()


@pytest.fixture
def browser(db, monkeypatch):
    """`browser()` is a client with its own cookie jar. The test login bypass is
    off, so a request without a login is really refused."""
    monkeypatch.setattr(auth_dependencies, "is_running_tests", lambda: False)
    app.dependency_overrides[get_db] = lambda: db
    yield lambda base_url="http://testserver": TestClient(app, base_url=base_url)
    app.dependency_overrides.pop(get_db, None)


def sign_in(client, name="ann"):
    response = client.post(LOGIN, json={"email": f"{name}@example.com", "password": PASSWORD})
    assert response.status_code == 200
    return response


def cookies_set(response):
    jar = SimpleCookie()
    for header in response.headers.get_list("set-cookie"):
        jar.load(header)
    return jar


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def test_the_cookie_signs_the_browser_in(browser):
    client = browser()
    assert client.get(ME).status_code == 401
    sign_in(client)
    assert client.get(ME).json()["email"] == "ann@example.com"


@pytest.mark.parametrize("base_url, secure", [("http://testserver", False), ("https://testserver", True)])
def test_cookie_attributes(browser, base_url, secure):
    cookies = cookies_set(sign_in(browser(base_url)))
    assert {name: cookie["path"] for name, cookie in cookies.items()} == {ACCESS_COOKIE: "/", REFRESH_COOKIE: "/api/v1/auth"}
    for cookie in cookies.values():
        assert cookie["httponly"] is True
        assert cookie["samesite"] == "lax"
        assert cookie["max-age"] == str(7 * 24 * 3600)
        assert bool(cookie["secure"]) is secure


def test_a_failed_login_sets_no_cookie(browser):
    response = browser().post(LOGIN, json={"email": "ann@example.com", "password": "wrong"})
    assert response.status_code == 401
    assert "set-cookie" not in response.headers


def test_the_bearer_token_decides_when_both_are_sent(browser):
    client = browser()
    bob = sign_in(browser(), "bob").json()["access_token"]
    sign_in(client, "ann")
    assert client.get(ME, headers=bearer(bob)).json()["email"] == "bob@example.com"
    assert client.get(ME, headers=bearer("expired")).status_code == 401  # no fallback to ann


def test_a_refresh_token_in_the_access_cookie_is_refused(browser):
    refresh_token = sign_in(browser()).json()["refresh_token"]
    assert browser().get(ME, headers={"Cookie": f"{ACCESS_COOKIE}={refresh_token}"}).status_code == 401


def test_refresh_by_cookie_replaces_the_access_cookie(browser):
    client = browser()
    sign_in(client)
    before = client.cookies[ACCESS_COOKIE]
    response = client.post(REFRESH)
    assert response.status_code == 200
    assert response.json() == {"status": "success"}  # scripts do not see the token
    assert client.cookies[ACCESS_COOKIE] != before
    assert client.get(ME).status_code == 200


def test_refresh_without_a_body_or_cookie_is_refused(browser):
    assert browser().post(REFRESH).status_code == 401
    assert browser().post(REFRESH, json={}).status_code == 401


def test_refreshing_one_user_by_body_leaves_another_users_cookie(browser):
    client = browser()
    bob = sign_in(browser(), "bob").json()["refresh_token"]
    sign_in(client, "ann")
    response = client.post(REFRESH, json={"refresh_token": bob})
    assert "access_token" in response.json()
    assert "set-cookie" not in response.headers
    assert client.get(ME).json()["email"] == "ann@example.com"


def test_logout_by_cookie_ends_the_session(browser):
    client = browser()
    refresh_token = sign_in(client).json()["refresh_token"]
    assert client.post(LOGOUT).status_code == 200
    assert not client.cookies
    assert client.get(ME).status_code == 401
    assert browser().post(REFRESH, json={"refresh_token": refresh_token}).status_code == 401


def test_the_existing_ui_logout_also_clears_the_cookies(browser):
    client = browser()
    tokens = sign_in(client).json()
    client.post(LOGOUT, json={"refresh_token": tokens["refresh_token"]}, headers=bearer(tokens["access_token"]))
    assert not client.cookies


def test_logging_one_user_out_leaves_another_users_cookies(browser):
    client = browser()
    bob = sign_in(browser(), "bob").json()
    sign_in(client, "ann")
    client.post(LOGOUT, json={"refresh_token": bob["refresh_token"]}, headers=bearer(bob["access_token"]))
    assert client.get(ME).json()["email"] == "ann@example.com"


CROSS_ORIGIN = [
    {"Sec-Fetch-Site": "cross-site", "Origin": "https://evil.example"},
    {"Sec-Fetch-Site": "same-site", "Origin": "http://testserver:3000"},
    {"Sec-Fetch-Site": "same-site"},
    {"Origin": "https://evil.example"},
    {"Origin": "http://testserver:3000"},
    {"Origin": "null"},
]
SAME_ORIGIN = [
    {},
    {"Origin": "http://testserver"},
    {"Sec-Fetch-Site": "same-origin", "Origin": "http://testserver"},
    # Behind a proxy that changes Host, only Sec-Fetch-Site is right.
    {"Sec-Fetch-Site": "same-origin", "Origin": "http://localhost:3001"},
]


@pytest.mark.parametrize("path", [REFRESH, LOGOUT])
@pytest.mark.parametrize("headers", CROSS_ORIGIN)
def test_another_origin_cannot_write_with_the_cookie(browser, path, headers):
    client = browser()
    sign_in(client)
    assert client.post(path, headers=headers).status_code == 403
    assert client.get(ME).status_code == 200  # still signed in


@pytest.mark.parametrize("path", [REFRESH, LOGOUT])
@pytest.mark.parametrize("headers", SAME_ORIGIN)
def test_our_own_pages_can_write_with_the_cookie(browser, path, headers):
    client = browser()
    sign_in(client)
    assert client.post(path, headers=headers).status_code == 200


def test_bearer_writes_work_from_any_origin(browser):
    token = sign_in(browser()).json()["access_token"]
    assert browser().post(LOGOUT, headers={**bearer(token), **CROSS_ORIGIN[0]}).status_code == 200


def test_no_other_origin_may_read_the_api(browser):
    """After cutover FastAPI has no CORS middleware (spec nextjs-frontend): the
    browser reaches it only through the app on port 3000."""
    client = browser()
    sign_in(client)
    response = client.get(ME, headers={"Origin": "http://testserver:3000"})
    assert "access-control-allow-origin" not in response.headers
    assert "access-control-allow-credentials" not in response.headers
