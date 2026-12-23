"""Runs Selenium C# scripts with NUnit (spec 0029).

Each run writes the script, the platform's harness, and the platform's project
file into the test case's run folder, builds it with `dotnet build`, then runs
it with `dotnet test`, whose JUnit logger writes the report. The project folder
is kept between runs of the same test case, so its restore is reused.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Callable

from backend.services.playwright_runner import PlaywrightRunResult
from backend.services.script_environment import script_environment
from backend.services.selenium_runners import common, toolchain

_HARNESS_ROOT = Path(__file__).parent / "harness" / "csharp"
_PROJECT = _HARNESS_ROOT / "SeleniumScript.csproj"
_HARNESS = _HARNESS_ROOT / "SeleniumTest.cs"
# The first build of a run folder restores the NuGet packages, and on a new server downloads them.
_BUILD_TIMEOUT_SECONDS = 600
# The project file is the platform's; nothing in the folders above it may change the build.
_BUILD_PROPERTIES = [
    "-p:ImportDirectoryBuildProps=false", "-p:ImportDirectoryBuildTargets=false",
    "-p:ImportDirectoryPackagesProps=false", "-nodeReuse:false",
]
_FILTER_SPECIAL = re.compile(r"([\\(),&|=!~])")


def test_filter(grep: str) -> str:
    """A `dotnet test --filter` that selects tests whose name contains `grep`."""
    return "Name~" + _FILTER_SPECIAL.sub(r"\\\1", grep)


class CSharpSeleniumRunner:
    language = "csharp"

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
        Playwright only; `grep` selects tests whose NUnit name contains it."""
        result = self._run(script, run_id, on_log, project_id, headless, target_url, grep)
        result.step_screenshots = common.step_screenshots(run_id)
        return result

    def _run(self, script, run_id, on_log, project_id, headless, target_url, grep) -> PlaywrightRunResult:
        try:
            dotnet = toolchain.dotnet()
        except toolchain.ToolMissing as exc:
            raise common.SeleniumRunnerError(f"Selenium C# scripts can't run: {exc}.") from exc
        run_dir = common.prepare_run_folder(run_id)
        project = run_dir / "dotnet"
        (project / "TestScript.cs").unlink(missing_ok=True)
        blocked = common.check_safety(script, self.language, on_log)
        if blocked is not None:
            return blocked

        project.mkdir(parents=True, exist_ok=True)
        # Only the platform's files and the checked script are compiled.
        for stale in project.glob("*.cs"):
            stale.unlink()
        shutil.copyfile(_PROJECT, project / "SeleniumScript.csproj")
        shutil.copyfile(_HARNESS, project / "SeleniumTest.cs")
        (project / "TestScript.cs").write_text(script, encoding="utf-8")

        build_env = toolchain.dotnet_environment(script_environment(passthrough=()))
        built = common.run_process(
            [dotnet, "build", "SeleniumScript.csproj", "-c", "Debug", "-nologo", "-v:q", "-clp:NoSummary", *_BUILD_PROPERTIES],
            project, build_env, _BUILD_TIMEOUT_SECONDS, on_log,
        )
        if built.timed_out or built.returncode != 0:
            errors = [line for line in built.lines if " error " in line] or built.lines[-12:]
            last = common.relative_paths("\n".join(errors[:12]), project) or "no output"
            return PlaywrightRunResult(
                status="error", error_message=f"The C# script does not compile:\n{last}", stdout_lines=built.lines,
            )

        report = run_dir / common.REPORT_NAME
        args = [
            dotnet, "test", "SeleniumScript.csproj", "--no-build", "-c", "Debug", "--nologo",
            "--logger", f"junit;LogFilePath={report};FailureBodyFormat=Verbose",
            "--logger", "console;verbosity=normal",
            *_BUILD_PROPERTIES,
        ]
        if grep:
            args += ["--filter", test_filter(grep)]
        args += ["--", f"NUnit.DefaultTimeout={self.timeout_seconds * 1000}"]
        env = common.run_environment(project_id, target_url, common.resolve_headless(headless), on_log, run_dir)
        env = toolchain.dotnet_environment(env)
        env["SELENIUM_SCREENSHOTS_DIR"] = str(run_dir / "screenshots")
        hard_timeout = self.timeout_seconds + common.STARTUP_MARGIN_SECONDS
        outcome = common.run_process(args, project, env, hard_timeout, on_log)
        return common.finish(run_dir, outcome, hard_timeout, "dotnet test", errors_are_failures=True)
