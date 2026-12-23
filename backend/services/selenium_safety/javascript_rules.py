"""Safety rules for Selenium JavaScript scripts (spec 0029).

The rules live in `frontend/lib/selenium/js-safety.js`, beside the TypeScript
parser they use. This module runs them in Node, like `script_safety.py` runs the
Playwright rules, and raises `ScriptSafetyUnavailable` whenever they can't run.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from functools import lru_cache

from backend.services.script_environment import script_environment
from backend.services.script_safety import ScriptSafetyResult, ScriptSafetyUnavailable
from backend.services.workspace_paths import FRONTEND_ROOT, SELENIUM_JS_ROOT

_CLI = SELENIUM_JS_ROOT / "js-safety-cli.js"
_TIMEOUT_SECONDS = 60


@lru_cache(maxsize=256)
def check(script: str) -> ScriptSafetyResult:
    node = shutil.which("node")
    if node is None:
        raise ScriptSafetyUnavailable("The Selenium JavaScript safety check needs Node.js, which was not found on PATH")
    try:
        process = subprocess.run(
            [node, str(_CLI)],
            input=json.dumps([script]).encode("utf-8"),
            cwd=FRONTEND_ROOT,
            env=script_environment(passthrough=()),
            capture_output=True,
            timeout=_TIMEOUT_SECONDS,
            check=False,
        )
        if process.returncode != 0:
            raise ScriptSafetyUnavailable(
                "The Selenium JavaScript safety check failed to start. Run `pnpm --dir frontend install`. "
                + process.stderr.decode("utf-8", "replace").strip()[-300:]
            )
        results = [ScriptSafetyResult.model_validate(item) for item in json.loads(process.stdout)]
    except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
        raise ScriptSafetyUnavailable(f"The Selenium JavaScript safety check could not run: {type(exc).__name__}") from exc
    if len(results) != 1:
        raise ScriptSafetyUnavailable("The Selenium JavaScript safety check returned an incomplete result")
    return results[0]
