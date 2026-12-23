"""The JDK, Maven, and .NET tools the Java and C# Selenium paths use (spec 0029),
and a build-once cache for what they compile from platform sources.

A cache entry is a folder named by a hash of its sources, so a changed source
builds a new entry and an old one is never reused. An entry counts only once
its `.done` marker exists, so a build that failed halfway is built again.
"""

from __future__ import annotations

import hashlib
import shutil
import threading
from pathlib import Path
from typing import Callable

from backend.services.workspace_paths import SELENIUM_CACHE_ROOT

_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


class ToolMissing(Exception):
    """A tool the language needs is not installed; the message says what to install."""


def java_tools() -> tuple[str, str]:
    """`(java, javac)` of a full JDK."""
    java, javac = shutil.which("java"), shutil.which("javac")
    if java is None or javac is None:
        raise ToolMissing("a JDK 17 or newer was not found on PATH (`java` and `javac`)")
    return java, javac


def maven() -> str:
    mvn = shutil.which("mvn")
    if mvn is None:
        raise ToolMissing("Maven was not found on PATH (`mvn`); it downloads the Selenium and JUnit jars once")
    return mvn


def dotnet() -> str:
    tool = shutil.which("dotnet")
    if tool is None:
        raise ToolMissing("the .NET 8 SDK was not found on PATH (`dotnet`)")
    return tool


def dotnet_environment(env: dict[str, str]) -> dict[str, str]:
    """`env` plus the settings that keep the .NET CLI quiet, offline from telemetry, and leave no build servers running."""
    return {
        **env,
        "DOTNET_CLI_TELEMETRY_OPTOUT": "1",
        "DOTNET_NOLOGO": "1",
        "DOTNET_SKIP_FIRST_TIME_EXPERIENCE": "1",
        "DOTNET_GENERATE_ASPNET_CERTIFICATE": "0",
        "DOTNET_CLI_USE_MSBUILD_SERVER": "0",
        "MSBUILDDISABLENODEREUSE": "1",
        "NUGET_XMLDOC_MODE": "skip",
    }


def sources_hash(*paths: Path, extra: str = "") -> str:
    digest = hashlib.sha256(extra.encode("utf-8"))
    for path in sorted(paths):
        digest.update(path.name.encode("utf-8"))
        digest.update(path.read_bytes())
    return digest.hexdigest()[:16]


def cached_build(name: str, key: str, build: Callable[[Path], None]) -> Path:
    """The folder `SELENIUM_CACHE_ROOT/name/key`, built by `build(folder)` the first time.

    One build at a time per entry. `build` raises to fail; the next call tries again.
    """
    folder = SELENIUM_CACHE_ROOT / name / key
    done = folder / ".done"
    if done.exists():
        return folder
    with _LOCKS_GUARD:
        lock = _LOCKS.setdefault(f"{name}/{key}", threading.Lock())
    with lock:
        if done.exists():
            return folder
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True, exist_ok=True)
        build(folder)
        done.write_text("ok", encoding="utf-8")
    return folder
