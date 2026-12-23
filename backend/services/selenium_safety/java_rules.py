"""Safety rules for Selenium Java scripts (spec 0029).

The rules live in `java/SafetyCheck.java`, which parses a script with the JDK's
own javac tree API and never compiles or runs it. This module compiles the
checker once into the Selenium cache, runs it with the script on standard
input, and raises `ScriptSafetyUnavailable` whenever it can't run.
"""

from __future__ import annotations

import json
import subprocess
from functools import lru_cache
from pathlib import Path

from backend.services.script_environment import script_environment
from backend.services.script_safety import ScriptSafetyResult, ScriptSafetyUnavailable, ScriptViolation
from backend.services.selenium_runners import toolchain

_SOURCE = Path(__file__).parent / "java" / "SafetyCheck.java"
_TIMEOUT_SECONDS = 60


def _checker(java: str, javac: str) -> Path:
    def build(folder: Path) -> None:
        process = subprocess.run(
            [javac, "-proc:none", "-encoding", "UTF-8", "-d", str(folder), str(_SOURCE)],
            capture_output=True, timeout=_TIMEOUT_SECONDS, check=False, env=script_environment(passthrough=()),
        )
        if process.returncode != 0:
            raise ScriptSafetyUnavailable(
                "The Selenium Java safety check failed to compile: "
                + process.stderr.decode("utf-8", "replace").strip()[-300:]
            )

    return toolchain.cached_build("java-safety", toolchain.sources_hash(_SOURCE, extra=javac), build)


@lru_cache(maxsize=256)
def check(script: str) -> ScriptSafetyResult:
    try:
        java, javac = toolchain.java_tools()
    except toolchain.ToolMissing as exc:
        raise ScriptSafetyUnavailable(f"The Selenium Java safety check needs {exc}") from exc
    try:
        folder = _checker(java, javac)
        process = subprocess.run(
            [java, "-cp", str(folder), "SafetyCheck"],
            input=script.encode("utf-8"),
            capture_output=True,
            timeout=_TIMEOUT_SECONDS,
            check=False,
            env=script_environment(passthrough=()),
        )
        if process.returncode != 0:
            raise ScriptSafetyUnavailable(
                "The Selenium Java safety check failed: " + process.stderr.decode("utf-8", "replace").strip()[-300:]
            )
        violations = [ScriptViolation.model_validate(item) for item in json.loads(process.stdout)]
    except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
        raise ScriptSafetyUnavailable(f"The Selenium Java safety check could not run: {type(exc).__name__}") from exc
    return ScriptSafetyResult(safe=not violations, violations=violations, guarded=script)
