"""Runs Selenium Python scripts with pytest (spec 0029)."""

from __future__ import annotations

import shutil
import subprocess
import sys
from functools import lru_cache
from pathlib import Path
from typing import Callable

from backend.services.playwright_runner import PlaywrightRunResult
from backend.services.selenium_runners import common

_HARNESS = Path(__file__).parent / "harness" / "python" / "conftest.py"


@lru_cache(maxsize=1)
def _missing_packages(python: str) -> str | None:
    """None when pytest and selenium import in `python`, else what to install."""
    try:
        process = subprocess.run(
            [python, "-c", "import pytest, selenium"], capture_output=True, timeout=60, check=False,
            env=common.script_environment(passthrough=()),
        )
    except (OSError, subprocess.TimeoutExpired):
        return "Python could not be started"
    if process.returncode != 0:
        return "pytest and selenium are not installed; run `pip install -r requirements.txt`"
    return None


class PythonSeleniumRunner:
    language = "python"

    def __init__(self, timeout_seconds: int = 60, python: str | None = None):
        self.timeout_seconds = timeout_seconds
        self.python = python or sys.executable

    def run(
        self,
        script: str,
        run_id: str,
        on_log: Callable[[str], None] | None = None,
        storage_state_path: str | None = None,
        project_id: str | None = None,
        headless: bool | None = None,
        target_url: str | None = None,
        record_video: bool = False,
        grep: str | None = None,
    ) -> PlaywrightRunResult:
        """Same arguments as `PlaywrightRunner.run`. Saved sessions and video are
        Playwright only; `grep` selects tests by name with pytest's `-k`."""
        result = self._run(script, run_id, on_log, project_id, headless, target_url, grep)
        result.step_screenshots = common.step_screenshots(run_id)
        return result

    def _run(self, script, run_id, on_log, project_id, headless, target_url, grep) -> PlaywrightRunResult:
        problem = _missing_packages(self.python)
        if problem:
            raise common.SeleniumRunnerError(f"Selenium Python scripts can't run: {problem}.")
        run_dir = common.prepare_run_folder(run_id)
        for stale in ("test_script.py", "conftest.py", "pytest.ini"):
            (run_dir / stale).unlink(missing_ok=True)
        # After the cleanup, so a refused run leaves no results of an earlier one.
        blocked = common.check_safety(script, self.language, on_log)
        if blocked is not None:
            return blocked

        (run_dir / "test_script.py").write_text(script, encoding="utf-8")
        shutil.copyfile(_HARNESS, run_dir / "conftest.py")
        # Stops pytest looking up the tree, where the repository's own pytest
        # settings and conftest files live: this run folder is the whole project.
        (run_dir / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")

        args = [
            self.python, "-m", "pytest", "test_script.py",
            "-p", "no:cacheprovider", "-s", "-q", "-rN",
            f"--junitxml={common.REPORT_NAME}",
            "-o", "junit_family=xunit2",
            "-c", "pytest.ini", "--rootdir", ".",
        ]
        if grep:
            args += ["-k", grep]
        env = common.run_environment(project_id, target_url, common.resolve_headless(headless), on_log, run_dir)
        # Never write .pyc files into the run folder, and never read PYTHON* settings.
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONUTF8"] = "1"
        env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
        hard_timeout = self.timeout_seconds + common.STARTUP_MARGIN_SECONDS
        outcome = common.run_process(args, run_dir, env, hard_timeout, on_log)
        return common.finish(run_dir, outcome, hard_timeout, "pytest")
