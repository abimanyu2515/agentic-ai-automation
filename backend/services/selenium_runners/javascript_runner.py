"""Runs Selenium JavaScript scripts with Mocha (spec 0029)."""

from __future__ import annotations

import shutil
from typing import Callable

from backend.services.playwright_runner import PlaywrightRunResult
from backend.services.selenium_runners import common
from backend.services.workspace_paths import FRONTEND_ROOT, SELENIUM_JS_ROOT

_HARNESS = SELENIUM_JS_ROOT / "mocha-harness.js"
_MOCHA = FRONTEND_ROOT / "node_modules" / "mocha" / "bin" / "mocha.js"
_REPORTER = FRONTEND_ROOT / "node_modules" / "mocha-junit-reporter"
_SELENIUM = FRONTEND_ROOT / "node_modules" / "selenium-webdriver"


class JavaScriptSeleniumRunner:
    language = "javascript"

    def __init__(self, timeout_seconds: int = 60):
        self.timeout_seconds = timeout_seconds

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
        """Same arguments as `PlaywrightRunner.run`; `grep` becomes Mocha's `--grep`."""
        result = self._run(script, run_id, on_log, project_id, headless, target_url, grep)
        result.step_screenshots = common.step_screenshots(run_id)
        return result

    def _run(self, script, run_id, on_log, project_id, headless, target_url, grep) -> PlaywrightRunResult:
        node = shutil.which("node")
        if node is None:
            raise common.SeleniumRunnerError("Selenium JavaScript scripts can't run: Node.js was not found on PATH.")
        missing = [path.name for path in (_MOCHA, _REPORTER, _SELENIUM) if not path.exists()]
        if missing:
            raise common.SeleniumRunnerError(
                f"Selenium JavaScript scripts can't run: {', '.join(missing)} not installed; run `pnpm --dir frontend install`."
            )
        # Inside frontend/, so the script's require('selenium-webdriver') finds the workspace's copy.
        run_dir = common.prepare_run_folder(run_id)
        (run_dir / "test_script.js").unlink(missing_ok=True)
        blocked = common.check_safety(script, self.language, on_log)
        if blocked is not None:
            return blocked
        (run_dir / "test_script.js").write_text(script, encoding="utf-8")

        args = [
            node, str(_MOCHA), "test_script.js",
            # The workspace's own Mocha settings never apply to a script run.
            "--no-config", "--no-package", "--exit",
            "--require", str(_HARNESS),
            "--reporter", str(_REPORTER),
            "--reporter-options", f"mochaFile={common.REPORT_NAME}",
            "--timeout", str(self.timeout_seconds * 1000),
        ]
        if grep:
            args += ["--grep", grep]
        env = common.run_environment(project_id, target_url, common.resolve_headless(headless), on_log, run_dir)
        hard_timeout = self.timeout_seconds + common.STARTUP_MARGIN_SECONDS
        outcome = common.run_process(args, run_dir, env, hard_timeout, on_log)
        return common.finish(run_dir, outcome, hard_timeout, "Mocha")
