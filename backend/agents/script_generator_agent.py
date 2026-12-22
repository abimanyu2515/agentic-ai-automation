"""Live-browser test script generator agent.

Executes an approved test case's steps against the project's target URL in
a headless Python Playwright browser, verifies every locator on the live
DOM, and synthesizes a TypeScript @playwright/test (.spec.ts) script that
uses only the verified selectors. The model picks an element by its reference
(`e12`) and this code writes the locator, so the model can't invent one
(spec 0025).

generate_data_driven_template records the same way with one dataset's
values, then writes a template with data markers that PlaywrightAgent runs
once per dataset.

LLM calls go through LLMService; pass ``llm`` to use a test double.
"""

import asyncio
import json
import logging
import os
import re
import time
from collections import Counter
from contextlib import AsyncExitStack
from typing import Any, Awaitable, Callable, Dict, List, Literal, Optional, Sequence, Union

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Page, async_playwright
from playwright.async_api import TimeoutError as PlaywrightTimeoutError
from pydantic import BaseModel, Field

from backend.services.agent_activity import record_activity, script_size
from backend.services.ai_provenance import note_prompt
from backend.services.llm import DEFAULT_LLM_TIMEOUT, LLMService, LLMServiceError
from backend.services.message_watcher import MessageWatcher, Sighting, now_ms
from backend.services.object_repository_script import use_object_keys
from backend.services.browser_egress_proxy import GUARD_UNAVAILABLE, NetworkGuardUnavailable, guarded_browser
from backend.services.browser_request_policy import CONTEXT_OPTIONS, RequestPolicy, is_web_url
from backend.services.page_extractor import (
    PageElement, PageState, extract_page, extraction_settings, frame_problem, locate, locator_code,
    ts_string as _ts_string,
)
from backend.services.vanished_checks import ScriptValues, VanishedChecks

logger = logging.getLogger(__name__)

# Each step call carries page context, so slow and reasoning models need more
# than LLMService's 30s default.
STEP_LLM_TIMEOUT = 120
MAX_STEP_ATTEMPTS = 6
ACTION_TIMEOUT_MS = 5000
# A message that takes longer than this to appear gets a longer wait in the script,
# because `expect` gives up after 5 seconds.
_LATE_MESSAGE_MS = 3000
_LATE_MESSAGE_TIMEOUT_MS = 15000

# Prompts noted with the script they produce (spec 0017). Only their fixed text is
# hashed; the trace and page state change on every call.
_SYSTEM_PROMPT = "You are a senior QA automation engineer who writes TypeScript @playwright/test scripts."
_STEP_RULES = """Rules:
1. If Current Step (including its expected verification) is completely satisfied on the page, return action="done" (element_ref may be omitted). An action listed in Recent Verified Actions has already worked; do not repeat it.
2. Otherwise, return the NEXT single atomic action. Name its element with `element_ref`, a ref from Page Elements such as "e12". Never write a selector.
3. Page Elements lists the elements most related to the step first. When the element you need is not listed and more are not shown, return action="show_more" to add the next group. It uses one of your attempts.
4. For multi-box PIN/OTP inputs (e.g., 5 separate inputs with maxlength="1"), fill each box sequentially.
5. For a check, use assert_visible, or assert_text with `value` set to text the element shows. Prefer the element that shows the result itself, such as a message or heading.
5a. Elements with "gone":true are messages that were shown after the last action and have disappeared. When the step expects such a message, check it with assert_visible or assert_text on its ref. They can only be checked, never clicked or filled.
5b. An element with "read_only":true or "prefilled":true shows text the app wrote; check it with assert_text and its whole `value`. A "prefilled" field can still be filled; once filled, it is listed without a value.
"""

# This agent's name in the "What the agents are doing" panel. Its steps give step
# numbers and action kinds only: step text and fill values can hold test data.
ACTIVITY_NAME = "Script Recorder"

# The LLM only ever sees these placeholders; real credentials are swapped in
# at fill time and never enter a prompt, the trace, or the generated script.
USERNAME_PLACEHOLDER = "{{TARGET_USERNAME}}"
PASSWORD_PLACEHOLDER = "{{TARGET_PASSWORD}}"

# Words that mark a step as a check of the page rather than an action on it.
_VERIFY_WORDS = re.compile(
    r"\b(verify|verifies|verified|validate|confirm|check|assert|ensure|should|expected)\b",
    re.IGNORECASE,
)
_ASSERT_ACTIONS = ("assert_visible", "assert_text")

# Sent back when a verification step reports done without checking the page.
_VERIFY_FEEDBACK = (
    "This step verifies a result, but no assertion was recorded for it. Before "
    "returning done, record an assert_visible or assert_text action on the CURRENT "
    "page (see Current URL) that proves the expected result, using an element from "
    "Page Elements. Do not assert a "
    "control used on an earlier page, such as a login field after logging in."
)


_MISPLACED_FEEDBACK = (
    "These messages show for a few seconds only, so their check must run straight after the action that shows them: "
)

# Each trace entry's url is the page it ran on, so assertions can stay on that page.
_ASSERTION_PAGE_RULE = (
    "Take every assertion from the trace: an assert_visible or assert_text entry's "
    "selector, or an entry's url for `toHaveURL`. Each trace entry's url is the page "
    "it ran on. Never assert that a control filled or clicked on an earlier page is "
    "still visible after the page changed (for example a login field after logging "
    "in); that check fails whenever the step succeeds. When the trace has no "
    "assertion for the final page, assert its url with `toHaveURL`."
)


def _step_text(raw_step: Union[str, Dict[str, Any]]) -> str:
    if isinstance(raw_step, str):
        return raw_step
    action_txt = raw_step.get("action") or raw_step.get("step") or ""
    data_txt = raw_step.get("test_data") or raw_step.get("testData") or "N/A"
    exp_txt = raw_step.get("expected_result") or raw_step.get("expectedResult") or "N/A"
    return f"Action: {action_txt} | Test Data: {data_txt} | Expected: {exp_txt}"


def _is_verification_step(raw_step: Union[str, Dict[str, Any]]) -> bool:
    """True when the step asks to check the page, so it needs a recorded assertion."""
    if isinstance(raw_step, str):
        return bool(_VERIFY_WORDS.search(raw_step))
    expected = str(raw_step.get("expected_result") or raw_step.get("expectedResult") or "")
    if expected.strip() and expected.strip().upper() != "N/A":
        return True
    action = str(raw_step.get("action") or raw_step.get("step") or "")
    return bool(_VERIFY_WORDS.search(action))


class AgentDecision(BaseModel):
    action: Literal[
        "click",
        "fill",
        "select_option",
        "press",
        "assert_visible",
        "assert_text",
        "show_more",
        "done",
    ]
    element_ref: Optional[str] = Field(
        default=None,
        description='The ref of an element in Page Elements, such as "e12"; omit for done and show_more',
    )
    value: Optional[str] = Field(
        default=None,
        description="Text to fill, option value to select, key to press, or expected text",
    )
    reasoning: str = ""


# What a clicked or selected element shows and carries. A styled choice is often
# an empty label around a hidden input, so its value attribute, not its text, is
# what ties it to a test data value when the trace becomes a template.
_ELEMENT_FACTS_JS = """el => {
  const own = ['INPUT', 'SELECT', 'TEXTAREA'].includes(el.tagName) ? el : null;
  const control = own || el.querySelector('input, select, textarea');
  const facts = { text: (el.innerText || '').trim().replace(/\\s+/g, ' ').slice(0, 80) };
  if (control) {
    const type = (control.getAttribute('type') || '').toLowerCase();
    for (const name of ['id', 'name', 'type', 'value']) {
      if (name === 'value' && type === 'password') continue;
      const value = control.getAttribute(name);
      if (value) facts['control_' + name] = value.slice(0, 80);
    }
  }
  return facts;
}"""


