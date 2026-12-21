"""Vault encryption: the key comes from VAULT_ENCRYPTION_KEY, the server does not
start without a valid one, and rekey_vault moves old vaults to it."""

import json

import pytest
from cryptography.fernet import Fernet

from backend.config.settings import Settings, get_settings
from backend.main import on_startup
from backend.scripts import rekey_vault
from backend.services.vault_service import VaultService
from backend.utils.crypto import decrypt_value, encrypt_value, legacy_key, vault_key

USERNAME = "tester@example.com"
PASSWORD = "p@ss-word-123"


def use_key(monkeypatch, key):
    monkeypatch.setattr(get_settings().vault, "encryption_key", key)


def test_values_round_trip_with_the_configured_key(tmp_path):
    vault = VaultService(tmp_path / "vault.json")
    vault.set_credentials("p1", USERNAME, PASSWORD)

    stored = (tmp_path / "vault.json").read_text(encoding="utf-8")
    assert USERNAME not in stored and PASSWORD not in stored
    assert vault.get_credentials("p1") == (USERNAME, PASSWORD)
    enc = json.loads(stored)["p1"]["password_enc"]
    assert Fernet(get_settings().vault.encryption_key.encode()).decrypt(enc.encode()).decode() == PASSWORD


def test_another_key_or_the_old_key_cannot_read_the_values(monkeypatch):
    enc = encrypt_value(PASSWORD)
    assert decrypt_value(enc, legacy_key()) is None
    use_key(monkeypatch, Fernet.generate_key().decode())
    assert decrypt_value(enc) is None


def test_empty_values_stay_empty():
    assert encrypt_value(None) is None and encrypt_value("") is None
    assert decrypt_value(None) is None and decrypt_value("") is None


@pytest.mark.parametrize("key", ["", "not-a-fernet-key", "x" * 44, legacy_key().decode()])
def test_the_server_does_not_start_without_a_valid_key(monkeypatch, key):
    use_key(monkeypatch, key)
    with pytest.raises(RuntimeError, match="VAULT_ENCRYPTION_KEY") as error:
        on_startup()
    assert not key or key not in str(error.value)


def test_encrypting_without_a_valid_key_raises_instead_of_storing(monkeypatch, tmp_path):
    use_key(monkeypatch, "")
    with pytest.raises(RuntimeError, match="VAULT_ENCRYPTION_KEY"):
        VaultService(tmp_path / "vault.json").set_credentials("p1", USERNAME, PASSWORD)


def test_the_key_is_read_from_the_environment_only(monkeypatch, tmp_path):
    key = Fernet.generate_key().decode()
    config = tmp_path / "config.yaml"
    config.write_text(f"vault:\n  encryption_key: {Fernet.generate_key().decode()}\n")
    monkeypatch.setenv("VAULT_ENCRYPTION_KEY", f"  {key}  ")
    assert Settings.from_yaml(config).vault.encryption_key == key
    monkeypatch.delenv("VAULT_ENCRYPTION_KEY")
    assert Settings.from_yaml(config).vault.encryption_key == ""


def write_old_vault(path):
    old = legacy_key()
    path.write_text(json.dumps({
        "p1": {"username_enc": encrypt_value(USERNAME, old), "password_enc": encrypt_value(PASSWORD, old)},
        "p2": {"username_enc": encrypt_value("only-user", old), "password_enc": None},
    }), encoding="utf-8")


def test_rekey_moves_old_values_to_the_new_key(tmp_path, capsys):
    path = tmp_path / "vault.json"
    write_old_vault(path)

    assert rekey_vault.main(["--vault", str(path)]) == 0

    out = capsys.readouterr()
    for secret in (USERNAME, PASSWORD, "only-user", get_settings().vault.encryption_key):
        assert secret not in out.out + out.err
    stored = json.loads(path.read_text(encoding="utf-8"))
    assert decrypt_value(stored["p1"]["password_enc"], legacy_key()) is None
    vault = VaultService(path)
    assert vault.get_credentials("p1") == (USERNAME, PASSWORD)
    assert vault.get_credentials("p2") == ("only-user", None)
    assert [p.name for p in tmp_path.iterdir()] == ["vault.json"]  # no temporary file left


def test_rekey_twice_changes_nothing(tmp_path):
    path = tmp_path / "vault.json"
    write_old_vault(path)
    rekey_vault.rekey(path)
    before = path.read_text(encoding="utf-8")

    counts = rekey_vault.rekey(path)

    assert counts == {"rekeyed": 0, "already_new": 3, "unreadable": 0}
    assert path.read_text(encoding="utf-8") == before


def test_rekey_dry_run_writes_nothing(tmp_path):
    path = tmp_path / "vault.json"
    write_old_vault(path)
    before = path.read_text(encoding="utf-8")

    assert rekey_vault.main(["--vault", str(path), "--dry-run"]) == 0
    assert path.read_text(encoding="utf-8") == before


def test_rekey_writes_nothing_when_a_value_matches_neither_key(tmp_path):
    path = tmp_path / "vault.json"
    write_old_vault(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["p3"] = {"username_enc": encrypt_value("x", Fernet.generate_key()), "password_enc": None}
    path.write_text(json.dumps(data), encoding="utf-8")
    before = path.read_text(encoding="utf-8")

    assert rekey_vault.main(["--vault", str(path)]) == 1
    assert path.read_text(encoding="utf-8") == before


def test_rekey_refuses_to_run_without_a_valid_key(monkeypatch, tmp_path, capsys):
    path = tmp_path / "vault.json"
    write_old_vault(path)
    before = path.read_text(encoding="utf-8")
    use_key(monkeypatch, legacy_key().decode())

    assert rekey_vault.main(["--vault", str(path)]) == 2
    assert "VAULT_ENCRYPTION_KEY" in capsys.readouterr().err
    assert path.read_text(encoding="utf-8") == before


def test_vault_key_is_the_configured_key():
    assert vault_key() == get_settings().vault.encryption_key.encode()
