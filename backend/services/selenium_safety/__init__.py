"""Safety checks for Selenium scripts, one per language (spec 0029).

Each language has its own parser based allow-list. A language whose check is
not available here raises `ScriptSafetyUnavailable`, which means no run, the
same rule spec 0014 sets for Playwright.
"""

from __future__ import annotations

from backend.services.script_safety import ScriptSafetyResult, ScriptSafetyUnavailable


def check(script: str, language: str) -> ScriptSafetyResult:
    """Check a Selenium script written in `language`. Never runs the script."""
    if language == "python":
        from backend.services.selenium_safety.python_rules import check as check_python

        return check_python(script)
    if language == "javascript":
        from backend.services.selenium_safety.javascript_rules import check as check_javascript

        return check_javascript(script)
    if language == "java":
        from backend.services.selenium_safety.java_rules import check as check_java

        return check_java(script)
    if language == "csharp":
        from backend.services.selenium_safety.csharp_rules import check as check_csharp

        return check_csharp(script)
    raise ScriptSafetyUnavailable(f"No safety check is available for Selenium {language} scripts")
