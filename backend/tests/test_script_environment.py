"""A script process never receives the server's secrets (spec 0014, AC-1)."""

import os

import pytest

from backend.services import playwright_runner, script_environment as module
from backend.services.playwright_runner import PlaywrightRunner
from backend.services.script_environment import script_environment

SECRETS = {
    "OPENAI_API_KEY": "secret-openai",
    "DATABASE_URL": "secret-database",
    "WORKSPACE_WEBHOOK_SECRET": "secret-webhook",
    "VAULT_KEY": "secret-vault",
    "SOME_FUTURE_TOKEN": "secret-future",
}


@pytest.mark.parametrize("system, kept", [
    ("Windows", {"Path", "SystemRoot", "LOCALAPPDATA", "ProgramFiles(x86)"}),
    ("Linux", {"Path", "HOME"}),
])
def test_only_listed_names_are_passed(monkeypatch, system, kept):
    monkeypatch.setattr(module.platform, "system", lambda: system)
    source = {name: "x" for name in ("Path", "SystemRoot", "LOCALAPPDATA", "ProgramFiles(x86)", "HOME")}
    assert set(script_environment(source | SECRETS, passthrough=())) == kept


def test_extra_names_come_from_the_setting():
    source = {"MY_FLAG": "1", **SECRETS}
    assert script_environment(source, passthrough=["my_flag "]) == {"MY_FLAG": "1"}


def test_the_setting_is_empty_by_default():
    from backend.config.settings import PlaywrightConfig

    assert PlaywrightConfig().env_passthrough == []


def test_the_runner_starts_playwright_without_server_secrets(monkeypatch, tmp_path):
    for name, value in SECRETS.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("TARGET_URL", "http://global.example")
    monkeypatch.setenv("PLAYWRIGHT_CHROMIUM_CHANNEL", "chrome-beta")
    monkeypatch.setattr(playwright_runner, "ARTIFACTS_ROOT", tmp_path)
    monkeypatch.setattr(
        "backend.services.vault_service.VaultService.get_credentials", lambda self, project_id: ("tester", "pass")
    )
    seen = {}

    class _Stop(Exception):
        pass

    def popen(args, **kwargs):
        seen.update(kwargs["env"])
        raise _Stop

    monkeypatch.setattr(playwright_runner.subprocess, "Popen", popen)
    with pytest.raises(_Stop):
        # Trusted, so the only process started is the Playwright one.
        PlaywrightRunner(trusted_script=True).run("test", "run-1", project_id="p1", target_url="http://project.example")

    assert not set(SECRETS.values()) & set(seen.values())
    assert "PLAYWRIGHT_CHROMIUM_CHANNEL" not in seen
    assert (seen["TARGET_URL"], seen["TARGET_USERNAME"], seen["TARGET_PASSWORD"]) == (
        "http://project.example", "tester", "pass",
    )
    assert seen["OBJREPO_HARVEST"] in {"0", "1"} and seen["A11Y_SCAN"] == "0" and seen["VISUAL_CAPTURE"] == "0"
    assert any(name.upper() == "PATH" for name in seen) and os.environ["OPENAI_API_KEY"] == "secret-openai"