async def _element_facts(page: Page, selector: Optional[str], frame: Sequence[str] = ()) -> Dict[str, str]:
    if not selector:
        return {}
    try:
        facts = await locate(page, selector, frame).evaluate(_ELEMENT_FACTS_JS, timeout=2000)
    except Exception:
        return {}
    return {key: value for key, value in (facts or {}).items() if value}


def _missing_trace_clicks(
    script: str, history: List[Dict[str, Any]], sample_data: Dict[str, str]
) -> List[str]:
    """Verified clicks the template dropped, such as a menu link before a form.

    A click whose selector names a recorded data value (a chosen item) is
    expected to be rewritten with a marker, so it is not required verbatim.
    """
    def normal(text: str) -> str:
        return text.replace("\\", "").replace('"', "'")

    normalized = normal(script)
    values = [str(value).casefold() for value in sample_data.values() if len(str(value)) >= 3]
    missing = []
    for entry in history:
        selector = entry.get("selector")
        if entry.get("action") != "click" or not selector:
            continue
        if any(value in selector.casefold() for value in values):
            continue
        if normal(selector) not in normalized and selector not in missing:
            missing.append(selector)
    return missing


# page.locator('...') or page.getByText('...') in a finished script, with its first string.
_SCRIPT_LOCATOR = re.compile(
    r"""\bpage\s*\.\s*(locator|frameLocator|getBy\w+)\(\s*(?:'((?:[^'\\\n]|\\.)*)'|"((?:[^"\\\n]|\\.)*)"|`((?:[^`\\]|\\.)*)`)?"""
)


_SCRIPT_FRAME_CHAIN = re.compile(
    r"""\bpage((?:\s*\.\s*frameLocator\(\s*'(?:[^'\\\n]|\\.)*'\s*\))+)\s*\.\s*locator\(\s*'((?:[^'\\\n]|\\.)*)'\s*\)"""
)
_SCRIPT_FRAME_STEP = re.compile(r"""frameLocator\(\s*'((?:[^'\\\n]|\\.)*)'\s*\)""")


def _invented_locators(script: str, history: List[Dict[str, Any]]) -> List[str]:
    """Locators in the script that the recording never proved (spec 0025, AC-2).

    A framed element is proven only as its whole recorded chain, every iframe
    selector and then the element's own.
    """
    def normal(text: str) -> str:
        return text.replace("\\", "").replace('"', "'")

    proven = {normal(entry["selector"]) for entry in history if entry.get("selector") and not entry.get("frame")}
    proven_chains = {
        (tuple(normal(step) for step in entry["frame"]), normal(entry["selector"]))
        for entry in history if entry.get("selector") and entry.get("frame")
    }
    chains = {
        match.start(): (tuple(normal(step) for step in _SCRIPT_FRAME_STEP.findall(match.group(1))), normal(match.group(2)))
        for match in _SCRIPT_FRAME_CHAIN.finditer(script)
    }
    found = []
    for match in _SCRIPT_LOCATOR.finditer(script):
        selector = next((group for group in match.groups()[1:] if group is not None), "")
        if match.group(1) == "locator" and normal(selector) in proven:
            continue
        if match.group(1) == "frameLocator" and chains.get(match.start()) in proven_chains:
            continue
        call = f"{match.group(1)}({selector})"
        if call not in found:
            found.append(call)
    return found


def _script_from_trace(target_url: str, test_title: str, history: List[Dict[str, Any]]) -> str:
    """The recording written out as it ran, for when the LLM will not keep to its locators."""
    lines = [
        "import { test, expect } from '@playwright/test';", "",
        f"test({_ts_string(test_title)}, async ({{ page }}) => {{",
        f"  await page.goto({_ts_string(target_url)});",
    ]
    step = None
    for entry in history:
        if entry["step_number"] != step:
            step = entry["step_number"]
            goal = " ".join(str(entry["step_goal"]).split())
            lines += ["", f"  // --- Step {step}: {goal} ---"]
        lines.append(f"  {entry['ts_playwright_code']}")
    if not any(entry["action"] in _ASSERT_ACTIONS for entry in history):
        url = history[-1]["url"] if history else target_url
        lines += ["", f"  await expect(page).toHaveURL({_ts_string(url)});"]
    return "\n".join([*lines, "});"])


def _fail_unproven_steps(script: str, unproven: List[str]) -> str:
    """Make the test fail for steps the recording could not do or check.

    Without this the script would leave them out and pass, so a run would
    report a result nobody checked.
    """
    end = script.rfind("});")
    if not unproven or end < 0:
        return script
    message = "Could not be recorded on the live page: " + "; ".join(unproven)
    return f"{script[:end].rstrip()}\n\n  throw new Error({_ts_string(message)});\n{script[end:]}"


class _ElementList:
    """The elements the model may pick from now (spec 0025).

    References are numbered through the whole recording and never reused, so a
    reference from an earlier list can't quietly mean another element.
    """

    def __init__(self) -> None:
        self.elements: Dict[str, PageElement] = {}
        # Messages that have disappeared, by their reference in `elements`.
        self.gone: Dict[str, Sighting] = {}
        self.state = PageState()
        self._next_ref = 1
        self._issued: set = set()
        self._left_out = 0
        # (frame, selector) of every field filled or typed into, for the whole recording, so a
        # field built again as a new element is still never listed as prefilled (AC-29).
        self.typed: set = set()

    async def read(self, page: Page, focus_text: str, watcher: MessageWatcher, more: bool = False) -> None:
        """Read the page again, or with `more` add the next group to the current list."""
        state = await extract_page(
            page, focus_text, offset=self.state.next_offset if more else 0, first_ref=self._next_ref, settle=not more,
            typed=self.typed,
        )
        if more:
            state.outline = self.state.outline
            self._left_out += state.without_unique_selector
        else:
            self.elements = {}
            self.gone = {}
            self._left_out = state.without_unique_selector
        self.state = state
        for element in state.elements:
            self.elements[element.ref] = element
            self._issued.add(element.ref)
        self._next_ref += len(state.elements)
        # Asked after the page settled, so a message that went meanwhile is offered.
        await watcher.refresh()
        listed = {sighting.key for sighting in self.gone.values()}
        for sighting in watcher.offered(focus_text):
            if sighting.key in listed:
                continue
            ref = f"e{self._next_ref}"
            self._next_ref += 1
            self._issued.add(ref)
            self.gone[ref] = sighting
            self.elements[ref] = PageElement(
                ref=ref, role="message", name=sighting.text, selector=sighting.selector,
                fragile=sighting.fragile, gone=True,
            )

    def pick(self, ref: Optional[str]) -> PageElement:
        ref = (ref or "").strip()
        if not ref:
            raise ValueError("This action needs an element_ref from Page Elements")
        if ref in self.elements:
            return self.elements[ref]
        if ref in self._issued:
            raise ValueError(f"{ref} is from an earlier list. Pick an element from the current Page Elements")
        raise ValueError(f"{ref} is not in Page Elements")

    def prompt(self) -> str:
        notes = []
        if self.state.frames_left_out:
            notes.append(
                f"{self.state.frames_left_out} frame(s) were not read: they come from another site, or nothing "
                "identifies them uniquely."
            )
        if self.state.not_shown:
            notes.append(f'{self.state.not_shown} more element(s) are not shown; return action="show_more" to see the next group.')
        if self._left_out:
            notes.append(f"{self._left_out} element(s) were left out because nothing identifies them uniquely.")
        lines = [element.prompt_line() for element in self.elements.values() if not element.gone]
        gone = [element.prompt_line() for element in self.elements.values() if element.gone]
        if gone:
            gone = ["", "Messages that were shown and are now gone (they can be checked, not clicked):", *gone]
        return "\n".join([*lines, *notes, *gone])


