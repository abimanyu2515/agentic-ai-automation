"""Better Auth sessions, as FastAPI sees them (spec 0027).

The Next.js app runs Better Auth: sign up, sign in, OAuth, email links, and
sessions. FastAPI never signs anyone in. It reads the session cookie (or a
Bearer token from Better Auth's bearer plugin), checks its signature with the
shared `BETTER_AUTH_SECRET`, and finds the session row in `auth_sessions`.

The formats here follow better-auth 1.7 (better-call's signed cookies and
@better-auth/utils' scrypt). `test_better_auth_session.py` pins them.
"""
import base64
import hashlib
import hmac
import secrets
import unicodedata
from datetime import datetime, timedelta, timezone
from urllib.parse import unquote
from uuid import UUID

from sqlalchemy.orm import Session

from backend.config.settings import get_settings

MIN_SECRET_LENGTH = 32
SESSION_COOKIE = "better-auth.session_token"
# Better Auth adds this prefix to its cookies when it runs on https.
SECURE_SESSION_COOKIE = "__Secure-better-auth.session_token"
# Better Auth's limits, set in frontend/lib/auth/server.ts; tests/auth-server.test.ts keeps them equal.
SESSION_DAYS = 7
EMAIL_LINK_HOURS = 1

# @better-auth/utils/password: scrypt N=16384, r=16, p=1, 64 bytes, "salt:key" in hex.
_SCRYPT = {"n": 16384, "r": 16, "p": 1, "dklen": 64, "maxmem": 128 * 16384 * 16 * 2}


def auth_secret() -> str:
    """The secret Better Auth signs cookies with. Startup calls this, so the
    server does not start without a usable one."""
    secret = get_settings().auth.better_auth_secret
    if len(secret) < MIN_SECRET_LENGTH:
        raise RuntimeError(
            f"BETTER_AUTH_SECRET must be set in .env (and the same value in frontend/.env.local) to a private "
            f"random value of at least {MIN_SECRET_LENGTH} characters. "
            'Generate one with: python -c "import secrets; print(secrets.token_urlsafe(48))"'
        )
    return secret


def _signature(value: str, secret: str) -> str:
    digest = hmac.new(secret.encode("utf-8"), value.encode("utf-8"), hashlib.sha256).digest()
    return base64.b64encode(digest).decode("ascii")


def sign_token(token: str, secret: str | None = None) -> str:
    """`token.signature`, the value Better Auth puts in the session cookie."""
    return f"{token}.{_signature(token, secret or auth_secret())}"


def verified_token(presented: str | None, secret: str | None = None) -> str | None:
    """The session token inside a signed cookie or Bearer value, or None when
    the signature is missing or wrong."""
    if not presented:
        return None
    value = unquote(presented) if "%" in presented else presented
    cut = value.rfind(".")
    if cut < 1:
        return None
    token, signature = value[:cut], value[cut + 1:]
    if len(signature) != 44 or not signature.endswith("="):
        return None
    expected = _signature(token, secret or auth_secret())
    if not hmac.compare_digest(signature.encode("ascii", "replace"), expected.encode("ascii")):
        return None
    return token


def hash_password(password: str) -> str:
    """A Better Auth compatible password hash, for seeded local accounts."""
    salt = secrets.token_hex(16)
    key = hashlib.scrypt(unicodedata.normalize("NFKC", password).encode("utf-8"), salt=salt.encode("utf-8"), **_SCRYPT)
    return f"{salt}:{key.hex()}"


def verify_password(password: str, hashed: str | None) -> bool:
    try:
        salt, key = (hashed or "").split(":")
        actual = hashlib.scrypt(
            unicodedata.normalize("NFKC", password).encode("utf-8"), salt=salt.encode("utf-8"), **_SCRYPT
        )
    except ValueError:
        return False
    return hmac.compare_digest(actual.hex(), key)


def credential_account_id(db: Session, user_id: UUID) -> str:
    """The `account_id` of a credential account: Better Auth checks it equals the
    user id exactly as it reads it. SQLAlchemy keeps UUIDs on SQLite as 32 hex
    digits, and PostgreSQL returns them with dashes."""
    return user_id.hex if db.get_bind().dialect.name == "sqlite" else str(user_id)


def set_credential_password(db: Session, user_id: UUID, password: str) -> None:
    """Give a user an email and password sign in, or a new password (no commit)."""
    from backend.database.db_models import AuthAccountDB

    account = db.query(AuthAccountDB).filter(
        AuthAccountDB.user_id == user_id, AuthAccountDB.provider_id == "credential"
    ).first()
    if account is None:
        account = AuthAccountDB(user_id=user_id, account_id=credential_account_id(db, user_id), provider_id="credential")
        db.add(account)
    account.password = hash_password(password)


def create_session(db: Session, user_id: UUID, days: int = SESSION_DAYS) -> str:
    """Add a session row the way Better Auth does and return its signed token.
    Tests and local scripts use it; the app's own sessions come from Next.js."""
    from backend.database.db_models import AuthSessionDB

    token = secrets.token_urlsafe(24)
    now = datetime.now(timezone.utc)
    db.add(AuthSessionDB(user_id=user_id, token=token, expires_at=now + timedelta(days=days), created_at=now, updated_at=now))
    db.commit()
    return sign_token(token)
