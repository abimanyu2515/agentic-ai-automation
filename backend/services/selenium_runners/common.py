"""What every Selenium runner shares (spec 0029): the run folder, the
environment, the process with its hard timeout, and the JUnit XML report."""

from __future__ import annotations

import queue
import re
import shutil
import subprocess
import threading
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from backend.services.playwright_runner import (
    _IS_WINDOWS,
    _MAX_TEST_ERROR_CHARS,
    PlaywrightRunResult,
    _kill_process_tree,
    _step_screenshots,
    _strip_ansi,
)
from backend.services.object_repository_harvest import FAILURE_PAGE_FILE
from backend.services.script_environment import script_environment
from backend.services.script_safety import ScriptSafetyUnavailable
from backend.services.workspace_paths import ARTIFACTS_ROOT, ENGINE_ROOT

# Starting a browser, and on a first run downloading its driver, takes longer than a Playwright start.
STARTUP_MARGIN_SECONDS = 60
REPORT_NAME = "report.xml"
FAILURE_SHOT = "failure.png"
# The page's elements at a failure, written by every harness for script repair.
# Never `harvest.json`: that file feeds the object repository.
FAILURE_PAGE = FAILURE_PAGE_FILE
# The platform's element extractor, which never reads a field's value.
_EXTRACTOR = ENGINE_ROOT / "object-harvest.js"


class SeleniumRunnerError(Exception):
    """A setup problem every run would hit the same way, such as a missing
    JDK. Same contract as `PlaywrightRunnerError`: never raised for one bad run."""


def prepare_run_folder(run_id: str) -> Path:
    """The test case's run folder with the last run's results removed."""
    run_dir = ARTIFACTS_ROOT / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    for name in (REPORT_NAME, FAILURE_PAGE, "report.json", "harvest.json", "a11y.json", "visual.json"):
        try:
            (run_dir / name).unlink(missing_ok=True)
        except OSError:
            pass
    for folder in ("screenshots", "visual-shots", "test-results", "build"):
        shutil.rmtree(run_dir / folder, ignore_errors=True)
    (run_dir / "screenshots").mkdir(parents=True, exist_ok=True)
    return run_dir


def check_safety(script: str, language: str, on_log: Callable[[str], None] | None) -> PlaywrightRunResult | None:
    """A blocked result when the script breaks its rules or can't be checked; None when it may run."""
    from backend.services import selenium_safety

    try:
        result = selenium_safety.check(script, language)
        refusal = None if result.safe else result.message
    except ScriptSafetyUnavailable as exc:
        refusal = f"Script not run: {exc}"
    if refusal is None:
        return None
    if on_log:
        on_log(refusal)
    return PlaywrightRunResult(status="error", error_message=refusal, blocked=True)


def run_environment(
    project_id: str | None, target_url: str | None, headless: bool, on_log, run_dir: Path | None = None,
) -> dict[str, str]:
    """Spec 0014, AC-1 and spec 0001, AC-4: the allowed environment, the
    project's own URL, and its credentials from the vault. Nothing else, but
    the harness settings: headless, and where the run folder and the element
    extractor are (neither is secret)."""
    env = script_environment()
    env.pop("TARGET_URL", None)
    if target_url:
        env["TARGET_URL"] = target_url
    env["SELENIUM_HEADLESS"] = "1" if headless else "0"
    if run_dir is not None:
        env["SELENIUM_RUN_DIR"] = str(run_dir)
        env["SELENIUM_EXTRACTOR"] = str(_EXTRACTOR)
    if project_id:
        try:
            from backend.services.vault_service import VaultService

            username, password = VaultService().get_credentials(project_id)
            if username:
                env["TARGET_USERNAME"] = username
            if password:
                env["TARGET_PASSWORD"] = password
        except Exception as exc:
            if on_log:
                on_log(f"[Warning] Failed to load credentials from vault: {type(exc).__name__}")
    return env


def resolve_headless(headless: bool | None) -> bool:
    if headless is not None:
        return headless
    try:
        from backend.config.settings import get_settings

        return bool(get_settings().playwright.headless)
    except Exception:
        return True


@dataclass
class ProcessOutcome:
    lines: list[str] = field(default_factory=list)
    timed_out: bool = False
    returncode: int | None = None


def run_process(
    args: list[str], cwd: Path, env: dict[str, str], hard_timeout: float, on_log: Callable[[str], None] | None,
) -> ProcessOutcome:
    """Run `args`, streaming each output line to `on_log`; kill the whole process tree past the timeout."""
    popen_kwargs = {
        "cwd": cwd,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.STDOUT,
        "stdin": subprocess.DEVNULL,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "env": env,
    }
    if _IS_WINDOWS:
        popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        popen_kwargs["start_new_session"] = True
    process = subprocess.Popen(args, **popen_kwargs)

    lines_queue: queue.Queue = queue.Queue()

    def read(stream) -> None:
        for line in iter(stream.readline, ""):
            lines_queue.put(line)
        stream.close()

    threading.Thread(target=read, args=(process.stdout,), daemon=True).start()
    outcome = ProcessOutcome()

    def take(line: str) -> None:
        text = _strip_ansi(line.strip())
        if text:
            outcome.lines.append(text)
            if on_log:
                on_log(text)

    started = time.time()
    while True:
        if time.time() - started > hard_timeout:
            _kill_process_tree(process.pid)
            outcome.timed_out = True
            break
        try:
            take(lines_queue.get_nowait())
        except queue.Empty:
            if process.poll() is not None:
                break
            time.sleep(0.05)
    while not lines_queue.empty():
        take(lines_queue.get_nowait())
    outcome.returncode = process.poll()
    return outcome