def _ts_value(value: Optional[str]) -> str:
    """A value as TypeScript, with login placeholders read from the environment."""
    parts = re.split(f"({re.escape(USERNAME_PLACEHOLDER)}|{re.escape(PASSWORD_PLACEHOLDER)})", value or "")
    names = {USERNAME_PLACEHOLDER: "process.env.TARGET_USERNAME", PASSWORD_PLACEHOLDER: "process.env.TARGET_PASSWORD"}
    return " + ".join(names.get(part) or _ts_string(part) for part in parts if part) or "''"


def playwright_line(
    action: str, selector: str, value: Optional[str] = None, timeout_ms: Optional[int] = None,
    frame: Sequence[str] = (), typed: bool = False, read_only: bool = False,
) -> str:
    """The TypeScript line that does what `execute_live_playwright_action` did.

    `typed` and `read_only` come from the trace entry, as the live call ran it, and
    are never worked out again here, so the saved line always does what was proven
    (AC-27, AC-30).
    """
    locator = locator_code(selector, frame)
    options = f"{{ timeout: {timeout_ms} }}" if timeout_ms else ""
    if action == "assert_visible":
        return f"await expect({locator}).toBeVisible({options});"
    if action == "assert_text" and read_only:
        # An exact match, like the live check (AC-30).
        return f"await expect({locator}).toHaveValue({_ts_string(value or '')});"
    if action == "assert_text":
        return f"await expect({locator}).toContainText({_ts_value(value)}{', ' + options if options else ''});"
    if action == "click":
        return f"await {locator}.click();"
    if action == "fill" and typed:
        # One action on one line: the order check finds it by its last statement (AC-28).
        return f"await {locator}.clear(); await {locator}.pressSequentially({_ts_value(value)});"
    method, default = {"fill": ("fill", ""), "select_option": ("selectOption", ""), "press": ("press", "Enter")}[action]
    return f"await {locator}.{method}({_ts_value(value or default)});"


# Inputs the browser fills through its own picker. Key presses would not land in them as text.
_FILLED_TYPES = frozenset({"date", "time", "datetime-local", "month", "week", "color", "range"})


def types_key_by_key(element: PageElement, value: str, max_chars: Optional[int] = None) -> bool:
    """Whether a fill types the value one key at a time, as a person does (AC-27).

    `value` is the value after credential placeholders are resolved. A value longer
    than `page_extraction.type_max_chars` is filled at once; 0 fills every value.
    """
    if max_chars is None:
        max_chars = extraction_settings().type_max_chars
    return element.type.lower() not in _FILLED_TYPES and 0 < max_chars and len(value) <= max_chars


async def _field_text(locator) -> str:
    """What a field holds now: its value, or the text of an editable region."""
    try:
        return await locator.input_value(timeout=ACTION_TIMEOUT_MS)
    except Exception:
        return await locator.inner_text(timeout=ACTION_TIMEOUT_MS)


def _resolve_credential_placeholders(
    value: Optional[str], username: Optional[str], password: Optional[str]
) -> Optional[str]:
    if not value:
        return value
    if username:
        value = value.replace(USERNAME_PLACEHOLDER, username)
    if password:
        value = value.replace(PASSWORD_PLACEHOLDER, password)
    return value


async def _expect_text(locator, expected: str, label: str) -> None:
    """The check `toContainText` makes: text content, with spaces collapsed, until it matches."""
    wanted = " ".join(expected.split())
    deadline = time.monotonic() + ACTION_TIMEOUT_MS / 1000
    while True:
        actual = " ".join((await locator.text_content(timeout=ACTION_TIMEOUT_MS) or "").split())
        if wanted in actual:
            return
        if time.monotonic() >= deadline:
            raise AssertionError(f'Expected {label} to contain "{wanted}", but got "{actual[:200]}"')
        await asyncio.sleep(0.2)


# Puts a field the recorder fills into the page's own typed marks, which the extractor reads.
_MARK_TYPED_JS = """el => {
  const view = el.ownerDocument.defaultView;
  (view.__agenticTyped = view.__agenticTyped || new WeakSet()).add(el);
}"""
# Whether a field still holds the value its page arrived with, and was not typed into.
_FIELD_STATE_JS = """el => {
  const marks = el.ownerDocument.defaultView.__agenticTyped;
  return { unchanged: el.value === el.defaultValue, typed: Boolean(marks && marks.has(el)) };
}"""


def _typed_key(element: PageElement) -> tuple:
    return (tuple(element.frame), element.selector)


async def _expect_value(locator, expected: str, element: PageElement, typed_marks: Optional[set] = None) -> None:
    """The check `toHaveValue` with a string makes: the whole value, exactly, until it matches (AC-30).

    The field shows text the app wrote, which the model may already see. A prefilled field
    is checked to be unchanged since its page loaded, at the start and when the wait ends,
    because a changed value may be typed text: then no value is given.
    """
    changed = f"{element.ref} changed since the page loaded"

    async def unchanged() -> bool:
        if element.read_only:
            return True
        if _typed_key(element) in (typed_marks or ()):
            return False
        state = await locator.evaluate(_FIELD_STATE_JS, timeout=ACTION_TIMEOUT_MS)
        return bool(state["unchanged"]) and not state["typed"]

    if not await unchanged():
        raise AssertionError(changed)
    deadline = time.monotonic() + ACTION_TIMEOUT_MS / 1000
    while True:
        actual = await locator.input_value(timeout=ACTION_TIMEOUT_MS)
        if actual == expected:
            return
        if time.monotonic() >= deadline:
            break
        await asyncio.sleep(0.2)
    # Resolved again through its locator, so the reason describes the field as it is now.
    if not await unchanged():
        raise AssertionError(changed)
    actual = await locator.input_value(timeout=ACTION_TIMEOUT_MS)
    raise AssertionError(f"{element.ref} holds {json.dumps(actual[:200], ensure_ascii=False)}")


async def execute_live_playwright_action(
    page: Page, action: str, element: PageElement, value: Optional[str] = None,
    on_sent: Optional[Callable[[], None]] = None, typed_marks: Optional[set] = None,
) -> bool:
    """Runs the decided action on the live page, only when its element is still the only match.

    Calls on_sent once that is checked, just before the page gets the action.
    A fill adds its field to `typed_marks` and to the page's own marks first,
    so the field is never listed as prefilled again (AC-29).
    Returns True when a fill typed its value key by key, so the recorder writes
    the same method in the saved line. The choice is made here only (AC-27).
    """
    # Refused before anything runs or is read (AC-29, AC-30).
    if action == "fill" and element.read_only:
        raise ValueError(f"{element.ref} is read only; it can be checked, not filled")
    if action == "assert_text" and element.field and not element.shows_value:
        raise ValueError(f"{element.ref} is an editable field; check a message or a read only field instead")
    problem = await frame_problem(page, element.frame)
    if problem:
        raise ValueError(f"{element.ref}: {problem}")
    locator = locate(page, element.selector, element.frame)
    count = await locator.count()
    if count != 1:
        raise ValueError(f"{element.ref} now matches {count} elements")
    if action == "fill":
        if typed_marks is not None:
            typed_marks.add(_typed_key(element))
        try:
            await locator.evaluate(_MARK_TYPED_JS, timeout=ACTION_TIMEOUT_MS)
        except PlaywrightError:
            pass  # the (frame, selector) mark above still covers it
    if on_sent is not None:
        on_sent()

    if action == "click":
        await locator.click(timeout=ACTION_TIMEOUT_MS)
    elif action == "fill":
        text = value or ""
        if not types_key_by_key(element, text):
            await locator.fill(text, timeout=ACTION_TIMEOUT_MS)
            return False
        # Sites that check a field on each key press only see a value that is typed (AC-27).
        # A clear that works and typing that fails is one failed attempt; the page is not reset.
        await locator.clear(timeout=ACTION_TIMEOUT_MS)
        await locator.press_sequentially(text, timeout=ACTION_TIMEOUT_MS)
        if text and not await _field_text(locator):
            raise ValueError(f"{element.ref} took none of the typed text")
        return True
    elif action == "select_option":
        await locator.select_option(value or "", timeout=ACTION_TIMEOUT_MS)
    elif action == "press":
        await locator.press(value or "Enter", timeout=ACTION_TIMEOUT_MS)
    elif action == "assert_visible":
        await locator.wait_for(state="visible", timeout=ACTION_TIMEOUT_MS)
    elif action == "assert_text":
        await locator.wait_for(state="visible", timeout=ACTION_TIMEOUT_MS)
        if not (value or "").strip():
            raise ValueError("assert_text needs the expected text in value")
        if element.shows_value:
            await _expect_value(locator, value, element, typed_marks)
        else:
            await _expect_text(locator, value, element.ref)
    else:
        raise ValueError(f"Unsupported action: {action}")
    return False


