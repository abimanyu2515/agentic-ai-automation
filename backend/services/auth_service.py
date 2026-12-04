import bcrypt
from jose import JWTError, jwt
from datetime import datetime, timedelta, timezone

from uuid import uuid4

from backend.config.settings import get_settings

# The key this file used to hold. It is in the git history, so it is never accepted.
PUBLISHED_KEY = "supersecretkeyforplatformdevelopmentonly"
MIN_KEY_LENGTH = 32
ACCESS = "access"
REFRESH = "refresh"
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 15
REFRESH_TOKEN_EXPIRE_DAYS = 7

def signing_key() -> str:
    """The key that signs login tokens. Startup calls this, so the server does
    not start without a usable one. There is no default: a known key lets
    anyone sign in as any user."""
    key = get_settings().auth.jwt_secret_key
    if len(key) < MIN_KEY_LENGTH or key == PUBLISHED_KEY:
        raise RuntimeError(
            f"JWT_SECRET_KEY must be set in .env to a private random value of at least {MIN_KEY_LENGTH} characters. "
            'Generate one with: python -c "import secrets; print(secrets.token_urlsafe(48))"'
        )
    return key

def hash_password(password: str) -> str:
    """Hash password using bcrypt."""
    salt = bcrypt.gensalt()
    hashed = bcrypt.hashpw(password.encode("utf-8"), salt)
    return hashed.decode("utf-8")

def verify_password(password: str, hashed_password: str) -> bool:
    """Verify plain password against hashed password."""
    try:
        return bcrypt.checkpw(password.encode("utf-8"), hashed_password.encode("utf-8"))
    except Exception:
        return False

def create_access_token(data: dict) -> str:
    """Generate JWT Access Token (expires in 15 minutes)."""
    to_encode = data.copy()
    now = datetime.now(timezone.utc)
    expire = now + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({
        "type": ACCESS,
        "exp": expire,
        "iat": now,
        "jti": str(uuid4())
    })
    return jwt.encode(to_encode, signing_key(), algorithm=ALGORITHM)

def create_refresh_token(data: dict) -> str:
    """Generate JWT Refresh Token (expires in 7 days)."""
    to_encode = data.copy()
    now = datetime.now(timezone.utc)
    expire = now + timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS)
    to_encode.update({
        "type": REFRESH,
        "exp": expire,
        "iat": now,
        "jti": str(uuid4())
    })
    return jwt.encode(to_encode, signing_key(), algorithm=ALGORITHM)

def decode_token(token: str, expected_type: str) -> dict | None:
    """The payload of a valid token of `expected_type` (ACCESS or REFRESH), else None."""
    try:
        payload = jwt.decode(token, signing_key(), algorithms=[ALGORITHM])
    except JWTError:
        return None
    return payload if payload.get("type") == expected_type else None
