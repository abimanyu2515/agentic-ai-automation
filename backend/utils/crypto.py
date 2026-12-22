"""Encryption of the project logins in the vault (`VaultService`).

The Fernet key comes from VAULT_ENCRYPTION_KEY in .env and has no default.
Startup calls `vault_key`, so the server does not start without a valid one.
Generate a key with:

    python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"

Vaults written before this key existed used a key derived from a string in the
git history. `python -m backend.scripts.rekey_vault` encrypts them again.
"""
import base64

from cryptography.fernet import Fernet, InvalidToken

from backend.config.settings import get_settings

# The old JWT signing key from the git history; old vaults were encrypted with a key derived from it.
PUBLISHED_KEY = "supersecretkeyforplatformdevelopmentonly"

KEY_HELP = (
    "VAULT_ENCRYPTION_KEY must be set in .env to a private Fernet key (32 random bytes, url-safe base64). "
    'Generate one with: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"'
)


def legacy_key() -> bytes:
    """The key every vault used before VAULT_ENCRYPTION_KEY. Anyone with the git
    history can rebuild it, so it is only for reading old vaults, never accepted."""
    return base64.urlsafe_b64encode(PUBLISHED_KEY.encode("utf-8").ljust(32, b"\0")[:32])


def vault_key() -> bytes:
    """The configured Fernet key. Raises RuntimeError, without the value, when
    it is missing, not a Fernet key, or the legacy key."""
    key = get_settings().vault.encryption_key.encode("utf-8")
    try:
        Fernet(key)
    except (ValueError, TypeError):
        raise RuntimeError(KEY_HELP) from None
    if base64.urlsafe_b64decode(key) == base64.urlsafe_b64decode(legacy_key()):
        raise RuntimeError(KEY_HELP)
    return key


def encrypt_value(value: str | None, key: bytes | None = None) -> str | None:
    if not value:
        return None
    return Fernet(key or vault_key()).encrypt(value.encode("utf-8")).decode("utf-8")


def decrypt_value(enc_value: str | None, key: bytes | None = None) -> str | None:
    """None when there is no value or it was not encrypted with this key. A
    missing or invalid configured key still raises."""
    if not enc_value:
        return None
    cipher = Fernet(key or vault_key())
    try:
        return cipher.decrypt(enc_value.encode("utf-8")).decode("utf-8")
    except (InvalidToken, ValueError):
        return None