async def _wait_for_next_page(page: Page) -> None:
    """Wait for a page that an action started loading, for at most the settle timeout.
    The page read after the action waits for it to settle, so a timeout here is not an error."""
    try:
        await page.wait_for_event("domcontentloaded", timeout=extraction_settings().settle_timeout_ms)
    except PlaywrightError:
        pass


def _prove_gone(ref: str, action: str, value: Optional[str], sighting: Sighting, min_visible_ms: int) -> None:
    """Check a message that has disappeared against what it showed; raises with the reason when it fails."""
    if sighting.shown_ms < min_visible_ms:
        raise ValueError(
            f"{ref} was shown for only {sighting.shown_ms / 1000:.1f} s and has gone; that is too brief to check"
        )
    if not sighting.selector:
        raise ValueError(f"{ref} has gone, and nothing identified it uniquely while it was shown")
    if action == "assert_text":
        wanted = " ".join((value or "").split())
        if not wanted:
            raise ValueError("assert_text needs the expected text in value")
        if wanted not in sighting.text:
            raise AssertionError(f'Expected {ref} to contain "{wanted}", but it showed "{sighting.text[:200]}"')


async def _run_check(
    page: Page, action: str, element: PageElement, value: Optional[str],
    gone: Optional[Sighting], watcher: MessageWatcher, typed_marks: Optional[set] = None,
) -> Optional[Sighting]:
    """Run a check. Returns the sighting that proved it when its message has gone, else None.

    `gone` is set when the model picked a message listed as gone. A message that
    disappears between the list and the check is proven the same way.
    """
    if gone is None and (element.frame or element.field):
        # The watcher follows the main page only, and messages and text, never fields. So a framed
        # element or a field (a read only one included) is checked live, before the vanished path.
        await execute_live_playwright_action(page, action, element, value, typed_marks=typed_marks)
        return None
    if gone is None:
        seen = watcher.find(element.selector, element.text)
        if seen is None or not seen.gone or await page.locator(element.selector).count() == 1:
            try:
                await execute_live_playwright_action(page, action, element, value)
                return None
            except Exception:
                await watcher.refresh()
                seen = watcher.find(element.selector, element.text)
                if seen is None or not seen.gone:
                    raise
        gone = seen
    _prove_gone(element.ref, action, value, gone, watcher.min_visible_ms)
    return gone


class _Trace:
    """The verified actions, in the order the script runs them.

    A check of a message that disappears goes directly after the action that
    showed it, whichever step asked for it, because the script can only see
    the message there (spec 0025, AC-24).
    """

    def __init__(self, first_step: str, watcher: MessageWatcher, selector_keys: Optional["_SelectorKeys"]) -> None:
        self.entries: List[Dict[str, Any]] = []
        self._first_step = first_step
        self._watcher = watcher
        self._selector_keys = selector_keys
        self._last_action: Optional[Dict[str, Any]] = None  # None is the first page load
        # Checks that passed while their message was showing, with that message.
        self._showing: List[tuple] = []

    def add_action(self, entry: Dict[str, Any], ended: List[tuple]) -> None:
        """A click, fill, select, or key press. `ended` is what ended_checks gave just before it ran."""
        self.move_ended(ended)
        self._showing = []
        self.entries.append(entry)
        self._last_action = entry

    def add_check(self, entry: Dict[str, Any], sighting: Optional[Sighting]) -> None:
        self.entries.append(entry)
        if sighting is not None:
            self._showing.append((entry, sighting))

    def ended_checks(self) -> List[tuple]:
        return [(entry, sighting) for entry, sighting in self._showing if sighting.gone]

    def move_ended(self, ended: List[tuple]) -> None:
        """Their message went before the next action, so from now on they are vanished checks."""
        for entry, sighting in ended:
            self.entries = [other for other in self.entries if other is not entry]
            self.add_vanished(entry, sighting)

    def add_vanished(self, entry: Dict[str, Any], sighting: Sighting) -> None:
        action = self._last_action
        timeout_ms = (
            _LATE_MESSAGE_TIMEOUT_MS if self._watcher.after_action_ms(sighting) > _LATE_MESSAGE_MS else None
        )
        entry = {
            **entry,
            "step_number": action["step_number"] if action else 1,
            "step_goal": action["step_goal"] if action else self._first_step,
            "ts_playwright_code": playwright_line(entry["action"], entry["selector"], entry["value"], timeout_ms),
            "vanished": True,
            "checked_in_step": entry["step_number"],
            "message_started_at": round(sighting.start),
        }
        if timeout_ms:
            entry["timeout_ms"] = timeout_ms
        # The element is no longer there to match, so its line keeps the recorded selector.
        if self._selector_keys is not None:
            self._selector_keys.drop(entry["selector"])
        index = next((i + 1 for i, other in enumerate(self.entries) if other is action), 0)
        while index < len(self.entries) and self.entries[index].get("vanished"):
            other = self.entries[index]
            if other["ts_playwright_code"] == entry["ts_playwright_code"]:
                return  # a later step checks the same message again; one line proves both
            if other["message_started_at"] > entry["message_started_at"]:
                break
            index += 1
        self.entries.insert(index, entry)


def _vanished_line(entry: Dict[str, Any], values: ScriptValues) -> str:
    """A vanished check's line, with a template's markers in place of recorded values."""
    value = values.written(entry["value"]) if entry.get("value") else entry.get("value")
    return playwright_line(entry["action"], values.written(entry["selector"]), value, entry.get("timeout_ms"))


def _vanished_script_rule(number: int, history: List[Dict[str, Any]], goto: str, values: str = "") -> str:
    if not any(entry.get("vanished") for entry in history):
        return ""
    return (
        f"{number}. A trace entry with `\"vanished\": true` checks a message that shows for a few seconds only. Copy its "
        f"`ts_playwright_code` exactly{values}, once, directly after the action before it in the trace (or after "
        f"`{goto}` when it comes first), even when its `checked_in_step` is a later step. Only comments, `console.log` "
        "lines, and other vanished entries, in trace order, may stand between the action and the check."
    )


def _credentials_script_rule(
    number: int, has_credentials: bool, marked_fields: bool = False
) -> str:
    if not has_credentials:
        return ""
    rule = (
        f"{number}. Write {USERNAME_PLACEHOLDER} as process.env.TARGET_USERNAME and "
        f"{PASSWORD_PLACEHOLDER} as process.env.TARGET_PASSWORD, with no fallback values."
    )
    if marked_fields:
        # The marker's dataset value already resolves to the vault credential.
        rule += (
            " Where a test data field above recorded one of these placeholders, "
            "use that field's marker instead."
        )
    return rule


