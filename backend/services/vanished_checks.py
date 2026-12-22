"""Keeps the check of a vanished message directly after its action in a written script (spec 0025, AC-24).

The message shows for a few seconds only, so its check passes only when it runs
straight after the action that showed the message. The LLM writes the script
from the recorded trace and can move or drop such a check. These pure functions
find that, and put the recorded line in place.

Between the action and its check there may be only comments, `console.log`
lines, and other vanished checks. An action written as several statements (a
typed value: `clear()`, then `pressSequentially(...)`) is found by its last one,
so its check goes after the typing, and a `clear()` is never a misplaced line.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable, Optional

_MARKER = re.compile(r"__TEST_DATA_\d+__")
_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f"}
_POSITIVE = re.compile(r"\)\.(?:toBeVisible|toHaveText|toContainText)\(")
_CREDENTIAL = re.compile(r"process\.env\.(TARGET_USERNAME|TARGET_PASSWORD)(?:!| as string|(?:\?\?|\|\|)'')*")


@dataclass
class _Statement:
    """One statement, with spacing and quote style removed, and its place in the script."""

    code: str
    start: int
    end: int


@dataclass
class ScriptValues:
    """A template's recorded values and the markers that replace them. Empty for a single script."""

    values: dict[str, str] = field(default_factory=dict)

    @classmethod
    def of(cls, sample_data: dict[str, str], markers: dict[str, str]) -> "ScriptValues":
        values: dict[str, str] = {}
        for name, marker in markers.items():
            value = str(sample_data.get(name, ""))
            if value:
                values.setdefault(value, marker)
        found = cls(values)
        # Two fields can hold the same value; compare their markers as one.
        found._same = {
            marker: values[str(sample_data[name])] for name, marker in markers.items() if sample_data.get(name)
        }
        return found

    def __post_init__(self) -> None:
        self._same: dict[str, str] = {}
        long = sorted((value for value in self.values if len(value) >= 3), key=len, reverse=True)
        options = "|".join([_MARKER.pattern, *map(re.escape, long)])
        self._anywhere = re.compile(options)
        # In a written line, a value inside a longer word is a coincidence: "tom" in "customer".
        self._whole = re.compile("|".join([_MARKER.pattern, *(rf"(?<!\w){re.escape(value)}(?!\w)" for value in long)]))

    def compared(self, text: str) -> str:
        """A string literal's text with every recorded value as its marker."""
        if text in self.values:
            return self.values[text]
        return self._anywhere.sub(
            lambda match: self.values.get(match.group()) or self._same.get(match.group(), match.group()), text
        )

    def written(self, text: str) -> str:
        """The same for a line this code writes: values of 3 or more characters."""
        return self._whole.sub(lambda match: self.values.get(match.group(), match.group()), text)

    def credential(self, name: str) -> Optional[str]:
        return self.values.get(f"{{{{{name}}}}}")


def _read_string(script: str, start: int) -> tuple[str, int]:
    """The text of the string literal at `start`, and where it ends."""
    quote, index, text = script[start], start + 1, []
    while index < len(script) and script[index] != quote:
        char = script[index]
        if char == "\\" and index + 1 < len(script):
            index += 1
            char = _ESCAPES.get(script[index], script[index])
        text.append(char)
        index += 1
    return "".join(text), index + 1


def _skip_regex(script: str, start: int) -> int:
    index, in_class = start + 1, False
    while index < len(script) and script[index] != "\n":
        char = script[index]
        if char == "\\":
            index += 1
        elif char == "[":
            in_class = True
        elif char == "]":
            in_class = False
        elif char == "/" and not in_class:
            return index + 1
        index += 1
    return start + 1


