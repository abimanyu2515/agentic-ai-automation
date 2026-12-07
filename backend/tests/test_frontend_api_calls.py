"""Every `API.<name>(...)` the frontend calls must exist on the API client.

Regression: the permission matrix Save button called `API.updateRolePermissions`,
but `frontend-legacy/js/api.js` defines `updatePermissions`. The click threw TypeError
and never reached the backend. The frontend has no unit test runner, so this
reads the source text instead."""
import re
from pathlib import Path

FRONTEND = Path(__file__).resolve().parents[2] / "frontend-legacy"


def _defined_names() -> set[str]:
    source = (FRONTEND / "js" / "api.js").read_text(encoding="utf-8")
    body = source.split("export const API = {", 1)[1].split("\n};", 1)[0]
    return set(re.findall(r"^  (?:async )?([A-Za-z_]\w*)\s*[(:]", body, re.MULTILINE))


def _called_names() -> dict[str, list[str]]:
    calls: dict[str, list[str]] = {}
    for path in [*(FRONTEND / "js").glob("*.js"), FRONTEND / "index.html"]:
        for name in re.findall(r"\bAPI\.([A-Za-z_]\w*)", path.read_text(encoding="utf-8")):
            calls.setdefault(name, []).append(path.name)
    return calls


def test_the_api_client_is_parsed():
    assert {"getPermissions", "updatePermissions", "assignProjectUser"} <= _defined_names()


def test_every_api_call_in_the_frontend_exists_on_the_client():
    defined = _defined_names()

    missing = {name: files for name, files in _called_names().items() if name not in defined}

    assert missing == {}
