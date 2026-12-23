"""Safety check for Playwright scripts (spec 0014).

The rules live in one place, `frontend/lib/playwright/script-safety.js`. This
module only runs them in Node and returns the result. A script is parsed, never
executed. When the check cannot run, the script must not run either, so every
problem raises `ScriptSafetyUnavailable` instead of passing the script.
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel

from backend.services.script_environment import script_environment
from backend.services.workspace_paths import ENGINE_ROOT, FRONTEND_ROOT

logger = logging.getLogger(__name__)

_WORKSPACE = FRONTEND_ROOT
_CLI = ENGINE_ROOT / "script-safety-cli.js"
_TIMEOUT_SECONDS = 60
_MAX_SHOWN = 5

# `ExecutionResult.failure_category` of a run that was refused before it started.
# Not a triage category: the log analyser, self healing and bug reports skip it.
BLOCKED_SCRIPT = "Blocked Script"


class ScriptViolation(BaseModel):
    line: int
    column: int
    rule: str
    message: str

    def __str__(self) -> str:
        return f"line {self.line}: {self.message} [{self.rule}]"


class ScriptSafetyResult(BaseModel):
    safe: bool
    violations: list[ScriptViolation] = []
    # The script to run: the same lines, with a check around computed property names.
    guarded: str

    @property
    def message(self) -> str:
        shown = [str(violation) for violation in self.violations[:_MAX_SHOWN]]
        if len(self.violations) > _MAX_SHOWN:
            shown.append(f"and {len(self.violations) - _MAX_SHOWN} more")
        return f"Unsafe script blocked: {'; '.join(shown)}"


class ScriptSafetyUnavailable(RuntimeError):
    """The check could not run. Never treat this as a safe script."""


class UnsafeScriptError(ValueError):
    """A script that breaks the safety rules was about to be saved."""

    def __init__(self, result: ScriptSafetyResult):
        super().__init__(result.message)
        self.violations = result.violations


def check_scripts(scripts: list[str]) -> list[ScriptSafetyResult]:
    """Check several scripts in one Node process."""
    if not scripts:
        return []
    node = shutil.which("node")
    if node is None:
        raise ScriptSafetyUnavailable("The script safety check needs Node.js, which was not found on PATH")
    try:
        process = subprocess.run(
            [node, str(_CLI)],
            input=json.dumps(scripts).encode("utf-8"),
            cwd=_WORKSPACE,
            env=script_environment(passthrough=()),
            capture_output=True,
            timeout=_TIMEOUT_SECONDS,
            check=False,
        )
        if process.returncode != 0:
            raise ScriptSafetyUnavailable(
                "The script safety check failed to start. Run `pnpm --dir frontend install`. "
                + process.stderr.decode("utf-8", "replace").strip()[-300:]
            )
        results = [ScriptSafetyResult.model_validate(item) for item in json.loads(process.stdout)]
    except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
        raise ScriptSafetyUnavailable(f"The script safety check could not run: {type(exc).__name__}") from exc
    if len(results) != len(scripts):
        raise ScriptSafetyUnavailable("The script safety check returned an incomplete result")
    return results


@lru_cache(maxsize=256)
def check_script(script: str) -> ScriptSafetyResult:
    """Check one script. Results are cached because generation and the run check the same text."""
    return check_scripts([script])[0]


def check_any_script(script: str) -> ScriptSafetyResult:
    """Check a Playwright script, or a Selenium script by its language's rules (spec 0029)."""
    from backend.services.script_language import SELENIUM_LANGUAGES, detect_script_language

    kind = detect_script_language(script)
    if kind in SELENIUM_LANGUAGES:
        from backend.services import selenium_safety

        return selenium_safety.check(script, kind)
    return check_script(script)


def safety_issues(script: str) -> list[str]:
    """One line per violation, for generation and repair feedback."""
    return [f"Unsafe script, {violation}" for violation in check_any_script(script).violations]


def require_safe_to_save(script: str | None) -> None:
    """Raise UnsafeScriptError for an unsafe Playwright or Selenium script.

    Selenium scripts are checked by their language's rules (spec 0029).
    Cucumber scripts are never run here. When the check itself is unavailable
    the script may be saved, because the runner will refuse to run it.
    """
    if not script:
        return
    from backend.services.script_language import SELENIUM_LANGUAGES, detect_script_language

    kind = detect_script_language(script)
    if kind not in ("playwright", *SELENIUM_LANGUAGES):
        return
    try:
        result = check_any_script(script)
    except ScriptSafetyUnavailable as exc:
        logger.warning("A script was saved without a safety check: %s", exc)
        return
    if not result.safe:
        raise UnsafeScriptError(result)


def is_playwright_script(script: str) -> bool:
    """False for Selenium and Cucumber scripts, which these rules do not check (spec 0029)."""
    from backend.services.script_language import detect_script_language

    return detect_script_language(script) == "playwright"
