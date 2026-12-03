"""
Safe in place edits of stored Playwright scripts (spec 0011, AC-29 and AC-30).

A data driven script holds its datasets as arrays and runs one test per row:

    const datasets = [ { "id": ..., "type": ..., "data": {...} }, ... ];
    for (const row of datasets) { test.describe(row.id, () => { ... }); }

Script repair lets a model edit the code around the rows, never the rows:
`mask_datasets` cuts each array out, and `restore_datasets` puts the same text
back. `edit_issues` compares the script before and after an edit and reports
anything that would make the test check less than it did.

Pure functions with no I/O.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

# One left to right scan, so a quote in a comment or a // in a string is not
# misread. A regex literal is only recognised where a value can start.
_TOKENS = re.compile(
    r"(?P<comment>//[^\n]*|/\*[\s\S]*?\*/)"
    r"|(?P<string>'(?:[^'\\\n]|\\.)*'|\"(?:[^\"\\\n]|\\.)*\"|`(?:[^`\\]|\\[\s\S])*`)"
    r"|(?P<regex>(?<=[(,=:\[!&|?{};])[ \t]*/(?![/*])(?:[^/\\\n\[]|\\.|\[(?:[^\]\\\n]|\\.)*\])+/)"
)
_PLACEHOLDER = "__DATASET_ROWS_{}__"
_ANY_PLACEHOLDER = re.compile(r"__DATASET_ROWS_\d+__")
_LOOP = re.compile(r"\bfor\s*(?:await\s*)?\(")
_LOOP_HEADER = re.compile(r"\s*(?:const|let|var)\s+([\w$]+)\s+of\s+([\w$]+)\s*")
_FOR_EACH = re.compile(r"\.\s*(?:forEach|map)\s*\(")
_TEST = re.compile(r"\btest\s*\(")
_DECLARES_TEST = re.compile(r"\btest\s*(?:\.\s*describe\s*)?\(")
_EXPECT = re.compile(r"\bexpect\s*\(")
_TRY = re.compile(r"\btry\s*\{")
_PAIRS = {"(": ")", "[": "]", "{": "}"}

# Constructs that let a test pass without checking anything. An edit may keep
# the ones a script already has, never add one.
_WEAKENING = (
    (
        re.compile(
            r"\btest(?:\s*\.\s*describe)?\s*\.\s*(?:skip|fixme|fail|only)\s*\("
            r"|\b(?:testInfo|test\s*\.\s*info\s*\(\s*\))\s*\.\s*(?:skip|fixme|fail)\s*\("
        ),
        "skips, limits, or expects the failure of a test (skip, fixme, fail, only)",
    ),
    (re.compile(r"\bexpect\s*\(\s*(?:true|false)\s*\)"), "asserts a constant instead of the page"),
    (re.compile(r"\bexpect\s*\([^;]*?\.\s*catch\s*\("), "ignores a failed assertion with catch()"),
    (re.compile(r"\breturn\s*;"), "ends a test early with return"),
)


class DatasetLoopError(ValueError):
    """The script's dataset loop can't be edited without risking its rows."""


@dataclass(frozen=True)
class DatasetLoop:
    row: str      # loop variable, usually `row`
    array: str    # name of the dataset array
    start: int    # span of the loop body, braces included
    end: int


@dataclass(frozen=True)
class MaskedScript:
    script: str
    # placeholder -> (array name, original array text)
    arrays: dict[str, tuple[str, str]] = field(default_factory=dict)


def code_only(script: str) -> str:
    """The script with strings, comments, and regex literals blanked; offsets stay the same."""
    return _TOKENS.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), script)


def _without_comments(script: str) -> str:
    return _TOKENS.sub(
        lambda m: re.sub(r"[^\n]", " ", m.group(0)) if m.lastgroup == "comment" else m.group(0), script
    )


def count_assertions(script: str | None) -> int:
    """expect( calls in real code; a commented out assertion is not one."""
    return len(_EXPECT.findall(code_only(script or "")))


def _closing(code: str, start: int) -> int:
    """Index just past the bracket that closes the one at `start`; -1 when it never closes."""
    stack: list[str] = []
    for index in range(start, len(code)):
        char = code[index]
        if char in _PAIRS:
            stack.append(_PAIRS[char])
        elif char in ")]}":
            if not stack or stack.pop() != char:
                return -1
            if not stack:
                return index + 1
    return -1


def dataset_loops(script: str) -> list[DatasetLoop]:
    """Loops that declare tests, one per dataset row. Loops inside a test are not included.

    Raises DatasetLoopError for a loop in a form this module can't follow.
    """
    code = code_only(script)
    loops: list[DatasetLoop] = []
    for match in _LOOP.finditer(code):
        header_end = _closing(code, match.end() - 1)
        if header_end < 0:
            continue
        body = re.compile(r"\s*\{").match(code, header_end)
        if not body:
            continue
        end = _closing(code, body.end() - 1)
        if end < 0 or not _DECLARES_TEST.search(code, body.end(), end):
            continue
        header = _LOOP_HEADER.fullmatch(code, match.end(), header_end - 1)
        if not header:
            raise DatasetLoopError("the loop over the datasets is not a plain `for (const row of datasets)`")
        loops.append(DatasetLoop(header.group(1), header.group(2), body.end() - 1, end))
    for match in _FOR_EACH.finditer(code):
        end = _closing(code, match.end() - 1)
        if end > 0 and _DECLARES_TEST.search(code, match.end(), end):
            raise DatasetLoopError("the datasets are looped with forEach or map")
    return loops


def mask_datasets(script: str) -> MaskedScript:
    """Replace each dataset array with a placeholder. A script without dataset loops is unchanged.

    Raises DatasetLoopError when a loop reads rows that are not an array literal
    in the same script.
    """
    code = code_only(script)
    names = list(dict.fromkeys(loop.array for loop in dataset_loops(script)))
    if _ANY_PLACEHOLDER.search(script):
        raise DatasetLoopError("the script already contains a dataset placeholder")
    spans: list[tuple[int, int, str]] = []
    for name in names:
        declarations = list(re.finditer(
            rf"\b(?:const|let|var)\s+{re.escape(name)}(?:\s*:[^=\n]+)?\s*=\s*(?=\[)", code
        ))
        if len(declarations) != 1:
            raise DatasetLoopError(f"the dataset array `{name}` is not declared once in the script")
        start = declarations[0].end()
        end = _closing(code, start)
        if end < 0:
            raise DatasetLoopError(f"the dataset array `{name}` is not closed")
        spans.append((start, end, name))
    arrays: dict[str, tuple[str, str]] = {}
    parts: list[str] = []
    position = 0
    for index, (start, end, name) in enumerate(sorted(spans), start=1):
        placeholder = _PLACEHOLDER.format(index)
        arrays[placeholder] = (name, script[start:end])
        parts += [script[position:start], placeholder]
        position = end
    return MaskedScript("".join([*parts, script[position:]]), arrays)


def restore_datasets(script: str, arrays: dict[str, tuple[str, str]]) -> str:
    """Put the original rows back, character for character.

    Raises DatasetLoopError when a placeholder is missing, repeated, or no
    longer the value of its own array.
    """
    code = code_only(script)
    if Counter(_ANY_PLACEHOLDER.findall(script)) != Counter(list(arrays)):
        raise DatasetLoopError(
            "each dataset placeholder must stay in the script exactly once: " + ", ".join(arrays)
            if arrays else "the script must not contain a dataset placeholder"
        )
    for placeholder, (name, _) in arrays.items():
        if not re.search(
            rf"\b(?:const|let|var)\s+{re.escape(name)}(?:\s*:[^=\n]+)?\s*=\s*{placeholder}(?=\s*(?:;|\n|as\b))", code
        ):
            raise DatasetLoopError(f"`{name}` must still be declared as `const {name} = {placeholder};`")
    return _ANY_PLACEHOLDER.sub(lambda m: arrays[m.group(0)][1], script)


def _fields(text: str, row: str) -> set[str]:
    """Dataset fields read as row.data["field"] or row.data.field."""
    pattern = re.compile(
        rf"""\b{re.escape(row)}\.data(?:\[\s*(["'`])(?P<quoted>(?:[^\\]|\\.)*?)\1\s*\]|\.(?P<plain>[\w$]+))"""
    )
    return {match.group("quoted") or match.group("plain") or "" for match in pattern.finditer(text)}


def _tries_with_assertion(code: str) -> int:
    count = 0
    for match in _TRY.finditer(code):
        end = _closing(code, match.end() - 1)
        count += bool(end > 0 and _EXPECT.search(code, match.end(), end))
    return count


def edit_issues(old: str, new: str) -> list[str]:
    """Why `new` would test less than `old`; empty when the edit keeps the test's checks."""
    old_code, new_code = code_only(old), code_only(new)
    issues = [
        f"The repaired script {what}"
        for pattern, what in _WEAKENING
        if len(pattern.findall(new_code)) > len(pattern.findall(old_code))
    ]
    if _tries_with_assertion(new_code) > _tries_with_assertion(old_code):
        issues.append("The repaired script wraps an assertion in try/catch")
    if len(_TEST.findall(new_code)) != len(_TEST.findall(old_code)):
        issues.append("The repaired script changed the number of tests")
    try:
        old_loops, new_loops = dataset_loops(old), dataset_loops(new)
    except DatasetLoopError as exc:
        return [*issues, f"Dataset loop: {exc}"]
    if [(loop.row, loop.array) for loop in old_loops] != [(loop.row, loop.array) for loop in new_loops]:
        return [*issues, "The repaired script changed the loops over the datasets"]
    old_text, new_text = _without_comments(old), _without_comments(new)
    for before, after in zip(old_loops, new_loops):
        name, row = before.array, re.escape(before.row)
        old_body, new_body = old_text[before.start:before.end], new_text[after.start:after.end]
        old_body_code, new_body_code = old_code[before.start:before.end], new_code[after.start:after.end]
        missing = sorted(_fields(old_body, before.row) - _fields(new_body, before.row))
        if missing:
            issues.append(f"`{name}`: these dataset fields are no longer used: {', '.join(missing)}")
        describe = re.compile(rf"\btest\s*\.\s*describe\s*\(\s*{row}\.id\b")
        if describe.search(old_body_code) and not describe.search(new_body_code):
            issues.append(f"`{name}`: each dataset must keep its own test.describe({before.row}.id, ...)")
        if len(_TEST.findall(new_body_code)) != len(_TEST.findall(old_body_code)):
            issues.append(f"`{name}`: the number of tests per dataset changed")
        identity = re.compile(rf"\b{row}\.(?:id|type)\b")
        if len(identity.findall(new_body)) > len(identity.findall(old_body)):
            issues.append(f"`{name}`: the test must not treat single datasets differently by id or type")
        if re.search(rf"\b{row}(?:\.\w+|\[[^\]]*\])*\s*=(?![=>])", new_body_code):
            issues.append(f"`{name}`: the test must not change dataset values")
        if len(_EXPECT.findall(new_body_code)) < len(_EXPECT.findall(old_body_code)):
            issues.append(f"`{name}`: the test has fewer assertions than before")
    return issues


__all__ = [
    "DatasetLoop",
    "DatasetLoopError",
    "MaskedScript",
    "code_only",
    "count_assertions",
    "dataset_loops",
    "edit_issues",
    "mask_datasets",
    "restore_datasets",
]
