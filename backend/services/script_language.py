"""Which language a stored script is written in (spec 0029).

The run path reads the language from the script text, never from a stored
field: a hand edit can change the language, and the safety check and the
runner must agree with what will actually run. A script whose language can't
be told apart is not run.
"""

from __future__ import annotations

import re
from typing import Literal

SeleniumLanguage = Literal["python", "java", "javascript", "csharp"]
SELENIUM_LANGUAGES: tuple[str, ...] = ("python", "java", "javascript", "csharp")
DEFAULT_SELENIUM_LANGUAGE = "python"

SELENIUM_LANGUAGE_LABELS = {
    "python": "Python (pytest)",
    "java": "Java (JUnit 5)",
    "javascript": "JavaScript (Mocha)",
    "csharp": "C# (NUnit)",
}

ScriptKind = Literal["playwright", "python", "java", "javascript", "csharp", "cucumber"]

_JAVA = re.compile(r"^\s*(import\s+(static\s+)?org\.openqa\.selenium|import\s+(static\s+)?org\.junit|package\s+[\w.]+\s*;)", re.M)
_CSHARP = re.compile(r"^\s*using\s+(OpenQA\.Selenium|NUnit\.Framework)\b", re.M)
_JAVASCRIPT = re.compile(r"""(require\(\s*['"]selenium-webdriver['"]\s*\)|from\s+['"]selenium-webdriver['"])""")
_PYTHON = re.compile(r"^\s*(from\s+selenium\b|import\s+selenium\b|import\s+pytest\b|from\s+pytest\b)", re.M)


def normalize_selenium_language(value: str | None) -> str:
    """A known language, or the default for a missing or unknown value."""
    cleaned = (value or "").strip().lower()
    aliases = {"py": "python", "js": "javascript", "node": "javascript", "c#": "csharp", "cs": "csharp", "dotnet": "csharp"}
    cleaned = aliases.get(cleaned, cleaned)
    return cleaned if cleaned in SELENIUM_LANGUAGES else DEFAULT_SELENIUM_LANGUAGE


def detect_script_language(script: str | None) -> ScriptKind:
    """The kind of a stored script. Selenium languages are checked before
    Playwright, so a Selenium JavaScript script is never run as Playwright."""
    text = script or ""
    if "Feature:" in text and "Scenario" in text:
        return "cucumber"
    if _JAVA.search(text):
        return "java"
    if _CSHARP.search(text):
        return "csharp"
    if _JAVASCRIPT.search(text):
        return "javascript"
    if _PYTHON.search(text) or ("webdriver." in text and "@playwright/test" not in text and "await " not in text):
        return "python"
    return "playwright"


def is_selenium_script(script: str | None) -> bool:
    return detect_script_language(script) in SELENIUM_LANGUAGES


def resolve_selenium_language(project, requested: str | None) -> str:
    """The language a new Selenium script is written in (spec 0029, AC-1 and AC-2).

    The test case page's choice counts only while the project lets each test
    case choose. Otherwise, or when the page sends none, the project's own
    language is used.
    """
    project_language = normalize_selenium_language(getattr(project, "selenium_language", None))
    if requested and getattr(project, "selenium_language_per_test_case", False):
        return normalize_selenium_language(requested)
    return project_language
