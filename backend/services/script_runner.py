"""One runner for every backend run path (spec 0029).

Playwright scripts go to `PlaywrightRunner`, Selenium scripts to the runner
for their language. The language is read from the script text, the same way
the safety check reads it, so the two always agree. A script that can't run
here (Cucumber, or a language with no runner yet) ends as a blocked run.
"""

from __future__ import annotations

from typing import Any

from backend.services import playwright_runner as _playwright_module
from backend.services.playwright_runner import PlaywrightRunResult
from backend.services.script_language import SELENIUM_LANGUAGE_LABELS, detect_script_language


def _selenium_runner(language: str, timeout_seconds: int):
    if language == "python":
        from backend.services.selenium_runners.python_runner import PythonSeleniumRunner

        return PythonSeleniumRunner(timeout_seconds=timeout_seconds)
    if language == "javascript":
        from backend.services.selenium_runners.javascript_runner import JavaScriptSeleniumRunner

        return JavaScriptSeleniumRunner(timeout_seconds=timeout_seconds)
    if language == "java":
        from backend.services.selenium_runners.java_runner import JavaSeleniumRunner

        return JavaSeleniumRunner(timeout_seconds=timeout_seconds)
    if language == "csharp":
        from backend.services.selenium_runners.csharp_runner import CSharpSeleniumRunner

        return CSharpSeleniumRunner(timeout_seconds=timeout_seconds)
    return None


class ScriptRunner:
    """Drop in for `PlaywrightRunner`: same constructor, `run` and settings."""

    def __init__(self, playwright: Any = None, selenium: dict[str, Any] | None = None, **kwargs):
        # Looked up when built, so a test that swaps the module's class is honoured.
        self.playwright = playwright if playwright is not None else _playwright_module.PlaywrightRunner(**kwargs)
        # Injected Selenium runners by language, for tests.
        self._selenium = dict(selenium or {})

    # Settings the queue and agents set on the runner; they only apply to Playwright.
    @property
    def a11y_scan(self):
        return self.playwright.a11y_scan

    @a11y_scan.setter
    def a11y_scan(self, value) -> None:
        self.playwright.a11y_scan = value

    @property
    def visual_settings(self):
        return self.playwright.visual_settings

    @visual_settings.setter
    def visual_settings(self, value) -> None:
        self.playwright.visual_settings = value

    @property
    def timeout_seconds(self) -> int:
        return getattr(self.playwright, "timeout_seconds", 60)

    @timeout_seconds.setter
    def timeout_seconds(self, value: int) -> None:
        self.playwright.timeout_seconds = value

    def kind(self, script: str) -> str:
        return detect_script_language(script)

    def run(self, script: str, run_id: str, *args, **kwargs) -> PlaywrightRunResult:
        kind = detect_script_language(script)
        if kind == "playwright":
            return self.playwright.run(script, run_id, *args, **kwargs)
        on_log = kwargs.get("on_log")
        if kind == "cucumber":
            return _refused("Cucumber scripts can't be run yet. Generate the script as Playwright or Selenium to run it.", on_log)
        runner = self._selenium.get(kind) or _selenium_runner(kind, self.timeout_seconds)
        if runner is None:
            return _refused(f"Selenium {SELENIUM_LANGUAGE_LABELS[kind]} scripts can't be run on this server yet.", on_log)
        return runner.run(script, run_id, *args, **kwargs)


def _refused(message: str, on_log) -> PlaywrightRunResult:
    if on_log:
        on_log(message)
    # Blocked: not retried, healed, analysed by the LLM, or reported as a bug.
    return PlaywrightRunResult(status="error", error_message=message, blocked=True)