def _statements(script: str, values: ScriptValues) -> list[_Statement]:
    """The script's statements in order. A block's opening and closing parts count as statements."""
    found: list[_Statement] = []
    parts: list[str] = []
    start = last = index = depth = 0
    blocks: list[int] = []

    def credential(match: re.Match) -> str:
        marker = values.credential(match.group(1))
        return f"'{marker}'" if marker else f"process.env.{match.group(1)}"

    def finish() -> None:
        nonlocal parts
        code = re.sub(r",([)\]}])", r"\1", "".join(parts))
        code = _CREDENTIAL.sub(credential, code)
        if code:
            found.append(_Statement(code, start, last))
        parts = []

    while index < len(script):
        char = script[index]
        if script.startswith("//", index):
            index = script.find("\n", index) if "\n" in script[index:] else len(script)
            continue
        if script.startswith("/*", index):
            close = script.find("*/", index)
            index = len(script) if close < 0 else close + 2
            continue
        if char.isspace():
            if char == "\n" and not depth and parts and parts[-1][-1] in ")'":
                following = script[index:].lstrip()
                if following[:1] not in (".", ")", ",", "?", ":", "+", "|", "&"):
                    finish()
            # A space between two words matters: `const x`.
            following = script[index + 1:index + 2]
            if parts and re.match(r"\w", following) and re.match(r"\w", parts[-1][-1]) and parts[-1] not in ("await",):
                parts.append(" ")
            index += 1
            continue
        if not parts:
            start = index
        before = parts[-1] if parts else ""
        if char in "'\"`":
            text, index = _read_string(script, index)
            parts.append("'" + values.compared(text).replace('"', "'") + "'")
        elif char == "/" and before[-1:] in ("", "(", ",", "=", ":", "[", "!", "&", "|"):
            end = _skip_regex(script, index)
            parts.append(script[index:end])
            index = end
        elif char == "{" and ("".join(parts[-2:]).endswith("=>") or before in ("", ")", "else", "try", "finally", "do")):
            parts.append(char)
            index += 1
            last = index
            finish()
            blocks.append(depth)
            depth = 0
            continue
        elif char == "}" and not depth and blocks:
            finish()
            start, parts = index, ["}"]
            index += 1
            last = index
            depth = blocks.pop()
            if not depth and script[index:].lstrip()[:1] not in (")", ".", ",", ";"):
                finish()
            continue
        elif char == ";" and not depth:
            index += 1
            last = index
            finish()
            continue
        else:
            word = re.match(r"\w+", script[index:index + 200])
            text = word.group() if word else char
            parts.append(text)
            index += len(text)
            depth += text in "([{" and len(text) == 1
            depth -= text in ")]}" and len(text) == 1 and depth > 0
        last = index
    finish()
    return found


def _normal(line: str, values: ScriptValues) -> str:
    return "".join(statement.code for statement in _statements(line, values))


def _last(line: str, values: ScriptValues) -> str:
    """An action's last statement. A typed value is `clear()` then `pressSequentially(...)`,
    and the script is matched on the second, whether the two share a line or not (AC-28)."""
    statements = _statements(line, values)
    return statements[-1].code if statements else ""


@dataclass
class _Group:
    """One action and the vanished checks that belong directly after it."""

    action: Optional[dict]  # None for the first page load
    occurrence: int
    total: int
    checks: list[dict] = field(default_factory=list)


def _groups(history: list[dict], values: ScriptValues) -> list[_Group]:
    groups: list[_Group] = []
    current = _Group(None, 1, 1)
    codes = [None if entry.get("vanished") else _last(entry["ts_playwright_code"], values) for entry in history]
    for index, entry in enumerate(history):
        if entry.get("vanished"):
            if not current.checks:
                groups.append(current)
            current.checks.append(entry)
        else:
            current = _Group(entry, codes[:index + 1].count(codes[index]), codes.count(codes[index]))
    return groups


