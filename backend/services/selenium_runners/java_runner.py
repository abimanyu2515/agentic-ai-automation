"""Runs Selenium Java scripts with JUnit 5 (spec 0029).

Maven runs once per harness version, only to download the Selenium and JUnit
jars; their class path and the compiled harness are cached. Each run then
compiles the script with `javac` against that class path and runs it with
the JUnit console launcher, which writes the JUnit XML report.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Callable

from backend.services.playwright_runner import PlaywrightRunResult
from backend.services.script_environment import script_environment
from backend.services.selenium_runners import common, toolchain

_HARNESS_ROOT = Path(__file__).parent / "harness" / "java"
_POM = _HARNESS_ROOT / "pom.xml"
_HARNESS = _HARNESS_ROOT / "harness" / "SeleniumHarness.java"
# The first download of the jars can take minutes; later runs never call Maven.
_DEPENDENCY_TIMEOUT_SECONDS = 600
_COMPILE_TIMEOUT_SECONDS = 120
_PUBLIC_CLASS = re.compile(r"^\s*public\s+(?:(?:final|abstract)\s+)*class\s+([A-Za-z_]\w*)", re.M)
_ANY_CLASS = re.compile(r"^\s*(?:(?:public|final|abstract)\s+)*class\s+([A-Za-z_]\w*)", re.M)


def _build_environment() -> dict[str, str]:
    """Environment for Maven and javac: the allowed names, plus where the JDK is."""
    env = script_environment(passthrough=())
    for name in ("JAVA_HOME", "MAVEN_HOME", "M2_HOME"):
        if os.environ.get(name):
            env[name] = os.environ[name]
    return env


def _dependencies(javac: str, on_log: Callable[[str], None] | None) -> tuple[str, Path]:
    """`(class path of the jars, folder of the compiled harness)`, built once."""

    def build(folder: Path) -> None:
        try:
            mvn = toolchain.maven()
        except toolchain.ToolMissing as exc:
            raise common.SeleniumRunnerError(f"Selenium Java scripts can't run: {exc}.") from exc
        if on_log:
            on_log("Downloading the Selenium and JUnit jars with Maven (first Java run only)...")
        shutil.copyfile(_POM, folder / "pom.xml")
        env = _build_environment()
        outcome = common.run_process(
            [mvn, "-B", "-q", "-f", "pom.xml", "dependency:build-classpath", "-Dmdep.outputFile=classpath.txt"],
            folder, env, _DEPENDENCY_TIMEOUT_SECONDS, None,
        )
        classpath_file = folder / "classpath.txt"
        if outcome.timed_out or outcome.returncode != 0 or not classpath_file.exists():
            last = "\n".join(outcome.lines[-8:]) or "no output"
            raise common.SeleniumRunnerError(f"Selenium Java scripts can't run: Maven could not download the jars. {last}")
        classes = folder / "classes"
        process = subprocess.run(
            [javac, "-proc:none", "-encoding", "UTF-8", "-nowarn",
             "-cp", classpath_file.read_text(encoding="utf-8").strip(), "-d", str(classes), str(_HARNESS)],
            capture_output=True, timeout=_COMPILE_TIMEOUT_SECONDS, check=False, env=env,
        )
        if process.returncode != 0:
            raise common.SeleniumRunnerError(
                "Selenium Java scripts can't run: the harness did not compile. "
                + process.stderr.decode("utf-8", "replace").strip()[-400:]
            )

    key = toolchain.sources_hash(_POM, _HARNESS, extra=javac)
    folder = toolchain.cached_build("java", key, build)
    return (folder / "classpath.txt").read_text(encoding="utf-8").strip(), folder / "classes"


def class_name(script: str) -> str:
    """The script's public class, which javac needs as its file name."""
    match = _PUBLIC_CLASS.search(script) or _ANY_CLASS.search(script)
    return match.group(1) if match else "GeneratedTest"


class JavaSeleniumRunner:
    language = "java"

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
        """Same arguments as `PlaywrightRunner.run`. Saved sessions and video are
        Playwright only. `grep` is ignored: callers pass a dataset id, which can't
        be part of a Java method name, so the whole class runs."""
        result = self._run(script, run_id, on_log, project_id, headless, target_url)
        result.step_screenshots = common.step_screenshots(run_id)
        return result

    def _run(self, script, run_id, on_log, project_id, headless, target_url) -> PlaywrightRunResult:
        try:
            java, javac = toolchain.java_tools()
        except toolchain.ToolMissing as exc:
            raise common.SeleniumRunnerError(f"Selenium Java scripts can't run: {exc}.") from exc
        run_dir = common.prepare_run_folder(run_id)
        shutil.rmtree(run_dir / "src", ignore_errors=True)
        blocked = common.check_safety(script, self.language, on_log)
        if blocked is not None:
            return blocked
        classpath, harness_classes = _dependencies(javac, on_log)

        name = class_name(script)
        source = run_dir / "src" / f"{name}.java"
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_text(script, encoding="utf-8")
        classes = run_dir / "build" / "classes"
        compile_classpath = os.pathsep.join([classpath, str(harness_classes)])

        build_env = _build_environment()
        compiled = common.run_process(
            [javac, "-proc:none", "-encoding", "UTF-8", "-nowarn", "-implicit:none",
             "-cp", compile_classpath, "-d", str(classes), str(source)],
            run_dir, build_env, _COMPILE_TIMEOUT_SECONDS, on_log,
        )
        if compiled.timed_out or compiled.returncode != 0:
            last = common.relative_paths("\n".join(compiled.lines[-12:]), source.parent) or "no output"
            return PlaywrightRunResult(
                status="error", error_message=f"The Java script does not compile:\n{last}", stdout_lines=compiled.lines,
            )

        reports = run_dir / "build" / "reports"
        args = [
            java, "-Djava.awt.headless=true",
            "-cp", os.pathsep.join([str(classes), compile_classpath]),
            "org.junit.platform.console.ConsoleLauncher", "execute",
            "--disable-banner", "--disable-ansi-colors", "--details=tree",
            "--select-class", name, "--include-classname", ".*",
            "--reports-dir", str(reports),
            f"--config=junit.jupiter.execution.timeout.default={self.timeout_seconds} s",
        ]
        env = common.run_environment(project_id, target_url, common.resolve_headless(headless), on_log, run_dir)
        hard_timeout = self.timeout_seconds + common.STARTUP_MARGIN_SECONDS
        outcome = common.run_process(args, run_dir, env, hard_timeout, on_log)
        for report in sorted(reports.glob("TEST-*.xml")):
            shutil.copyfile(report, run_dir / common.REPORT_NAME)
            break
        return common.finish(run_dir, outcome, hard_timeout, "JUnit", errors_are_failures=True)
