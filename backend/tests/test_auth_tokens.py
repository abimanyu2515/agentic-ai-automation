"""Login tokens: the signing key comes from JWT_SECRET_KEY, and an access token
and a refresh token cannot stand in for each other."""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from jose import jwt
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.config.settings import Settings, get_settings
from backend.database.db import Base
from backend.database.db_models import AuditLogDB, RefreshTokenDB, UserDB
from backend.dependencies.auth_dependencies import get_db
from backend.main import app, on_startup
from backend.services import auth_service

OLD_KEY = "supersecretkeyforplatformdevelopmentonly"
NEW_KEY = "another-private-signing-key-0123456789"
EMAIL = "user@example.com"
PASSWORD = "a-password"


@pytest.fixture
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine, tables=[m.__table__ for m in (UserDB, RefreshTokenDB, AuditLogDB)])
    session = sessionmaker(bind=engine)()
    session.add(UserDB(
        id=uuid4(), email=EMAIL, full_name="User", role="Superadmin",
        password_hash=auth_service.hash_password(PASSWORD), is_active=True,
    ))
    session.commit()
    yield session
    session.close()
    engine.dispose()


@pytest.fixture
def client(db):
    app.dependency_overrides[get_db] = lambda: db
    yield TestClient(app)
    app.dependency_overrides.pop(get_db, None)


@pytest.fixture
def tokens(client):
    response = client.post("/api/v1/auth/login", json={"email": EMAIL, "password": PASSWORD})
    assert response.status_code == 200
    return response.json()


def use_key(monkeypatch, key):
    monkeypatch.setattr(get_settings().auth, "jwt_secret_key", key)


def logout_status(client, token):
    """Logout needs a signed in user and nothing else."""
    return client.post(
        "/api/v1/auth/logout", json={"refresh_token": "none"}, headers={"Authorization": f"Bearer {token}"},
    ).status_code


def refresh(client, token):
    return client.post("/api/v1/auth/refresh", json={"refresh_token": token})


def forge(key, **claims):
    return jwt.encode({"sub": EMAIL, "exp": datetime.now(timezone.utc) + timedelta(hours=1), **claims}, key, algorithm="HS256")


def test_login_and_refresh_still_work(client, tokens):
    assert logout_status(client, tokens["access_token"]) == 200
    response = refresh(client, tokens["refresh_token"])
    assert response.status_code == 200
    assert logout_status(client, response.json()["access_token"]) == 200


def test_a_refresh_token_is_not_an_access_token(client, tokens):
    assert logout_status(client, tokens["refresh_token"]) == 401


def test_an_access_token_cannot_refresh(client, db, tokens):
    # Saved as a refresh token, so only the type check can refuse it.
    user = db.query(UserDB).one()
    db.add(RefreshTokenDB(
        user_id=user.id, token=tokens["access_token"], expires_at=datetime.now(timezone.utc) + timedelta(days=1),
    ))
    db.commit()
    assert refresh(client, tokens["access_token"]).status_code == 401


def test_a_token_without_a_type_is_refused(client):
    assert logout_status(client, forge(auth_service.signing_key())) == 401


def test_a_token_signed_with_the_published_key_is_refused(client):
    assert logout_status(client, forge(OLD_KEY, type="access")) == 401


def test_changing_the_key_ends_every_session(client, tokens, monkeypatch):
    use_key(monkeypatch, NEW_KEY)
    assert logout_status(client, tokens["access_token"]) == 401
    assert refresh(client, tokens["refresh_token"]).status_code == 401  # its database row is still valid


def test_a_revoked_refresh_token_is_refused(client, tokens):
    client.post(
        "/api/v1/auth/logout", json={"refresh_token": tokens["refresh_token"]},
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )
    assert refresh(client, tokens["refresh_token"]).status_code == 401


@pytest.mark.parametrize("key", ["", "x" * 31, OLD_KEY])
def test_the_server_does_not_start_without_a_safe_key(monkeypatch, key):
    use_key(monkeypatch, key)
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY") as error:
        on_startup()
    assert not key or key not in str(error.value)


def test_the_key_is_read_from_the_environment_only(monkeypatch, tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text(f"auth:\n  jwt_secret_key: {OLD_KEY}\n")
    monkeypatch.setenv("JWT_SECRET_KEY", f"  {NEW_KEY}  ")
    assert Settings.from_yaml(config).auth.jwt_secret_key == NEW_KEY
    monkeypatch.delenv("JWT_SECRET_KEY")
    assert Settings.from_yaml(config).auth.jwt_secret_key == ""