async def _option_labels(page: Page, selector: Optional[str], frame: Sequence[str] = ()) -> List[str]:
    """A dropdown's option labels, then their values (selectOption accepts
    either), without repeats; [] when they cannot be read."""
    if not selector:
        return []
    try:
        pairs = await locate(page, selector, frame).evaluate(
            "el => Array.from(el.options || []).map(o => [o.label || o.text, o.value])"
        )
    except Exception:
        return []
    texts = [str(pair[0]) for pair in pairs] + [str(pair[1]) for pair in pairs]
    return list(dict.fromkeys(text.strip() for text in texts if text and text.strip()))


# Given the live page and a recorded selector, the object repository key of
# the element that selector finds, or None (see ObjectKeyResolver). On a miss
# the resolver may first save the page's elements to the repository and match again.
ObjectResolver = Callable[[Page, Optional[str]], Awaitable[Optional[str]]]


class _SelectorKeys:
    """Recorded selectors matched to object repository keys.

    A selector matched to two different keys (the same selector on two
    pages) is ambiguous and keeps its raw form in the script.
    """

    def __init__(self) -> None:
        self.keys: Dict[str, str] = {}
        self.ambiguous: set = set()

    def add(self, selector: str, key: str) -> None:
        if selector in self.ambiguous:
            return
        if self.keys.get(selector, key) != key:
            self.keys.pop(selector)
            self.ambiguous.add(selector)
            return
        self.keys[selector] = key

    def drop(self, selector: str) -> None:
        """Keep this selector raw in the script."""
        self.keys.pop(selector, None)
        self.ambiguous.add(selector)

    def apply(self, script: str) -> str:
        if not self.keys:
            return script
        logger.info("ScriptGeneratorAgent mapped selectors to object repository keys: count=%s", len(self.keys))
        return use_object_keys(script, self.keys)


def _activity_label(test_title: str) -> str:
    """The test case title for the activity panel, without a template's markers."""
    return f'"{test_title.removeprefix("__TEST_DATA_ID__ [__TEST_TYPE__] ")}"'


def _report_script(
    label: str, kind: str, script: str, history: List[Dict[str, Any]], keys: _SelectorKeys, seconds: float
) -> None:
    record_activity(
        ACTIVITY_NAME,
        f"{label}: {kind} written from {len(history)} verified action(s): {script_size(script)} · "
        f"{len(keys.keys)} selector(s) matched to object repository keys · LLM {seconds:.1f} s",
        ai=True,
    )


def _clean_ts_code(text: Optional[str]) -> str:
    clean_ts_code = re.sub(
        r"^```(?:typescript|ts)?\n?|```$", "", (text or "").strip(), flags=re.IGNORECASE | re.MULTILINE
    ).strip()
    if not clean_ts_code:
        raise ValueError("ScriptGeneratorAgent produced an empty TypeScript script")
    return clean_ts_code


async def generate_accurate_test_script(
    target_url: str,
    steps: List[Union[str, Dict[str, Any]]],
    test_title: str = "Generated End-to-End Test",
    llm: Optional[LLMService] = None,
    username: Optional[str] = None,
    password: Optional[str] = None,
    object_resolver: Optional[ObjectResolver] = None,
    site_content: str = "",
) -> str:
    """
    Executes test steps against target_url in a live Python Playwright browser,
    verifies all selectors, and outputs a TypeScript @playwright/test (.spec.ts) script.

    username and password come from the project vault. The LLM sees only
    placeholders for them; they are substituted when a fill runs.

    With object_resolver, an acted-on element the object repository stores
    is written as `(await orx(page, '<key>'))` instead of its raw selector.

    site_content, from SiteContent.prompt_block, is untrusted page text shown to each
    step as context (spec 0025, AC-17). It never becomes a selector.
    """
    if not target_url:
        raise ValueError("target_url is required for live script generation")
    if not steps:
        raise ValueError("At least one test step is required for live script generation")

    llm = llm or LLMService(role="generation", agent="script_generator_agent")
    has_credentials = bool(username or password)
    logger.info(
        "ScriptGeneratorAgent started: target_url=%s steps=%s", target_url, len(steps)
    )
    selector_keys = _SelectorKeys()
    unproven: List[str] = []
    recorded_history = await _record_verified_trace(
        target_url, steps, test_title, llm, username, password, run_context=site_content,
        object_resolver=object_resolver, selector_keys=selector_keys, unproven=unproven,
    )

    # Final Phase: Synthesize the complete TypeScript @playwright/test (.spec.ts) file
    synthesis_prompt = f"""
Convert this live-verified Playwright execution trace into a clean, complete, production-ready TypeScript Playwright test script (`@playwright/test`).

Target URL: {target_url}
Test Title: {test_title}
Original Input Steps:
{json.dumps(steps, indent=2)}

Live Verified Execution Trace (Selectors proven on live DOM):
{json.dumps(recorded_history, indent=2)}

Strict Requirements:
1. Output MUST be written in TypeScript using `import {{ test, expect }} from '@playwright/test';`.
2. Use ONLY the verified selectors from `Live Verified Execution Trace`. Never invent or hallucinate selectors. Write each action with the call its `ts_playwright_code` uses: a value the trace typed keeps both `clear()` and `pressSequentially(...)`, never `fill`.
3. Group the code with clear step comments (`// --- Step 1: ... ---`).
4. Include proper Playwright Web-First Assertions (`await expect(...).toBeVisible()`, `await expect(...).toHaveText(...)`, `await expect(page).toHaveURL(...)`) for all verification steps, plus dynamic sorting/math checks if required by a step. {_ASSERTION_PAGE_RULE}
5. Return ONLY valid TypeScript code with no markdown fences or explanations.
{_credentials_script_rule(6, has_credentials)}
{_vanished_script_rule(7, recorded_history, "page.goto(...)")}
"""

    vanished = VanishedChecks(recorded_history, f"await page.goto({_ts_string(target_url)}", _vanished_line)
    started = time.perf_counter()
    note_prompt("script_generator_agent/system", _SYSTEM_PROMPT)
    feedback = ""
    for attempt in (1, 2):
        final_text = await asyncio.to_thread(
            llm.generate,
            system=_SYSTEM_PROMPT,
            user=synthesis_prompt + feedback,
            timeout=DEFAULT_LLM_TIMEOUT,
            temperature=1.0,
        )
        clean_ts_code = _clean_ts_code(final_text)
        invented = _invented_locators(clean_ts_code, recorded_history)
        misplaced = vanished.problems(clean_ts_code)
        if not invented and not misplaced:
            break
        found = " and ".join(filter(None, [
            f"used {len(invented)} locator(s) that were never checked on the page" if invented else "",
            "did not check a short message directly after its action" if misplaced else "",
        ]))
        record_activity(
            ACTIVITY_NAME,
            f"{_activity_label(test_title)}: script draft {attempt}/2 {found}"
            + (
                " · regenerating" if attempt == 1
                else " · the recorded actions are written out instead" if invented
                else " · the recorded check is put in place"
            ),
        )
        feedback = "\nREJECTED: your previous script has these problems."
        if invented:
            feedback += (
                "\nIt used locators that are not in the trace: "
                + ", ".join(invented[:10])
                + ". Use only `page.locator(...)` with a selector copied exactly from the trace, and only `toHaveURL` besides."
            )
        if misplaced:
            feedback += "\n" + _MISPLACED_FEEDBACK + "; ".join(misplaced[:10]) + "."
    else:
        placed = None if invented else vanished.place(clean_ts_code)
        clean_ts_code = placed or _script_from_trace(target_url, test_title, recorded_history)
    clean_ts_code = _fail_unproven_steps(selector_keys.apply(clean_ts_code), unproven)
    _report_script(
        _activity_label(test_title), "TypeScript test", clean_ts_code, recorded_history, selector_keys,
        time.perf_counter() - started,
    )

    logger.info(
        "ScriptGeneratorAgent completed: verified_actions=%s", len(recorded_history)
    )
    return clean_ts_code


