"""Checks a repaired Selenium script must pass, per language (spec 0029 amendment).

The Playwright repair gates in `data_driven_script.py` read JavaScript with
Playwright's `test(` and `expect(`. A Selenium script is Python, JavaScript
(Mocha), Java (JUnit 5), or C# (NUnit), so it gets the same rules written for
its language: the repair may not drop an assertion, change the number of
tests, skip a test, assert a constant, swallow a failure, or end a test early.

Pure functions of the script text. Strings and comments never count.
"""

from __future__ import annotations

import io
import re
import tokenize

from backend.services.data_driven_script import code_only as _c_like_code_only

_ASSERTIONS = {
    "python": re.compile(r"\bassert\b"),
    "javascript": re.compile(r"\bassert(?:\s*\.\s*\w+)?\s*\(|\bexpect\s*\("),
    "java": re.compile(r"\bassert[A-Z]\w*\s*\("),
    "csharp": re.compile(r"\b(?:Classic)?Assert\s*\.\s*\w+\s*\("),
}

_TESTS = {
    "python": re.compile(r"(?m)^[ \t]*(?:async[ \t]+)?def[ \t]+test\w*"),
    "javascript": re.compile(r"\bit\s*(?:\.\s*\w+\s*)?\("),
    "java": re.compile(r"@\s*(?:Test|RepeatedTest)\b"),
    "csharp": re.compile(r"\[\s*(?:Test|TestCase)\b"),
}

# Constructs that let a test pass without checking anything. An edit may keep
# the ones a script already has, never add one.
_WEAKENING = {
    "python": (
        (re.compile(r"\bpytest\s*\.\s*(?:skip|xfail)\b|\bmark\s*\.\s*(?:skip|skipif|xfail)\b"), "skips a test or expects it to fail"),
        (re.compile(r"\bassert\s+(?:True|1)\b"), "asserts a constant instead of the page"),
        (re.compile(r"\bexcept\b"), "catches an error, which can hide a failed assertion"),
        (re.compile(r"(?m)\breturn[ \t]*$"), "ends a test early with return"),
    ),
    "javascript": (
        (re.compile(r"\b(?:it|describe)\s*\.\s*(?:skip|only)\s*\(|\bthis\s*\.\s*skip\s*\(|\bx(?:it|describe)\s*\("), "skips or limits a test"),
        (re.compile(r"\bassert(?:\s*\.\s*ok)?\s*\(\s*true\s*\)|\bexpect\s*\(\s*(?:true|false)\s*\)"), "asserts a constant instead of the page"),
        (re.compile(r"\.\s*catch\s*\("), "ignores a failure with catch()"),
        (re.compile(r"\breturn\s*;"), "ends a test early with return"),
    ),
    "java": (
        (re.compile(r"@\s*Disabled\b|\bassume(?:True|False|That)\s*\(|\babort\s*\("), "skips a test"),
        (re.compile(r"\bassertTrue\s*\(\s*true\s*\)|\bassertFalse\s*\(\s*false\s*\)"), "asserts a constant instead of the page"),
        (re.compile(r"\breturn\s*;"), "ends a test early with return"),
    ),
    "csharp": (
        (re.compile(r"[\[,]\s*(?:Ignore|Explicit)\b|\bAssert\s*\.\s*(?:Ignore|Inconclusive|Pass)\s*\(|\bAssume\s*\."), "skips a test"),
        (re.compile(r"\bAssert\s*\.\s*(?:That|IsTrue)\s*\(\s*true\s*\)|\bAssert\s*\.\s*IsFalse\s*\(\s*false\s*\)"), "asserts a constant instead of the page"),
        (re.compile(r"\breturn\s*;"), "ends a test early with return"),
    ),
}

_TRY = re.compile(r"\btry\s*\{")
_PAIRS = {"(": ")", "[": "]", "{": "}"}


def code_only(script: str | None, language: str) -> str:
    """The script with strings and comments removed, so only real code is counted."""
    text = script or ""
    if language != "python":
        # JavaScript, Java, and C# share `//`, `/* */`, and quoted strings.
        return _c_like_code_only(text)
    skipped = {tokenize.COMMENT, tokenize.STRING}
    for name in ("FSTRING_START", "FSTRING_MIDDLE", "FSTRING_END"):
        if hasattr(tokenize, name):
            skipped.add(getattr(tokenize, name))
    lines: dict[int, list[str]] = {}
    try:
        for token in tokenize.generate_tokens(io.StringIO(text).readline):
            if token.type in skipped:
                continue
            lines.setdefault(token.start[0], []).append(token.string)
    except (tokenize.TokenError, IndentationError, SyntaxError):
        # Not valid Python; drop `#` comments line by line instead.
        return "\n".join(line.split("#", 1)[0] for line in text.splitlines())
    indent = re.compile(r"^[ \t]*")
    source_lines = text.splitlines()
    return "\n".join(
        (indent.match(source_lines[number - 1]).group(0) if number - 1 < len(source_lines) else "")
        + " ".join(part for part in lines.get(number, []) if part.strip())
        for number in range(1, len(source_lines) + 1)
    )


def count_assertions(script: str | None, language: str) -> int:
    return len(_ASSERTIONS[language].findall(code_only(script, language)))


def _closing(code: str, start: int) -> int:
    depth = 0
    for index in range(start, len(code)):
        if code[index] == "{":
            depth += 1
        elif code[index] == "}":
            depth -= 1
            if depth == 0:
                return index
    return -1


def _tries_with_assertion(code: str, language: str) -> int:
    count = 0
    for match in _TRY.finditer(code):
        end = _closing(code, match.end() - 1)
        count += bool(end > 0 and _ASSERTIONS[language].search(code, match.end(), end))
    return count


def edit_issues(old: str, new: str, language: str) -> list[str]:
    """Why `new` would test less than `old`; empty when the edit keeps the test's checks."""
    old_code, new_code = code_only(old, language), code_only(new, language)
    issues = [
        f"The repaired script {what}"
        for pattern, what in _WEAKENING[language]
        if len(pattern.findall(new_code)) > len(pattern.findall(old_code))
    ]
    if language != "python" and _tries_with_assertion(new_code, language) > _tries_with_assertion(old_code, language):
        issues.append("The repaired script wraps an assertion in try/catch")
    if len(_TESTS[language].findall(new_code)) != len(_TESTS[language].findall(old_code)):
        issues.append("The repaired script changed the number of tests")
    return issues