class VanishedChecks:
    """The vanished checks of one recording, compared with a script written from it."""

    def __init__(
        self, history: list[dict], goto: str, line: Callable[[dict, ScriptValues], str],
        values: Optional[ScriptValues] = None,
    ) -> None:
        """`goto` is how the script's first page load starts, such as `await page.goto(BASE_URL`.
        `line` writes a check's TypeScript, with a template's markers."""
        self._values = values or ScriptValues()
        self._goto_text = f"{goto});"
        self._goto = _normal(goto, self._values).rstrip("'/")
        self._groups = _groups(history, self._values)
        self._line = line
        self._codes = {
            id(check): _normal(line(check, self._values), self._values)
            for group in self._groups for check in group.checks
        }
        vanished = set(self._codes.values())
        ordinary = [
            _last(entry["ts_playwright_code"], self._values) for entry in history if not entry.get("vanished")
        ]
        # Copies of the same line the script may also hold, because the trace has an ordinary check like it.
        self._ordinary = {code: ordinary.count(code) for code in vanished}
        selectors = {self._selector(check["selector"]) for group in self._groups for check in group.checks}
        # A selector only vanished checks use: any check of it elsewhere looks for a message that has gone.
        self._only_vanished = {
            selector for selector in selectors
            if not any(code.startswith("awaitexpect(") and selector in code for code in ordinary)
        }

    def __bool__(self) -> bool:
        return bool(self._groups)

    def _selector(self, selector: str) -> str:
        return "page.locator('" + self._values.compared(selector).replace('"', "'") + "')"

    def _action_index(self, statements: list[_Statement], group: _Group) -> Optional[int]:
        if group.action is None:
            found = [
                index for index, statement in enumerate(statements)
                if statement.code.startswith(self._goto)
                and re.match(r"/?(?:'|\)|,)", statement.code[len(self._goto):])
            ]
        else:
            code = _last(group.action["ts_playwright_code"], self._values)
            found = [index for index, statement in enumerate(statements) if statement.code == code]
        return found[group.occurrence - 1] if len(found) == group.total else None

    def _after(self, statements: list[_Statement], index: int) -> list[int]:
        """The vanished checks that follow an action, with only log lines between."""
        codes = set(self._codes.values())
        found = []
        for position in range(index + 1, len(statements)):
            code = statements[position].code
            if code in codes:
                found.append(position)
            elif not code.startswith("console.log("):
                break
        return found

    def _copies(self, statements: list[_Statement], placed: set[int], actions: dict[str, int]) -> list[int]:
        """Checks of a vanished message anywhere else in the script."""
        named = {
            match.group(1): match.group(2) for statement in statements
            if (match := re.match(r"(?:const|let) (\w+)=(page\.locator\('.*'\))$", statement.code))
            and match.group(2) in self._only_vanished
        }
        targets = [f"awaitexpect({text}" for text in [*self._only_vanished, *named]]
        copies: list[int] = []
        spare: dict[str, list[int]] = {}
        for index, statement in enumerate(statements):
            if index in placed:
                continue
            if any(
                statement.code.startswith(target) and statement.code[len(target):len(target) + 1] in (")", ",")
                for target in targets
            ) and _POSITIVE.search(statement.code):
                copies.append(index)
            elif self._ordinary.get(statement.code, None) is not None:
                spare.setdefault(statement.code, []).append(index)
        for code, indices in spare.items():
            # The one that strayed is after its action; an ordinary check before it stays.
            indices.sort(key=lambda index: (index < actions.get(code, 0), index))
            copies += indices[:max(0, len(indices) - self._ordinary[code])]
        return sorted(copies)

    def _review(self, script: str):
        """The statements, each group's action and wrongly placed state, and the copies elsewhere."""
        statements = _statements(script, self._values)
        rows, placed, actions = [], set(), {}
        for group in self._groups:
            index = self._action_index(statements, group)
            after = self._after(statements, index) if index is not None else []
            wanted = [self._codes[id(check)] for check in group.checks]
            right = index is not None and [statements[position].code for position in after] == wanted
            rows.append((group, index, right, after))
            placed.update(after)
            for code in wanted if index is not None else []:
                actions[code] = min(index, actions.get(code, index))
        return statements, rows, self._copies(statements, placed, actions)

    def problems(self, script: str) -> list[str]:
        """What to tell the LLM: each check that is not directly after its action."""
        _, rows, copies = self._review(script)
        found = []
        for group, _, right, _ in rows:
            if right and not copies:
                continue
            action = group.action["ts_playwright_code"] if group.action else self._goto_text
            checks = " then ".join(f"`{self._line(check, self._values)}`" for check in group.checks)
            found.append(f"{checks} must come once, directly after `{action}`")
        return found

    def place(self, script: str) -> Optional[str]:
        """The script with each recorded check directly after its action, every other line unchanged.
        None when an action's line is not found."""
        statements, rows, copies = self._review(script)
        edits: list[tuple[int, int, str]] = []
        for group, index, right, after in rows:
            if index is None:
                return None
            if right:
                continue
            for position in after:
                edits.append((*_whole_line(script, statements[position]), ""))
            at, text = _insertion(script, statements[index], [self._line(check, self._values) for check in group.checks])
            edits.append((at, at, text))
        for position in copies:
            edits.append((*_whole_line(script, statements[position]), ""))
        # From the end, so earlier places stay right. At one place, the removal goes first.
        for start, end, text in sorted(set(edits), key=lambda edit: (edit[0], edit[1]), reverse=True):
            script = script[:start] + text + script[end:]
        return None if self.problems(script) else script


def _whole_line(script: str, statement: _Statement) -> tuple[int, int]:
    """The statement's range, with its line when nothing else is on it."""
    line_start = script.rfind("\n", 0, statement.start) + 1
    line_end = script.find("\n", statement.end)
    line_end = len(script) if line_end < 0 else line_end + 1
    alone = not script[line_start:statement.start].strip() and not script[statement.end:line_end].strip()
    return (line_start, line_end) if alone else (statement.start, statement.end)


def _insertion(script: str, action: _Statement, lines: list[str]) -> tuple[int, str]:
    """Where the lines go after the action, and their text with its indent."""
    line_start = script.rfind("\n", 0, action.start) + 1
    indent = re.match(r"[ \t]*", script[line_start:]).group()
    line_end = script.find("\n", action.end)
    rest = script[action.end:line_end if line_end >= 0 else len(script)].strip()
    if line_end >= 0 and (not rest or rest.startswith("//")):
        return line_end + 1, "".join(f"{indent}{line}\n" for line in lines)
    return action.end, "".join(f"\n{indent}{line}" for line in lines) + (f"\n{indent}" if rest else "")