def finish(
    run_dir: Path, outcome: ProcessOutcome, hard_timeout: float, tool: str, errors_are_failures: bool = False,
) -> PlaywrightRunResult:
    """The run's result from its JUnit report, or an error that says why there is none.

    `errors_are_failures`: the JUnit console launcher reports any exception
    other than an assertion as `<error>`, a timed out wait included, where
    pytest and Mocha report a failure. Set it so those runs count as failed.
    """
    report_path = run_dir / REPORT_NAME
    if outcome.timed_out:
        return PlaywrightRunResult(
            status="error",
            duration_seconds=float(hard_timeout),
            error_message=f"{tool} did not finish within {hard_timeout:.0f}s and was force-killed.",
            stdout_lines=outcome.lines,
        )
    if not report_path.exists():
        last = "\n".join(outcome.lines[-8:]) if outcome.lines else "No output"
        return PlaywrightRunResult(
            status="error",
            error_message=f"{tool} did not produce a test report. Last output: {last}",
            stdout_lines=outcome.lines,
        )
    result = parse_junit(report_path, outcome.lines, errors_are_failures)
    failure_shot = run_dir / "screenshots" / FAILURE_SHOT
    if failure_shot.exists():
        result.screenshot_path = str(failure_shot)
    return result


def parse_junit(report_path: Path, stdout_lines: list[str], errors_are_failures: bool = False) -> PlaywrightRunResult:
    """Map a JUnit XML report onto the Playwright runner's status rules."""
    try:
        root = ET.parse(report_path).getroot()
    except (ET.ParseError, OSError) as exc:
        return PlaywrightRunResult(status="error", error_message=f"Failed to read the test report: {exc}", stdout_lines=stdout_lines)

    tests: list[tuple[str, str, str | None, float]] = []
    for case in root.iter("testcase"):
        title = case.get("name") or "test"
        try:
            duration = float(case.get("time") or 0)
        except ValueError:
            duration = 0.0
        failure = case.find("failure")
        error = case.find("error")
        if failure is not None:
            tests.append((title, "failed", _message(failure), duration))
        elif error is not None:
            tests.append((title, "failed" if errors_are_failures else "error", _message(error), duration))
        elif case.find("skipped") is not None:
            tests.append((title, "skipped", None, duration))
        else:
            tests.append((title, "passed", None, duration))

    if not tests:
        # The file loaded but no test was found or collected: a script problem, not a verdict.
        message = _collection_error(root) or "No test found in the generated script"
        return PlaywrightRunResult(status="error", error_message=message, stdout_lines=stdout_lines)

    statuses = [status for _, status, _, _ in tests]
    if "failed" in statuses:
        status = "failed"
    elif "error" in statuses:
        status = "error"
    elif all(item == "skipped" for item in statuses):
        status = "skipped"
    else:
        status = "passed"

    unsuccessful = [test for test in tests if test[1] in {"failed", "error"}]
    if len(tests) == 1:
        error_message = tests[0][2]
    else:
        error_message = "\n\n".join(
            f"{title}: {(message or 'status ' + item)[:_MAX_TEST_ERROR_CHARS]}"
            for title, item, message, _ in unsuccessful
        ) or None
        if error_message:
            error_message = f"{len(unsuccessful)} of {len(tests)} tests did not pass.\n\n{error_message}"

    return PlaywrightRunResult(
        status=status,
        duration_seconds=sum(duration for *_, duration in tests),
        error_message=error_message,
        stdout_lines=stdout_lines,
        tests_run=sum(item != "skipped" for item in statuses),
    )


def _message(element: ET.Element) -> str:
    head = (element.get("message") or "").strip()
    body = (element.text or "").strip()
    text = head if not body else (f"{head}\n{body}" if head and head not in body else body)
    return _strip_ansi(text)[:4000] or "Test did not pass"


def _collection_error(root: ET.Element) -> str | None:
    for tag in ("error", "failure"):
        element = root.find(f".//{tag}")
        if element is not None:
            return _message(element)
    return None


def step_screenshots(run_id: str) -> list[str]:
    return _step_screenshots(ARTIFACTS_ROOT / run_id / "screenshots")


def relative_paths(text: str, folder: Path) -> str:
    """`text` with `folder`'s absolute path removed, so a compiler message names only the file."""
    # Longest first, so the separator after the folder goes too.
    for prefix in (str(folder) + "\\", str(folder) + "/", str(folder)):
        text = text.replace(prefix, "")
    return text


def safe_class_name(text: str, fallback: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_]", "", text)
    return cleaned if cleaned and not cleaned[0].isdigit() else fallback