async def generate_data_driven_template(
    target_url: str,
    steps: List[str],
    test_title: str,
    expected_result: str,
    sample_data: Dict[str, str],
    markers: Dict[str, str],
    preconditions: Optional[List[str]] = None,
    repair_feedback: Optional[str] = None,
    llm: Optional[LLMService] = None,
    username: Optional[str] = None,
    password: Optional[str] = None,
    field_notes: str = "",
    select_options: Optional[Dict[str, List[str]]] = None,
    object_resolver: Optional[ObjectResolver] = None,
    site_content: str = "",
) -> str:
    """
    Records one dataset's run on the live target app, then writes a reusable
    @playwright/test template from the verified trace.

    When select_options is given, it is filled with selector -> the option
    labels of every dropdown the recording picked from, so the caller can
    check other datasets' values against the real options.

    The steps run with sample_data's values. The template uses each field's
    marker (from markers) in place of its value, so PlaywrightAgent can run
    the one recorded test once per dataset. test_title must already contain
    the dataset id and type markers. field_notes, one line per marker, says
    how each field is used across all datasets (a list, a value to assert).
    """
    if not target_url:
        raise ValueError("target_url is required for live template recording")
    if not steps:
        raise ValueError("At least one test step is required for live template recording")

    llm = llm or LLMService(role="generation", agent="script_generator_agent")
    has_credentials = bool(username or password)
    run_steps = [
        *(f"Make sure this precondition holds: {item}" for item in preconditions or []),
        *steps,
        f"Verify the expected result: {expected_result}",
    ]
    run_context = (
        "Test Data for this run (type these exact values wherever a step enters data): "
        + json.dumps(sample_data, ensure_ascii=False)
    )
    if field_notes:
        run_context += (
            "\nA value joined with '; ' lists the exact items to use: act on each of "
            "them, even when a step names a different number. Values of fields named "
            "expected_... are what the page should show; check them, never type them."
        )
    if site_content:
        run_context += "\n" + site_content
    logger.info(
        "ScriptGeneratorAgent template recording started: target_url=%s steps=%s",
        target_url,
        len(run_steps),
    )
    selector_keys = _SelectorKeys()
    recorded_history = await _record_verified_trace(
        target_url, run_steps, test_title, llm, username, password, run_context,
        select_options=select_options,
        object_resolver=object_resolver, selector_keys=selector_keys,
    )

    field_lines = "\n".join(
        f"- {field}: recorded value {json.dumps(value, ensure_ascii=False)} "
        f"is replaced by '{markers[field]}'"
        for field, value in sample_data.items()
    )
    synthesis_prompt = f"""
Convert this live-verified Playwright execution trace into a reusable, data-driven TypeScript `@playwright/test` template. The platform runs the template once per dataset and swaps each marker for that dataset's value.

Target URL: {target_url}
Test Title (use verbatim, including its markers): {test_title}
Expected Result: {expected_result}
Steps:
{json.dumps(run_steps, indent=2, ensure_ascii=False)}

Recorded test data and the marker that replaces each value:
{field_lines}
{f"How each field is used across all datasets (other datasets hold other values and item counts):{chr(10)}{field_notes}{chr(10)}" if field_notes else ""}
Live Verified Execution Trace (selectors proven on the live DOM, recorded with the values above):
{json.dumps(recorded_history, indent=2, ensure_ascii=False)}

Strict Requirements:
1. Import with `import {{ test, expect }} from '@playwright/test';`, declare `const BASE_URL = process.env.TARGET_URL || {json.dumps(target_url)};` with exactly this URL, and start the test with `await page.goto(BASE_URL);`. Never replace it with a URL the trace reached later.
2. Write exactly ONE test(...) block, titled with the Test Title verbatim.
3. Use ONLY the verified selectors from the trace. Never invent or hallucinate selectors. Keep every trace action, in trace order, including navigation clicks before a form (such as a menu link): the trace started at BASE_URL, and the application can record a choice when a link is clicked, so skipping it changes the page.
4. Wherever the trace typed, selected, or checked a recorded test data value, use that field's marker as a string literal instead, in the call the trace used: for example `await page.locator('#x').clear(); await page.locator('#x').pressSequentially('__TEST_DATA_01__');` where its `ts_playwright_code` typed the value, or fill('__TEST_DATA_01__') where it filled it. Keep that call even when another dataset's value is longer. Every marker listed above must appear in the script. A marker may hold an empty string; still apply it.
5. When the trace typed a value one character per input box (such as a PIN or OTP), loop over the marker's characters and type character i into box i with the call the trace used, for example `const boxes = [<the verified box selectors in order>]; for (const [i, ch] of [...'__TEST_DATA_01__'].entries()) {{ await page.locator(boxes[i]).clear(); await page.locator(boxes[i]).pressSequentially(ch); }}`. When a field is a list joined with '; ', the trace acted on each recorded item; write one loop over the marker instead, for example `for (const item of '__TEST_DATA_03__'.split('; ')) {{ await page.locator(<verified repeated container>).filter({{ hasText: item }}).locator(<verified control>).click(); }}`, deriving the container and control from the trace's selectors so the loop works for any item. Never keep a selector that hard-codes one item's name.
5a. When a clicked choice stands for a test data value (a radio, checkbox, option card, or list item), build its selector from what the trace's `element` facts show carries that value: if `control_value` equals the recorded value, use the control's value attribute, for example `label:has(input[value='__TEST_DATA_04__'])`; use `hasText`/`:has-text()` with a marker only when the element's recorded `text` contains the recorded value. A control with empty `text` has no text to match, so never select it by text.
5b. In a multi-step form or wizard, after each click that moves to the next step, assert that the first control the next step uses is visible before acting on it, with a message naming both steps, for example `await expect(page.locator('<that control>'), 'The "<next step>" step did not show its controls after "<previous step>"; the application may have rejected data entered earlier').toBeVisible();`. Assert the exact locator the next action uses. When that action clicks a label for a radio or checkbox (for example `label:has(...)` or `label[for=...]`), assert that label: styled choices hide their native input, so `toBeVisible()` on the input itself never passes, however long it waits.
6. Assert the Expected Result with web-first assertions (`await expect(...).toBeVisible()`, `toHaveText(...)`, `await expect(page).toHaveURL(...)`), based on what the trace verified. Never branch on marker values. {_ASSERTION_PAGE_RULE}
7. Group the code with step comments (`// --- Step 1: ... ---`).
8. Return ONLY valid TypeScript code with no markdown fences or explanations.
{_credentials_script_rule(9, has_credentials, any(value in (USERNAME_PLACEHOLDER, PASSWORD_PLACEHOLDER) for value in sample_data.values()))}
{_vanished_script_rule(10, recorded_history, "await page.goto(BASE_URL);", " (with markers in place of recorded values)")}
{f"REPAIR FEEDBACK (fix these problems from the previous script): {repair_feedback[:2000]}" if repair_feedback else ""}
"""

    vanished = VanishedChecks(
        recorded_history, "await page.goto(BASE_URL", _vanished_line, ScriptValues.of(sample_data, markers)
    )
    clean_ts_code = ""
    feedback = ""
    label = _activity_label(test_title)
    started = time.perf_counter()
    for attempt in (1, 2):
        note_prompt("script_generator_agent/system", _SYSTEM_PROMPT)
        final_text = await asyncio.to_thread(
            llm.generate,
            system=_SYSTEM_PROMPT,
            user=synthesis_prompt + feedback,
            timeout=DEFAULT_LLM_TIMEOUT,
            temperature=1.0,
        )
        clean_ts_code = _clean_ts_code(final_text)
        missing = _missing_trace_clicks(clean_ts_code, recorded_history, sample_data)
        misplaced = vanished.problems(clean_ts_code)
        if not missing and not misplaced:
            break
        logger.info(
            "ScriptGeneratorAgent template needs another draft: dropped_clicks=%s misplaced_checks=%s",
            len(missing), len(misplaced),
        )
        if missing:
            record_activity(
                ACTIVITY_NAME,
                f"{label}: template draft {attempt}/2 dropped {len(missing)} verified click(s)"
                + (" · regenerating" if attempt == 1 else " · kept as is"),
            )
        if misplaced:
            record_activity(
                ACTIVITY_NAME,
                f"{label}: template draft {attempt}/2 did not check a short message directly after its action"
                + (" · regenerating" if attempt == 1 else ""),
            )
        feedback = "\nREJECTED: your previous template has these problems."
        if missing:
            feedback += (
                "\nIt left out these verified clicks from the trace: "
                + ", ".join(missing[:10])
                + ". Keep every trace action in trace order."
            )
        if misplaced:
            feedback += "\n" + _MISPLACED_FEEDBACK + "; ".join(misplaced[:10]) + "."
    else:
        if misplaced:
            placed = vanished.place(clean_ts_code)
            clean_ts_code = placed or clean_ts_code
            record_activity(
                ACTIVITY_NAME,
                f"{label}: " + (
                    "the recorded check of a short message is put in place" if placed
                    else "the template is kept, but a check of a short message may run too late, because the action "
                    "that shows the message was not found in it"
                ),
            )

    logger.info(
        "ScriptGeneratorAgent template recording completed: verified_actions=%s",
        len(recorded_history),
    )
    _report_script(
        label, "data-driven template", clean_ts_code, recorded_history, selector_keys,
        time.perf_counter() - started,
    )
    # Selectors the template rewrote with markers no longer match and stay raw.
    return selector_keys.apply(clean_ts_code)


