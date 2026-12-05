"""Live-browser test script generator agent.

Executes an approved test case's steps against the project's target URL in
a headless Python Playwright browser, verifies every locator on the live
DOM, and synthesizes a TypeScript @playwright/test (.spec.ts) script that
uses only the verified selectors.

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
from typing import Any, Awaitable, Callable, Dict, List, Literal, Optional, Union

from playwright.async_api import Page, async_playwright
from pydantic import BaseModel, Field

from backend.services.agent_activity import record_activity, script_size
from backend.services.ai_provenance import note_prompt
from backend.services.llm import DEFAULT_LLM_TIMEOUT, LLMService, LLMServiceError
from backend.services.object_repository_script import use_object_keys

from .dom_distiller import extract_page_state

logger = logging.getLogger(__name__)

# Each step call carries page context, so slow and reasoning models need more
# than LLMService's 30s default.
STEP_LLM_TIMEOUT = 120
MAX_ARIA_CHARS = 3000
MAX_INTERACTIVE_ELEMENTS = 80

# Prompts noted with the script they produce (spec 0017). Only their fixed text is
# hashed; the trace and page state change on every call.
_SYSTEM_PROMPT = "You are a senior QA automation engineer who writes TypeScript @playwright/test scripts."
_STEP_RULES = """Rules:
1. If Current Step (including its expected verification) is completely satisfied on the page, return action="done" (selector may be omitted).
2. Otherwise, return the NEXT single atomic Playwright action using a verified selector from Live Interactive Elements.
3. Prefer [data-testid], [data-test], #id, or unique attribute selectors.
4. For multi-box PIN/OTP inputs (e.g., 5 separate inputs with maxlength="1"), fill each box sequentially.
5. `ts_playwright_code` MUST be valid TypeScript @playwright/test syntax (e.g. `await page.locator('...').click();`).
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
    "Live Interactive Elements or text from the Live ARIA Snapshot. Do not assert a "
    "control used on an earlier page, such as a login field after logging in."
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
        "done",
    ]
    selector: Optional[str] = Field(
        default=None,
        description="Valid Playwright selector string passed to page.locator(selector); omit for done",
    )
    value: Optional[str] = Field(
        default=None,
        description="Text to fill, option value to select, key to press, or expected text",
    )
    ts_playwright_code: str = Field(
        default="",
        description="Equivalent TypeScript @playwright/test line of code for this action",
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


async def _element_facts(page: Page, selector: Optional[str]) -> Dict[str, str]:
    if not selector:
        return {}
    try:
        facts = await page.locator(selector).first.evaluate(_ELEMENT_FACTS_JS, timeout=2000)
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
    normalized = script.replace('"', "'")
    values = [str(value).casefold() for value in sample_data.values() if len(str(value)) >= 3]
    missing = []
    for entry in history:
        selector = entry.get("selector")
        if entry.get("action") != "click" or not selector:
            continue
        if any(value in selector.casefold() for value in values):
            continue
        if selector.replace('"', "'") not in normalized and selector not in missing:
            missing.append(selector)
    return missing


def _compact_elements(elements: List[Dict[str, Any]]) -> str:
    """One compact JSON line per element, without empty fields or the DOM index."""
    lines = []
    for element in elements[:MAX_INTERACTIVE_ELEMENTS]:
        kept = {k: v for k, v in element.items() if k != "index" and v not in (None, "")}
        lines.append(json.dumps(kept, separators=(",", ":")))
    return "\n".join(lines)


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


async def execute_live_playwright_action(
    page: Page, action: str, selector: Optional[str], value: Optional[str] = None
) -> None:
    """Executes the decided action on the live Python Playwright page to verify the locator works."""
    if not selector:
        raise ValueError(f'Action "{action}" needs a selector from Live Interactive Elements')
    locator = page.locator(selector).first

    if action == "click":
        await locator.click(timeout=5000)
    elif action == "fill":
        await locator.fill(value or "", timeout=5000)
    elif action == "select_option":
        await locator.select_option(value or "", timeout=5000)
    elif action == "press":
        await locator.press(value or "Enter", timeout=5000)
    elif action == "assert_visible":
        await locator.wait_for(state="visible", timeout=5000)
    elif action == "assert_text":
        await locator.wait_for(state="visible", timeout=5000)
        actual_text = await locator.inner_text()
        if value and value not in actual_text:
            raise AssertionError(
                f'Expected "{selector}" to contain "{value}", but got "{actual_text}"'
            )
    else:
        raise ValueError(f"Unsupported action: {action}")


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


async def _option_labels(page: Page, selector: Optional[str]) -> List[str]:
    """A dropdown's option labels, then their values (selectOption accepts
    either), without repeats; [] when they cannot be read."""
    if not selector:
        return []
    try:
        pairs = await page.locator(selector).first.evaluate(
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
) -> str:
    """
    Executes test steps against target_url in a live Python Playwright browser,
    verifies all selectors, and outputs a TypeScript @playwright/test (.spec.ts) script.

    username and password come from the project vault. The LLM sees only
    placeholders for them; they are substituted when a fill runs.

    With object_resolver, an acted-on element the object repository stores
    is written as `(await orx(page, '<key>'))` instead of its raw selector.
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
    recorded_history = await _record_verified_trace(
        target_url, steps, test_title, llm, username, password,
        object_resolver=object_resolver, selector_keys=selector_keys,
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
2. Use ONLY the verified selectors from `Live Verified Execution Trace`. Never invent or hallucinate selectors.
3. Group the code with clear step comments (`// --- Step 1: ... ---`).
4. Include proper Playwright Web-First Assertions (`await expect(...).toBeVisible()`, `await expect(...).toHaveText(...)`, `await expect(page).toHaveURL(...)`) for all verification steps, plus dynamic sorting/math checks if required by a step. {_ASSERTION_PAGE_RULE}
5. Return ONLY valid TypeScript code with no markdown fences or explanations.
{_credentials_script_rule(6, has_credentials)}
"""

    started = time.perf_counter()
    note_prompt("script_generator_agent/system", _SYSTEM_PROMPT)
    final_text = await asyncio.to_thread(
        llm.generate,
        system=_SYSTEM_PROMPT,
        user=synthesis_prompt,
        timeout=DEFAULT_LLM_TIMEOUT,
        temperature=1.0,
    )
    clean_ts_code = selector_keys.apply(_clean_ts_code(final_text))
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
4. Wherever the trace typed, selected, or checked a recorded test data value, use that field's marker as a string literal instead, for example fill('__TEST_DATA_01__'). Every marker listed above must appear in the script. A marker may hold an empty string; still apply it.
5. When the trace typed a value one character per input box (such as a PIN or OTP), loop over the marker's characters and fill box i with character i, for example `const boxes = [<the verified box selectors in order>]; for (const [i, ch] of [...'__TEST_DATA_01__'].entries()) {{ await page.locator(boxes[i]).fill(ch); }}`. When a field is a list joined with '; ', the trace acted on each recorded item; write one loop over the marker instead, for example `for (const item of '__TEST_DATA_03__'.split('; ')) {{ await page.locator(<verified repeated container>).filter({{ hasText: item }}).locator(<verified control>).click(); }}`, deriving the container and control from the trace's selectors so the loop works for any item. Never keep a selector that hard-codes one item's name.
5a. When a clicked choice stands for a test data value (a radio, checkbox, option card, or list item), build its selector from what the trace's `element` facts show carries that value: if `control_value` equals the recorded value, use the control's value attribute, for example `label:has(input[value='__TEST_DATA_04__'])`; use `hasText`/`:has-text()` with a marker only when the element's recorded `text` contains the recorded value. A control with empty `text` has no text to match, so never select it by text.
5b. In a multi-step form or wizard, after each click that moves to the next step, assert that the first control the next step uses is visible before acting on it, with a message naming both steps, for example `await expect(page.locator('<that control>'), 'The "<next step>" step did not show its controls after "<previous step>"; the application may have rejected data entered earlier').toBeVisible();`. Assert the exact locator the next action uses. When that action clicks a label for a radio or checkbox (for example `label:has(...)` or `label[for=...]`), assert that label: styled choices hide their native input, so `toBeVisible()` on the input itself never passes, however long it waits.
6. Assert the Expected Result with web-first assertions (`await expect(...).toBeVisible()`, `toHaveText(...)`, `await expect(page).toHaveURL(...)`), based on what the trace verified. Never branch on marker values. {_ASSERTION_PAGE_RULE}
7. Group the code with step comments (`// --- Step 1: ... ---`).
8. Return ONLY valid TypeScript code with no markdown fences or explanations.
{_credentials_script_rule(9, has_credentials, any(value in (USERNAME_PLACEHOLDER, PASSWORD_PLACEHOLDER) for value in sample_data.values()))}
{f"REPAIR FEEDBACK (fix these problems from the previous script): {repair_feedback[:2000]}" if repair_feedback else ""}
"""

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
        if not missing:
            break
        logger.info(
            "ScriptGeneratorAgent template dropped verified clicks, regenerating: count=%s",
            len(missing),
        )
        record_activity(
            ACTIVITY_NAME,
            f"{label}: template draft {attempt}/2 dropped {len(missing)} verified click(s)"
            + (" · regenerating" if attempt == 1 else " · kept as is"),
        )
        feedback = (
            "\nREJECTED: your previous template left out these verified clicks from the trace: "
            + ", ".join(missing[:10])
            + ". Keep every trace action in trace order."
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
) -> List[Dict[str, Any]]:
    """Runs each step on the live page and returns the actions that worked.

    Fills select_options, when given, with each picked dropdown's option labels.
    With object_resolver and selector_keys, records the object repository key
    of each acted-on element the repository stores. Keys stay out of the trace,
    so the synthesis prompt never sees them.
    """
    headless = os.environ.get("HEADLESS_AGENT", "true").lower() != "false"
    recorded_history: List[Dict[str, Any]] = []
    has_credentials = bool(username or password)
    credentials_rule = (
        f"6. For the project login, set value to {USERNAME_PLACEHOLDER} or {PASSWORD_PLACEHOLDER} "
        "(never a real or invented credential) and use process.env.TARGET_USERNAME or "
        "process.env.TARGET_PASSWORD in `ts_playwright_code`. For an invalid login, use only "
        "values from the step's Test Data.\n"
        if has_credentials
        else ""
    )

    label = _activity_label(test_title)
    record_activity(
        ACTIVITY_NAME,
        f"{label}: opening the target app in Chromium ({'headless' if headless else 'headed'}) "
        f"to record {len(steps)} step(s) · up to 6 LLM decisions per step",
    )

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=headless)
        context = await browser.new_context()
        page = await context.new_page()

        try:
            await page.goto(target_url, wait_until="domcontentloaded", timeout=30000)
            await page.wait_for_timeout(1000)

            for idx, raw_step in enumerate(steps, start=1):
                if isinstance(raw_step, str):
                    step_description = raw_step
                else:
                    action_txt = raw_step.get("action") or raw_step.get("step") or ""
                    data_txt = raw_step.get("test_data") or raw_step.get("testData") or "N/A"
                    exp_txt = raw_step.get("expected_result") or raw_step.get("expectedResult") or "N/A"
                    step_description = f"Action: {action_txt} | Test Data: {data_txt} | Expected: {exp_txt}"

                step_completed = False
                sub_attempts = 0
                llm_failures = 0
                failed_actions = 0
                llm_seconds = 0.0
                recorded_before = len(recorded_history)
                last_error = ""
                # A verification step must record a check of the current page.
                # Without one, the synthesis only has selectors from earlier
                # pages and asserts those, such as a login field after login.
                needs_assertion = _is_verification_step(raw_step)
                step_asserted = False
                verify_nudged = False
                last_llm_error: Optional[LLMServiceError] = None

                while not step_completed and sub_attempts < 6:
                    sub_attempts += 1
                    page_state = await extract_page_state(page)
                    aria_snapshot = page_state["aria_snapshot"][:MAX_ARIA_CHARS]
                    interactive_elements = _compact_elements(page_state["interactive_elements"])

                    prompt = f"""
You are an autonomous Playwright QA Execution Agent.
Your job is to execute the Current Step on the live browser and record the equivalent TypeScript @playwright/test code.

Test Title: "{test_title}"
Current URL: {page.url}
Current Step (#{idx}): {step_description}
{run_context}

Recent Verified Actions:
{json.dumps(recorded_history[-5:], indent=2)}

{f"LAST ACTION FAILED WITH ERROR (Pick a different selector from Live Interactive Elements!): {last_error}" if last_error else ""}

Live ARIA Snapshot:
{aria_snapshot}

Live Interactive Elements (one JSON object per line):
{interactive_elements}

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

                    action_value = decision.value
                    if decision.action == "fill":
                        action_value = _resolve_credential_placeholders(
                            decision.value, username, password
                        )

                    try:
                        # Read before acting: a click can navigate away from the element.
                        facts = (
                            await _element_facts(page, decision.selector)
                            if decision.action in ("click", "select_option")
                            else {}
                        )
                        object_key = await _object_key(object_resolver, page, decision.selector)
                        await execute_live_playwright_action(
                            page, decision.action, decision.selector, action_value
                        )
                        await page.wait_for_timeout(600)  # Allow SPA state transitions

                        entry = {
                            "step_number": idx,
                            "step_goal": step_description,
                            "url": page.url,
                            "action": decision.action,
                            "selector": decision.selector,
                            "value": decision.value,
                            "ts_playwright_code": decision.ts_playwright_code,
                        }
                        if facts:
                            entry["element"] = facts
                        recorded_history.append(entry)
                        if object_key and selector_keys is not None:
                            selector_keys.add(decision.selector, object_key)
                        if decision.action in _ASSERT_ACTIONS:
                            step_asserted = True
                        if decision.action == "select_option" and select_options is not None:
                            labels = await _option_labels(page, decision.selector)
                            if labels:
                                select_options[decision.selector] = labels
                        last_error = ""
                    except Exception as err:
                        last_error = str(err)
                        failed_actions += 1
                        logger.info(
                            "ScriptGeneratorAgent action failed, retrying: step=%s attempt=%s selector=%s",
                            idx,
                            sub_attempts,
                            decision.selector,
                        )

                actions = Counter(entry["action"] for entry in recorded_history[recorded_before:])
                summary = " · ".join(filter(None, [
                    ", ".join(f"{name} ×{count}" if count > 1 else name for name, count in actions.items())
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

                if not step_completed:
                    logger.warning(
                        "ScriptGeneratorAgent step %s not confirmed done after %s attempts",
                        idx,
                        sub_attempts,
                    )

        finally:
            await browser.close()

    return recorded_history
