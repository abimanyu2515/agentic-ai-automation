"""Safety rules for Selenium C# scripts (spec 0029).

The rules live in `csharp/Program.cs`, which parses a script with Roslyn and
never compiles or runs it. This module builds the checker once into the
Selenium cache (the first build downloads Roslyn from NuGet), runs it with the
script on standard input, and raises `ScriptSafetyUnavailable` whenever it
can't run.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

from backend.services.script_environment import script_environment
from backend.services.script_safety import ScriptSafetyResult, ScriptSafetyUnavailable, ScriptViolation
from backend.services.selenium_runners import toolchain

_SOURCE_ROOT = Path(__file__).parent / "csharp"
_SOURCES = (_SOURCE_ROOT / "CSharpSafety.csproj", _SOURCE_ROOT / "Program.cs")
_BUILD_TIMEOUT_SECONDS = 600
_TIMEOUT_SECONDS = 60


def _checker(dotnet: str) -> Path:
    def build(folder: Path) -> None:
        # Built from a copy, so the build's obj and bin folders never land in the repository.
        source = folder / "src"
        source.mkdir()
        for path in _SOURCES:
            shutil.copyfile(path, source / path.name)
        process = subprocess.run(
            [dotnet, "build", str(source / "CSharpSafety.csproj"), "-c", "Release", "-o", str(folder / "out"),
             "-nologo", "-v:q", "-nodeReuse:false",
             "-p:ImportDirectoryBuildProps=false", "-p:ImportDirectoryBuildTargets=false"],
            capture_output=True, timeout=_BUILD_TIMEOUT_SECONDS, check=False,
            env=toolchain.dotnet_environment(script_environment(passthrough=())),
        )
        if process.returncode != 0:
            raise ScriptSafetyUnavailable(
                "The Selenium C# safety check failed to build: "
                + process.stdout.decode("utf-8", "replace").strip()[-400:]
            )

    return toolchain.cached_build("csharp-safety", toolchain.sources_hash(*_SOURCES, extra=dotnet), build) / "out"


@lru_cache(maxsize=256)
def check(script: str) -> ScriptSafetyResult:
    try:
        dotnet = toolchain.dotnet()
    except toolchain.ToolMissing as exc:
        raise ScriptSafetyUnavailable(f"The Selenium C# safety check needs {exc}") from exc
    try:
        folder = _checker(dotnet)
        process = subprocess.run(
            [dotnet, str(folder / "CSharpSafety.dll")],
            input=script.encode("utf-8"),
            capture_output=True,
            timeout=_TIMEOUT_SECONDS,
            check=False,
            env=toolchain.dotnet_environment(script_environment(passthrough=())),
        )
        if process.returncode != 0:
            raise ScriptSafetyUnavailable(
                "The Selenium C# safety check failed: " + process.stderr.decode("utf-8", "replace").strip()[-300:]
            )
        violations = [ScriptViolation.model_validate(item) for item in json.loads(process.stdout)]
    except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
        raise ScriptSafetyUnavailable(f"The Selenium C# safety check could not run: {type(exc).__name__}") from exc
    return ScriptSafetyResult(safe=not violations, violations=violations, guarded=script)