async def _object_key(
    object_resolver: Optional[ObjectResolver], page: Page, selector: Optional[str]
) -> Optional[str]:
    """The object repository key for selector, or None. A failing resolver never stops recording."""
    if object_resolver is None or not selector:
        return None
    try:
        return await object_resolver(page, selector)
    except Exception as err:
        logger.info("ScriptGeneratorAgent object key lookup failed: selector=%s error=%s", selector, err)
        return None


async def _record_verified_trace(
    target_url: str,
    steps: List[Union[str, Dict[str, Any]]],
    test_title: str,
    llm: LLMService,
    username: Optional[str],
    password: Optional[str],
    run_context: str = "",
    select_options: Optional[Dict[str, List[str]]] = None,
    object_resolver: Optional[ObjectResolver] = None,
    selector_keys: Optional[_SelectorKeys] = None,
    unproven: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """Runs each step on the live page and returns the actions that worked.

    Fills select_options, when given, with each picked dropdown's option labels.
    With object_resolver and selector_keys, records the object repository key
    of each acted-on element the repository stores. Keys stay out of the trace,
    so the synthesis prompt never sees them.
    Fills unproven, when given, with the steps that recorded no action, or no
    check when the step asks for one.
    """
    headless = os.environ.get("HEADLESS_AGENT", "true").lower() != "false"
    has_credentials = bool(username or password)
    credentials_rule = (
        f"6. For the project login, set value to {USERNAME_PLACEHOLDER} or {PASSWORD_PLACEHOLDER} "
        "(never a real or invented credential). For an invalid login, use only "
        "values from the step's Test Data.\n"
        if has_credentials
        else ""
    )

    label = _activity_label(test_title)
    record_activity(
        ACTIVITY_NAME,
        f"{label}: opening the target app in Chromium ({'headless' if headless else 'headed'}) "
        f"to record {len(steps)} step(s) · up to {MAX_STEP_ATTEMPTS} LLM decisions per step",
    )

    watcher = MessageWatcher(on_failure=lambda: record_activity(
        ACTIVITY_NAME,
        f"{label}: short messages are not remembered in this recording, so a step can only check what is still showing",
    ))
    trace = _Trace(_step_text(steps[0]), watcher, selector_keys)

    if not is_web_url(target_url):
        raise ValueError("Only http and https target URLs are opened")
    # No private network addresses, except the target's own host, on every connection and
    # redirect hop. The page may move to another site, so single sign on keeps working (AC-7).
    policy = RequestPolicy(target_url, keep_origin=False)
    async with async_playwright() as p, AsyncExitStack() as guard:
        try:
            browser = await guard.enter_async_context(guarded_browser(p, policy, headless=headless))
        except NetworkGuardUnavailable:
            # Recording never starts without the private address rule (AC-26).
            record_activity(ACTIVITY_NAME, f"{label}: {GUARD_UNAVAILABLE}")
            raise

        try:
            context = await browser.new_context(**CONTEXT_OPTIONS)
            await policy.attach(context)
            await watcher.attach(context)
            page = await context.new_page()
            watcher.watch(page)

            opened_at = now_ms()
            nav_mark = policy.mark()
            try:
                await page.goto(target_url, wait_until="domcontentloaded", timeout=30000)
            except Exception as err:
                reason = policy.failure_reason(nav_mark, target_url)
                if reason:
                    raise RuntimeError(f"Recording stopped at step 1: {reason}") from err
                raise
            watcher.action_recorded(opened_at, now_ms())
            page_list = _ElementList()
            fragile_picks = 0

            for idx, raw_step in enumerate(steps, start=1):
                step_description = _step_text(raw_step)

                step_completed = False
                sub_attempts = 0
                llm_failures = 0
                failed_actions = 0
                llm_seconds = 0.0
                # Counted here, because a vanished check joins the trace at an earlier step.
                step_actions: Counter = Counter()
                last_error = ""
                show_more = False
                # A verification step must record a check of the current page.
                # Without one, the synthesis only has selectors from earlier
                # pages and asserts those, such as a login field after login.
                needs_assertion = _is_verification_step(raw_step)
                step_asserted = False
                verify_nudged = False
                last_llm_error: Optional[LLMServiceError] = None

                while not step_completed and sub_attempts < MAX_STEP_ATTEMPTS:
                    sub_attempts += 1
                    # The final address of a redirect is checked before the page is read. A move
                    # that ended on the error page because a hop was refused stops recording too.
                    blocked = await policy.readable_problem(page) or (
                        policy.failure_reason(nav_mark) if page.url.startswith("chrome-error:") else None
                    )
                    if blocked:
                        raise RuntimeError(f"Recording stopped at step {idx}: {blocked}")
                    # A page read after every action, so references to the old page stop working.
                    await page_list.read(page, step_description, watcher, more=show_more)
                    show_more = False

                    prompt = f"""
You are an autonomous Playwright QA Execution Agent.
Your job is to execute the Current Step on the live browser, one action at a time.

Test Title: "{test_title}"
Current URL: {page.url}
Current Step (#{idx}): {step_description}
{run_context}

Recent Verified Actions:
{json.dumps(trace.entries[-5:], indent=2)}

{f"LAST ACTION FAILED WITH ERROR (Pick another element from Page Elements): {last_error}" if last_error else ""}

Page Outline:
{page_list.state.outline}

Page Elements (one JSON object per line, most related to the step first):
{page_list.prompt()}

{_STEP_RULES}{credentials_rule}"""

                    # LLMService is synchronous; keep the event loop free for the browser.
                    call_started = time.perf_counter()
                    try:
                        note_prompt("script_generator_agent/step", _STEP_RULES)
                        decision = await asyncio.to_thread(
                            llm.structured_generate,
                            user=prompt,
                            response_model=AgentDecision,
                            timeout=STEP_LLM_TIMEOUT,
                            temperature=1.0,
                        )
                    except LLMServiceError as err:
                        # One bad response should not end the whole script; try the step again.
                        llm_failures += 1
                        last_llm_error = err
                        logger.warning(
                            "ScriptGeneratorAgent LLM call failed: step=%s attempt=%s error=%s",
                            idx,
                            sub_attempts,
                            err,
                        )
                        continue
                    finally:
                        llm_seconds += time.perf_counter() - call_started

                    if decision.action == "done":
                        if needs_assertion and not step_asserted and not verify_nudged:
                            # Ask once; a second done is accepted so a step
                            # with nothing to assert cannot loop.
                            verify_nudged = True
                            last_error = _VERIFY_FEEDBACK
                            continue
                        step_completed = True
                        break

                    if decision.action == "show_more":
                        show_more = bool(page_list.state.not_shown)
                        last_error = "" if show_more else "Every element of this page is already listed"
                        continue

                    action_value = decision.value
                    if decision.action == "fill":
                        action_value = _resolve_credential_placeholders(
                            decision.value, username, password
                        )

                    is_check = decision.action in _ASSERT_ACTIONS
                    sent_at: List[float] = []
                    nav_mark = policy.mark()
                    try:
                        element = page_list.pick(decision.element_ref)
                        selector = element.selector
                        if element.gone and not is_check:
                            raise ValueError(
                                f"{element.ref} is a message that has gone. It can only be checked, with "
                                "assert_visible or assert_text"
                            )
                        # Read before acting: a click can navigate away from the element.
                        facts = (
                            await _element_facts(page, selector, element.frame)
                            if decision.action in ("click", "select_option")
                            else {}
                        )
                        # A framed element gets no object repository key (spec 0025).
                        object_key = (
                            None if element.gone or element.frame else await _object_key(object_resolver, page, selector)
                        )
                        await watcher.refresh()
                        gone: Optional[Sighting] = None
                        ended: List[tuple] = []
                        typed = False
                        if is_check:
                            gone = await _run_check(
                                page, decision.action, element, action_value, page_list.gone.get(element.ref), watcher,
                                page_list.typed,
                            )
                        else:
                            ended = trace.ended_checks()
                            try:
                                typed = await execute_live_playwright_action(
                                    page, decision.action, element, action_value,
                                    on_sent=lambda: sent_at.append(now_ms()), typed_marks=page_list.typed,
                                )
                            except PlaywrightTimeoutError:
                                # A click or key press whose next page answers slower than the
                                # action timeout has landed: the browser goes on to that page.
                                # Recording it keeps the step in the script (found on Adactin).
                                if not (
                                    sent_at and decision.action in ("click", "press")
                                    and policy.navigated_since(nav_mark)
                                ):
                                    raise
                                await _wait_for_next_page(page)
                        finished_at = now_ms()
                        # Checked by its whole value, so the saved line is `toHaveValue` (AC-30).
                        read_only = decision.action == "assert_text" and element.shows_value
                        await page.wait_for_timeout(600)  # Allow SPA state transitions

                        entry = {
                            "step_number": idx,
                            "step_goal": step_description,
                            "url": gone.url if gone and gone.url else page.url,
                            "action": decision.action,
                            "selector": selector,
                            "value": decision.value,
                            "ts_playwright_code": playwright_line(
                                decision.action, selector, decision.value, frame=element.frame, typed=typed,
                                read_only=read_only,
                            ),
                        }
                        if typed:
                            entry["typed"] = True
                        if read_only:
                            entry["read_only"] = True
                        if element.frame:
                            entry["frame"] = list(element.frame)
                        fragile_picks += element.fragile
                        if facts:
                            entry["element"] = facts
                        if object_key and selector_keys is not None and gone is None:
                            selector_keys.add(selector, object_key)
                        if gone is not None:
                            trace.add_vanished(entry, gone)
                        elif is_check:
                            await watcher.refresh()
                            trace.add_check(entry, None if element.frame else watcher.shown_by(selector, element.text))
                        else:
                            trace.add_action(entry, ended)
                            watcher.action_recorded(sent_at[0], finished_at)
                        step_actions[decision.action] += 1
                        if is_check:
                            step_asserted = True
                        if decision.action == "select_option" and select_options is not None:
                            labels = await _option_labels(page, selector, element.frame)
                            if labels:
                                select_options[selector] = labels
                        last_error = ""
                    except Exception as err:
                        # An action whose navigation failed on a refused private hop ends the recording.
                        reason = policy.failure_reason(nav_mark)
                        if reason:
                            raise RuntimeError(f"Recording stopped at step {idx}: {reason}") from err
                        last_error = str(err)
                        failed_actions += 1
                        if sent_at:
                            watcher.action_failed(sent_at[0])
                        logger.info(
                            "ScriptGeneratorAgent action failed, retrying: step=%s attempt=%s element=%s",
                            idx,
                            sub_attempts,
                            decision.element_ref,
                        )

                summary = " · ".join(filter(None, [
                    ", ".join(f"{name} ×{count}" if count > 1 else name for name, count in step_actions.items())
                    or "no action recorded",
                    f"{failed_actions} failed action(s)" if failed_actions else "",
                    f"{llm_failures} failed LLM call(s)" if llm_failures else "",
                    f"LLM {sub_attempts} call(s), {llm_seconds:.1f} s",
                ]))
                record_activity(
                    ACTIVITY_NAME,
                    f"{label} · step {idx}/{len(steps)} "
                    + ("verified" if step_completed else f"not confirmed after {sub_attempts} attempts")
                    + f": {summary}",
                    ai=llm_failures < sub_attempts,
                )

                if llm_failures == sub_attempts and last_llm_error is not None:
                    # Every attempt failed at the provider, so a script built from
                    # this trace would silently miss the step. Surface the real error.
                    raise LLMServiceError(
                        f"Script generation stopped at step {idx}: every LLM call failed. "
                        f"Last error: {last_llm_error}"
                    ) from last_llm_error

                if needs_assertion and not step_asserted:
                    await watcher.refresh()
                    brief = watcher.too_brief(step_description)
                    if brief:
                        longest = max(sighting.shown_ms for sighting in brief)
                        record_activity(
                            ACTIVITY_NAME,
                            f"{label} · step {idx}/{len(steps)}: a message was too brief to check (shown for "
                            f"{longest / 1000:.1f} s, and a check needs {watcher.min_visible_ms / 1000:.1f} s)",
                        )

                if not step_completed:
                    if unproven is not None and (
                        not step_actions or (needs_assertion and not step_asserted)
                    ):
                        unproven.append(f"step {idx}, {' '.join(step_description.split())[:200]}")
                    logger.warning(
                        "ScriptGeneratorAgent step %s not confirmed done after %s attempts",
                        idx,
                        sub_attempts,
                    )

            await watcher.refresh()
            trace.move_ended(trace.ended_checks())

            if policy.summary():
                record_activity(ACTIVITY_NAME, f"{label}: {policy.summary()}")
            if fragile_picks:
                record_activity(
                    ACTIVITY_NAME,
                    f"{label}: {fragile_picks} action(s) use an element found only by its position on the page, "
                    "so a layout change can break them",
                )

        finally:
            await browser.close()

    return trace.entries
