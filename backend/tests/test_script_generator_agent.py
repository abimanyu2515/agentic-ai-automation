import asyncio
import json
import unittest.mock as mock

import pytest

from backend.agents import script_generator_agent as agent
from backend.agents.script_generator_agent import AgentDecision, generate_accurate_test_script
from backend.services.llm import LLMServiceError
from backend.services.page_extractor import PageElement, PageState


class _FakeLocator:
    def __init__(self, page, selector):
        self.page = page
        self.selector = selector

    async def count(self):
        return self.page.match_counts.get(self.selector, 1)

    async def fill(self, value, timeout):
        if self.selector not in self.page.valid_selectors:
            raise TimeoutError(f"Timeout waiting for {self.selector}")
        self.page.actions.append(("fill", self.selector, value))
        self.page.values[self.selector] = value

    async def clear(self, timeout):
        if self.selector not in self.page.valid_selectors:
            raise TimeoutError(f"Timeout waiting for {self.selector}")
        self.page.values[self.selector] = ""

    async def press_sequentially(self, value, timeout):
        self.page.actions.append(("type", self.selector, value))
        kept = self.page.keeps.get(self.selector, lambda text: text)(value)
        self.page.values[self.selector] = self.page.values.get(self.selector, "") + kept

    async def input_value(self, timeout):
        return self.page.values.get(self.selector, "")

    async def click(self, timeout):
        if self.selector not in self.page.valid_selectors:
            raise TimeoutError(f"Timeout waiting for {self.selector}")
        self.page.actions.append(("click", self.selector, None))

    async def wait_for(self, state, timeout):
        if self.selector not in self.page.valid_selectors:
            raise TimeoutError(f"Timeout waiting for {self.selector}")
        self.page.actions.append(("assert_visible", self.selector, None))

    async def select_option(self, value, timeout):
        if self.selector not in self.page.valid_selectors:
            raise TimeoutError(f"Timeout waiting for {self.selector}")
        self.page.actions.append(("select_option", self.selector, value))

    async def evaluate(self, script, timeout=None):
        if "defaultValue" in script:
            # Whether a prefilled field still holds the value its page arrived with (AC-30).
            return {"unchanged": self.selector not in self.page.changed, "typed": self.selector in self.page.marked}
        if "__agenticTyped" in script:
            self.page.marked.append(self.selector)
            return None
        if "el.options" in script:
            # [label, value] pairs, as the option reader's script returns them.
            return self.page.options.get(self.selector, [])
        return {}  # no element facts


class _FakePage:
    url = "https://app.example.test/"

    def __init__(self):
        self.valid_selectors = {'[data-test="username"]', "#login", "#cc_type"}
        self.actions = []
        self.visited = None
        self.match_counts = {}
        # What each field holds, and what a field keeps of typed text (a number input drops letters).
        self.values = {}
        self.keeps = {}
        # Fields the recorder marked as typed into, in the page (AC-29).
        self.marked = []
        # Prefilled fields whose value changed after the page loaded.
        self.changed = set()
        self.options = {
            "#cc_type": [["Select Credit Card Type", ""], ["VISA", "VISA"], ["Master Card", "MAST"]],
        }

    async def goto(self, url, **kwargs):
        self.visited = url

    async def wait_for_timeout(self, ms):
        return None

    async def evaluate(self, script):
        return None  # the message watcher has nothing to report

    def locator(self, selector):
        return _FakeLocator(self, selector)


class _FakeBrowser:
    def __init__(self, page):
        self.page = page
        self.closed = False

    async def new_context(self, **options):
        self.context_options = options
        return self

    async def route(self, pattern, handler):
        self.routed = pattern

    def on(self, event, handler):
        return None

    async def new_page(self):
        return self.page

    async def expose_binding(self, name, callback):
        return None

    async def add_init_script(self, script):
        return None

    async def close(self):
        self.closed = True


class _FakePlaywright:
    def __init__(self, browser):
        self.chromium = self
        self.browser = browser

    async def launch(self, headless, **options):
        self.launch_options = options
        return self.browser

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class _ScriptedLLM:
    """Returns scripted decisions in order; an Exception entry is raised instead."""

    def __init__(self, decisions, final_text):
        self.decisions = list(decisions)
        self.final_text = final_text
        self.prompts = []
        self.timeouts = []
        self.synthesis_prompt = None

    def structured_generate(self, *, user, response_model, **kwargs):
        self.prompts.append(user)
        self.timeouts.append(kwargs.get("timeout"))
        decision = self.decisions.pop(0)
        if isinstance(decision, Exception):
            raise decision
        # The tests name a selector; the model names the ref listed beside it.
        decision = dict(decision)
        selector = decision.pop("selector", None)
        if selector:
            decision["element_ref"] = _ref(user, selector)
        return response_model(**decision)

    def generate(self, *, system, user, **kwargs):
        self.synthesis_prompt = user
        return self.final_text


_LISTED = (
    '[data-test="username"]', "#login", "#cc_type", "#missing", "#nav_automobile", "label:has(#selectsilver)",
)


def _state(selectors, first_ref, **kwargs):
    """Elements named after their selector, so a test can find the ref of one."""
    elements = [
        PageElement(ref=f"e{first_ref + index}", role="button", name=selector, selector=selector)
        for index, selector in enumerate(selectors)
    ]
    return PageState(outline="- textbox", elements=elements, total=len(elements), **kwargs)


async def _fake_extract(page, focus_text, offset=0, first_ref=1, settle=True, typed=None):
    return _state(_LISTED, first_ref)


def _listed(prompt):
    return [json.loads(line) for line in prompt.splitlines() if line.startswith('{"ref"')]


def _ref(prompt, selector):
    return next(element["ref"] for element in _listed(prompt) if element["name"] == selector)


def _decision(action, selector="", value=None):
    return {"action": action, "selector": selector, "value": value, "reasoning": "test"}


def _run(llm, steps, **kwargs):
    page = _FakePage()
    browser = _FakeBrowser(page)
    with mock.patch.object(agent, "async_playwright", lambda: _FakePlaywright(browser)), \
         mock.patch.object(agent, "extract_page", _fake_extract):
        script = asyncio.run(
            generate_accurate_test_script(
                "https://app.example.test/", steps, "Login", llm=llm, **kwargs
            )
        )
    return script, page, browser


def test_records_only_verified_actions_and_self_heals_failed_locator():
    llm = _ScriptedLLM(
        [
            _decision("fill", '[data-test="username"]', "standard_user"),
            _decision("done"),
            _decision("click", "#missing"),
            _decision("click", "#login"),
            _decision("done"),
        ],
        "```typescript\nimport { test, expect } from '@playwright/test';\n```",
    )

    script, page, browser = _run(llm, ["Enter username", {"action": "Click login"}])

    assert script == "import { test, expect } from '@playwright/test';"
    assert page.visited == "https://app.example.test/"
    assert page.actions == [
        ("type", '[data-test="username"]', "standard_user"),
        ("click", "#login", None),
    ]
    assert browser.closed
    # The failed locator's error is fed back on the retry.
    assert "LAST ACTION FAILED WITH ERROR" in llm.prompts[3]
    assert "Timeout waiting for #missing" in llm.prompts[3]
    # Only verified selectors reach the synthesis trace.
    assert "#missing" not in llm.synthesis_prompt
    # The locator is written by code, from the element the model picked.
    assert "await page.locator('#login').click();" in llm.synthesis_prompt
    assert "Action: Click login | Test Data: N/A | Expected: N/A" in llm.prompts[2]


def test_step_gives_up_after_six_micro_actions():
    llm = _ScriptedLLM([_decision("click", "#missing")] * 6, "import { test } from '@playwright/test';")

    _, page, browser = _run(llm, ["Click something that is not there"])

    assert len(llm.prompts) == 6
    assert page.actions == []
    assert browser.closed


def test_browser_closes_when_llm_fails():
    class _FailingLLM:
        def structured_generate(self, **kwargs):
            raise RuntimeError("LLM down")

    browser = _FakeBrowser(_FakePage())
    with mock.patch.object(agent, "async_playwright", lambda: _FakePlaywright(browser)), \
         mock.patch.object(agent, "extract_page", _fake_extract), \
         pytest.raises(RuntimeError, match="LLM down"):
        asyncio.run(
            generate_accurate_test_script("https://app.example.test/", ["Open page"], llm=_FailingLLM())
        )
    assert browser.closed


def test_requires_target_url_and_steps():
    with pytest.raises(ValueError, match="target_url"):
        asyncio.run(generate_accurate_test_script("", ["step"], llm=object()))
    with pytest.raises(ValueError, match="step"):
        asyncio.run(generate_accurate_test_script("https://x.test", [], llm=object()))


def test_agent_decision_rejects_unknown_action():
    with pytest.raises(Exception):
        AgentDecision(action="hover", element_ref="e1")


def test_agent_decision_accepts_done_without_a_reference():
    # Many models send null or omit the reference when a step is finished.
    assert AgentDecision(action="done", element_ref=None).element_ref is None


def test_action_without_a_reference_is_fed_back_as_error():
    llm = _ScriptedLLM(
        [{"action": "click", "selector": None}, _decision("click", "#login"), _decision("done")],
        "import { test } from '@playwright/test';",
    )

    _, page, _ = _run(llm, ["Click login"])

    assert page.actions == [("click", "#login", None)]
    assert "This action needs an element_ref" in llm.prompts[1]


def test_step_calls_use_longer_timeout_and_compact_context():
    llm = _ScriptedLLM([_decision("done")], "import { test } from '@playwright/test';")

    _run(llm, ["Open page"])

    assert llm.timeouts == [agent.STEP_LLM_TIMEOUT]
    assert '{"ref":"e2","role":"button","name":"#login"}' in llm.prompts[0]


# ---------------------------------------------------------- element references (spec 0025, AC-2, AC-3)


def test_an_ambiguous_element_is_never_acted_on():
    llm = _ScriptedLLM(
        [_decision("click", "#login"), _decision("done")], "import { test } from '@playwright/test';"
    )
    page = _FakePage()
    page.match_counts = {"#login": 2}
    with mock.patch.object(agent, "async_playwright", lambda: _FakePlaywright(_FakeBrowser(page))), \
         mock.patch.object(agent, "extract_page", _fake_extract):
        asyncio.run(generate_accurate_test_script("https://app.example.test/", ["Click login"], llm=llm))

    assert page.actions == []
    assert "e2 now matches 2 elements" in llm.prompts[1]


def test_a_reference_from_an_earlier_list_or_an_invented_one_is_refused():
    stale = {"action": "click", "element_ref": "e2"}
    llm = _ScriptedLLM(
        [_decision("click", "#login"), stale, {"action": "click", "element_ref": "#login"}, _decision("done")],
        "import { test } from '@playwright/test';",
    )

    _, page, _ = _run(llm, ["Click login"])

    # e2 was #login before the first click; the page was read again after it.
    assert page.actions == [("click", "#login", None)]
    assert "e2 is from an earlier list" in llm.prompts[2]
    assert "#login is not in Page Elements" in llm.prompts[3]


def test_show_more_adds_the_next_group_and_keeps_the_first_usable():
    calls = []

    async def extract(page, focus_text, offset=0, first_ref=1, settle=True, typed=None):
        calls.append((focus_text, offset))
        if offset:
            return _state(["#login"], first_ref, next_offset=3)
        return _state(['[data-test="username"]', "#missing"], first_ref, not_shown=1, next_offset=2)

    llm = _ScriptedLLM(
        [{"action": "show_more"}, _decision("click", "#login"), _decision("done")],
        "import { test } from '@playwright/test';",
    )
    page = _FakePage()
    with mock.patch.object(agent, "async_playwright", lambda: _FakePlaywright(_FakeBrowser(page))), \
         mock.patch.object(agent, "extract_page", extract):
        asyncio.run(generate_accurate_test_script("https://app.example.test/", ["Click login"], llm=llm))

    assert calls == [("Click login", 0), ("Click login", 2), ("Click login", 0)]
    assert "1 more element(s) are not shown" in llm.prompts[0]
    assert [element["ref"] for element in _listed(llm.prompts[1])] == ["e1", "e2", "e3"]
    assert page.actions == [("click", "#login", None)]


def test_written_lines_use_the_locator_that_was_checked():
    assert agent.playwright_line("click", 'a:text-is("It\'s")') == (
        "await page.locator('a:text-is(\"It\\'s\")').click();"
    )
    assert agent.playwright_line("fill", "#user", agent.USERNAME_PLACEHOLDER) == (
        "await page.locator('#user').fill(process.env.TARGET_USERNAME);"
    )
    assert agent.playwright_line("press", "#search") == "await page.locator('#search').press('Enter');"
    assert agent.playwright_line("assert_text", "h1", "Welcome") == (
        "await expect(page.locator('h1')).toContainText('Welcome');"
    )


# ---------------------------------------------------------------- typing key by key (AC-27, AC-28)


def _record(decisions, elements=None, steps=("Enter the value",), **kwargs):
    """The recorded trace, the fake page, the LLM, and the activity notes. `elements` replaces the listed page."""
    page = kwargs.pop("page", None) or _FakePage()
    browser = _FakeBrowser(page)
    llm = _ScriptedLLM(decisions, "")
    notes = []

    async def extract(page, focus_text, offset=0, first_ref=1, settle=True, typed=None):
        if elements is None:
            return _state(_LISTED, first_ref)
        listed = [element.model_copy(update={"ref": f"e{first_ref + i}"}) for i, element in enumerate(elements)]
        return PageState(outline="- form", elements=listed, total=len(listed))

    with mock.patch.object(agent, "async_playwright", lambda: _FakePlaywright(browser)), \
         mock.patch.object(agent, "extract_page", extract), \
         mock.patch.object(agent, "record_activity", lambda name, message, ai=False: notes.append(message)):
        history = asyncio.run(agent._record_verified_trace(
            "https://app.example.test/", list(steps), "Typing", llm, kwargs.get("username"), kwargs.get("password"),
        ))
    return history, page, llm, notes


def _field(selector, type_=""):
    return PageElement(ref="e1", role="textbox", name=selector, type=type_, selector=selector)


def test_a_fill_types_the_value_and_the_saved_line_types_it_too():
    history, page, _, _ = _record([_decision("fill", "#cc_type", "3000"), _decision("done")])

    assert page.actions == [("type", "#cc_type", "3000")]
    assert page.values["#cc_type"] == "3000"
    assert history[0]["action"] == "fill" and history[0]["typed"] is True
    assert history[0]["ts_playwright_code"] == (
        "await page.locator('#cc_type').clear(); await page.locator('#cc_type').pressSequentially('3000');"
    )


def test_a_field_that_already_holds_text_ends_with_the_new_value_only():
    page = _FakePage()
    page.values["#cc_type"] = "old text"

    _record([_decision("fill", "#cc_type", "3000"), _decision("done")], page=page)

    assert page.values["#cc_type"] == "3000"


def test_a_typed_password_reaches_the_page_but_never_the_trace_or_the_panel():
    history, page, _, notes = _record(
        [_decision("fill", "#login", agent.PASSWORD_PLACEHOLDER), _decision("done")],
        username="real-user", password="s3cret!",
    )

    assert page.actions == [("type", "#login", "s3cret!")]
    assert history[0]["ts_playwright_code"] == (
        "await page.locator('#login').clear(); await page.locator('#login').pressSequentially(process.env.TARGET_PASSWORD);"
    )
    assert "s3cret!" not in json.dumps(history) + " ".join(notes)


@pytest.mark.parametrize("type_", ["date", "time", "datetime-local", "month", "week", "color", "range"])
def test_picker_inputs_are_filled_as_before(type_):
    history, page, _, _ = _record(
        [_decision("fill", "#cc_type", "2026-12-19"), _decision("done")], elements=[_field("#cc_type", type_)]
    )

    assert page.actions == [("fill", "#cc_type", "2026-12-19")]
    assert "typed" not in history[0]
    assert history[0]["ts_playwright_code"] == "await page.locator('#cc_type').fill('2026-12-19');"


def test_a_value_longer_than_the_limit_is_filled_and_the_limit_is_a_setting():
    long = "x" * 250
    history, page, _, _ = _record([_decision("fill", "#cc_type", long), _decision("done")])

    assert page.actions == [("fill", "#cc_type", long)] and "typed" not in history[0]
    text = _field("#a")
    assert agent.types_key_by_key(text, "x" * 200, 200) and not agent.types_key_by_key(text, "x" * 201, 200)
    # 0 fills every value, without a release.
    assert not agent.types_key_by_key(text, "abc", 0)


def test_the_limit_counts_the_password_not_its_placeholder():
    history, page, _, _ = _record(
        [_decision("fill", "#login", agent.PASSWORD_PLACEHOLDER), _decision("done")], password="p" * 201,
    )

    assert page.actions == [("fill", "#login", "p" * 201)] and "typed" not in history[0]


def test_letters_typed_into_a_number_field_fail_the_attempt():
    page = _FakePage()
    page.keeps["#cc_type"] = lambda text: "".join(char for char in text if char.isdigit())

    history, _, llm, _ = _record(
        [_decision("fill", "#cc_type", "abc"), _decision("fill", "#cc_type", "12"), _decision("done")], page=page,
    )

    ref = _ref(llm.prompts[0], "#cc_type")
    assert f"{ref} took none of the typed text" in llm.prompts[1]
    assert [entry["value"] for entry in history] == ["12"]


def test_a_field_that_keeps_part_of_the_text_is_accepted():
    page = _FakePage()
    page.keeps["#cc_type"] = lambda text: text[:2]

    history, _, _, _ = _record([_decision("fill", "#cc_type", "12345"), _decision("done")], page=page)

    assert page.values["#cc_type"] == "12" and history[0]["typed"] is True


def test_the_script_prompt_keeps_the_typed_calls():
    llm = _ScriptedLLM(
        [_decision("fill", "#cc_type", "3000"), _decision("done")], "import { test } from '@playwright/test';"
    )

    _run(llm, ["Enter 3000"])

    assert "keeps both `clear()` and `pressSequentially(...)`" in llm.synthesis_prompt
    assert "pressSequentially('3000')" in llm.synthesis_prompt


def test_a_typed_line_rewritten_to_object_keys_uses_the_key_in_both_calls():
    from backend.services.object_repository_script import use_object_keys

    line = agent.playwright_line("fill", "#user", "bob", typed=True)

    assert use_object_keys(line, {"#user": "home.user"}) == (
        "await (await orx(page, 'home.user')).clear(); await (await orx(page, 'home.user')).pressSequentially('bob');"
    )


# ---------------------------------------------------------------- read only fields (AC-29, AC-30)


def _read_only(selector, value):
    return PageElement(
        ref="e1", role="textbox", name=selector, selector=selector, read_only=True, value=value, field=True,
    )


def test_a_read_only_field_is_checked_by_value_and_saved_as_to_have_value():
    page = _FakePage()
    page.values["#cc_type"] = "Hotel Creek"

    history, _, llm, _ = _record(
        [_decision("assert_text", "#cc_type", "Hotel Creek"), _decision("done")],
        elements=[_read_only("#cc_type", "Hotel Creek")], steps=["Verify Hotel Creek is listed"], page=page,
    )

    assert '"read_only":true' in llm.prompts[0] and '"value":"Hotel Creek"' in llm.prompts[0]
    assert 'An element with "read_only":true or "prefilled":true shows text the app wrote' in llm.prompts[0]
    assert history[0]["read_only"] is True
    assert history[0]["ts_playwright_code"] == "await expect(page.locator('#cc_type')).toHaveValue('Hotel Creek');"


def _prefilled(selector, value):
    return PageElement(ref="e1", role="textbox", name=selector, selector=selector, field=True, prefilled=True, value=value)


def test_a_prefilled_field_is_checked_by_value_and_saved_as_to_have_value():
    """Spec 0025, AC-29, AC-30: the Adactin hotel name."""
    page = _FakePage()
    page.values["#cc_type"] = "Hotel Creek"

    history, _, llm, _ = _record(
        [_decision("assert_text", "#cc_type", "Hotel Creek"), _decision("done")],
        elements=[_prefilled("#cc_type", "Hotel Creek")], steps=["Verify Hotel Creek is listed"], page=page,
    )

    assert '"prefilled":true' in llm.prompts[0] and '"value":"Hotel Creek"' in llm.prompts[0]
    assert history[0]["read_only"] is True
    assert history[0]["ts_playwright_code"] == "await expect(page.locator('#cc_type')).toHaveValue('Hotel Creek');"


def test_a_changed_prefilled_field_gives_no_value():
    page = _FakePage()
    page.values["#cc_type"] = "typed by someone"
    page.changed.add("#cc_type")

    history, _, llm, _ = _record(
        [_decision("assert_text", "#cc_type", "Hotel Creek"), _decision("done"), _decision("done")],
        elements=[_prefilled("#cc_type", "Hotel Creek")], steps=["Verify Hotel Creek is listed"], page=page,
    )

    assert history == []
    assert f'{_ref(llm.prompts[0], "#cc_type")} changed since the page loaded' in llm.prompts[1]
    assert "typed by someone" not in llm.prompts[1]


def test_a_fill_marks_its_field_as_typed_into():
    page = _FakePage()

    _record([_decision("fill", "#login", "Paris"), _decision("done")], page=page)

    assert page.marked == ["#login"]


def test_a_wrong_read_only_value_tells_the_model_what_the_field_holds():
    page = _FakePage()
    page.values["#cc_type"] = "Hotel Creek"

    with mock.patch.object(agent, "ACTION_TIMEOUT_MS", 300):
        history, _, llm, _ = _record(
            [_decision("assert_text", "#cc_type", "Hotel"), _decision("done"), _decision("done")],
            elements=[_read_only("#cc_type", "Hotel Creek")], steps=["Verify Hotel Creek is listed"], page=page,
        )

    assert history == []
    assert f'{_ref(llm.prompts[0], "#cc_type")} holds "Hotel Creek"' in llm.prompts[1]


def test_a_read_only_field_is_never_filled_and_an_editable_one_never_checked_by_text():
    page = _FakePage()
    page.values["#login"] = "typed secret"
    editable = PageElement(ref="e2", role="textbox", name="#login", selector="#login", field=True)

    history, _, llm, _ = _record(
        [
            _decision("fill", "#cc_type", "Other"), _decision("assert_text", "#login", "typed"),
            _decision("assert_visible", "#login"), _decision("done"),
        ],
        elements=[_read_only("#cc_type", "Hotel Creek"), editable], page=page,
    )

    assert "is read only; it can be checked, not filled" in llm.prompts[1]
    assert "is an editable field; check a message or a read only field instead" in llm.prompts[2]
    assert "typed secret" not in " ".join(llm.prompts)
    assert page.actions == [("assert_visible", "#login", None)]
    assert [entry["action"] for entry in history] == ["assert_visible"]


def test_single_llm_failure_retries_the_step():
    llm = _ScriptedLLM(
        [LLMServiceError("rate limited"), _decision("click", "#login"), _decision("done")],
        "import { test } from '@playwright/test';",
    )

    script, page, browser = _run(llm, ["Click login"])

    assert page.actions == [("click", "#login", None)]
    assert script.startswith("import")
    assert browser.closed


def test_step_raises_when_every_llm_call_fails():
    llm = _ScriptedLLM([LLMServiceError("Unauthorized")] * 6, "unused")

    with pytest.raises(LLMServiceError, match="step 1: every LLM call failed.*Unauthorized"):
        _run(llm, ["Click login"])
    assert llm.synthesis_prompt is None


def test_credentials_are_filled_live_but_never_sent_to_the_llm():
    llm = _ScriptedLLM(
        [
            _decision("fill", '[data-test="username"]', agent.USERNAME_PLACEHOLDER),
            _decision("done"),
        ],
        "import { test } from '@playwright/test';",
    )

    _, page, _ = _run(llm, ["Enter username"], username="real-user", password="s3cret!")

    assert page.actions == [("type", '[data-test="username"]', "real-user")]
    assert agent.USERNAME_PLACEHOLDER in llm.prompts[0]
    assert "process.env.TARGET_USERNAME" in llm.synthesis_prompt
    for prompt in llm.prompts + [llm.synthesis_prompt]:
        assert "real-user" not in prompt
        assert "s3cret!" not in prompt


def test_no_credential_rule_without_credentials():
    llm = _ScriptedLLM([_decision("done")], "import { test } from '@playwright/test';")

    _run(llm, ["Open page"])

    assert agent.USERNAME_PLACEHOLDER not in llm.prompts[0]
    assert agent.USERNAME_PLACEHOLDER not in llm.synthesis_prompt


def test_data_driven_template_records_sample_values_and_asks_for_markers():
    llm = _ScriptedLLM(
        [
            _decision("fill", '[data-test="username"]', "locked_user"),
            _decision("done"),
            _decision("done"),
            _decision("done"),  # the verify step is asked for an assertion once
        ],
        "import { test, expect } from '@playwright/test';\ntest('__TEST_DATA_ID__', async () => {});",
    )
    page = _FakePage()
    browser = _FakeBrowser(page)

    with mock.patch.object(agent, "async_playwright", lambda: _FakePlaywright(browser)), \
         mock.patch.object(agent, "extract_page", _fake_extract):
        script = asyncio.run(
            agent.generate_data_driven_template(
                "https://app.example.test/",
                ["Enter the username 'locked_user'"],
                "__TEST_DATA_ID__ [__TEST_TYPE__] Locked user is rejected",
                "The message 'User is locked' is shown",
                sample_data={"username": "locked_user"},
                markers={"username": "__TEST_DATA_01__"},
                llm=llm,
            )
        )

    assert script.startswith("import { test, expect }")
    # The steps run live with the sample values, then the expected result is verified live.
    assert page.actions == [("type", '[data-test="username"]', "locked_user")]
    assert 'Test Data for this run' in llm.prompts[0]
    assert '"username": "locked_user"' in llm.prompts[0]
    assert "Verify the expected result: The message 'User is locked' is shown" in llm.prompts[2]
    assert browser.closed
    # The synthesis asks for the marker in place of the recorded value.
    assert "Test Title (use verbatim, including its markers): __TEST_DATA_ID__ [__TEST_TYPE__]" in llm.synthesis_prompt
    assert "username: recorded value \"locked_user\" is replaced by '__TEST_DATA_01__'" in llm.synthesis_prompt
    assert '[data-test=\\"username\\"]' in llm.synthesis_prompt


def test_data_driven_template_reports_the_options_of_each_dropdown_it_picked_from():
    llm = _ScriptedLLM(
        [
            _decision("select_option", "#cc_type", "VISA"),
            _decision("done"),
            _decision("done"),
            _decision("done"),
        ],
        "import { test, expect } from '@playwright/test';\ntest('__TEST_DATA_ID__', async () => {});",
    )
    page = _FakePage()
    select_options = {}

    with mock.patch.object(agent, "async_playwright", lambda: _FakePlaywright(_FakeBrowser(page))), \
         mock.patch.object(agent, "extract_page", _fake_extract):
        asyncio.run(
            agent.generate_data_driven_template(
                "https://app.example.test/",
                ["Select the credit card type"],
                "__TEST_DATA_ID__ [__TEST_TYPE__] Pay",
                "The booking is confirmed",
                sample_data={"credit_card_type": "VISA"},
                markers={"credit_card_type": "__TEST_DATA_01__"},
                llm=llm,
                select_options=select_options,
            )
        )

    assert page.actions == [("select_option", "#cc_type", "VISA")]
    # Labels first, then values that differ from them; blanks dropped.
    assert select_options == {
        "#cc_type": ["Select Credit Card Type", "VISA", "Master Card", "MAST"],
    }


def test_data_driven_template_fills_vault_placeholders_and_passes_field_notes():
    llm = _ScriptedLLM(
        [
            _decision("fill", '[data-test="username"]', agent.USERNAME_PLACEHOLDER),
            _decision("done"),
            _decision("done"),
            _decision("done"),
            _decision("done"),  # the verify step is asked for an assertion once
        ],
        "import { test, expect } from '@playwright/test';\ntest('__TEST_DATA_ID__', async () => {});",
    )
    page = _FakePage()
    notes = "- __TEST_DATA_02__ (tags): a list of items joined with '; '"

    with mock.patch.object(agent, "async_playwright", lambda: _FakePlaywright(_FakeBrowser(page))), \
         mock.patch.object(agent, "extract_page", _fake_extract):
        asyncio.run(
            agent.generate_data_driven_template(
                "https://app.example.test/",
                ["Log in", "Add the tags"],
                "__TEST_DATA_ID__ [__TEST_TYPE__] Tag a ticket",
                "The ticket shows its tags",
                sample_data={"username": agent.USERNAME_PLACEHOLDER, "tags": "urgent; billing"},
                markers={"username": "__TEST_DATA_01__", "tags": "__TEST_DATA_02__"},
                llm=llm,
                username="real-user",
                password="s3cret!",
                field_notes=notes,
            )
        )

    # The placeholder recorded from the dataset is filled with the vault credential.
    assert page.actions == [("type", '[data-test="username"]', "real-user")]
    assert "act on each of them" in llm.prompts[0]
    assert notes in llm.synthesis_prompt
    assert "list joined with '; '" in llm.synthesis_prompt
    # The credential field keeps its marker, whose dataset value resolves to the vault.
    assert "use that field's marker instead" in llm.synthesis_prompt
    for prompt in llm.prompts + [llm.synthesis_prompt]:
        assert "real-user" not in prompt
        assert "s3cret!" not in prompt


def test_verification_step_must_record_an_assertion_before_done():
    llm = _ScriptedLLM(
        [_decision("done"), _decision("assert_visible", "#login"), _decision("done")],
        "import { test } from '@playwright/test';",
    )

    _, page, _ = _run(llm, ["Verify the user lands on the dashboard"])

    # The first done is sent back, so a check of the current page is recorded.
    assert "no assertion was recorded" in llm.prompts[1]
    assert page.actions == [("assert_visible", "#login", None)]
    assert '"action": "assert_visible"' in llm.synthesis_prompt


def test_verification_step_accepts_second_done_without_looping():
    llm = _ScriptedLLM(
        [_decision("done"), _decision("done")],
        "import { test } from '@playwright/test';",
    )

    _run(llm, [{"action": "Log in", "expected_result": "Dashboard is shown"}])

    assert len(llm.prompts) == 2


def test_action_steps_finish_on_first_done():
    llm = _ScriptedLLM(
        [_decision("done"), _decision("done")], "import { test } from '@playwright/test';"
    )

    _run(llm, ["Click login", {"action": "Open page", "expected_result": "N/A"}])

    assert len(llm.prompts) == 2
    assert all("no assertion was recorded" not in prompt for prompt in llm.prompts)


def test_synthesis_forbids_asserting_controls_from_earlier_pages():
    llm = _ScriptedLLM([_decision("done")], "import { test } from '@playwright/test';")

    _run(llm, ["Open page"])

    assert "Never assert that a control filled or clicked on an earlier page" in llm.synthesis_prompt


class _FactsLocator(_FakeLocator):
    async def evaluate(self, script, timeout=None):
        return self.page.facts.get(self.selector, {})


class _FactsPage(_FakePage):
    def __init__(self):
        super().__init__()
        self.valid_selectors = {"#nav_automobile", "label:has(#selectsilver)"}
        # Like the styled price radio: an empty label around a hidden input.
        self.facts = {
            "#nav_automobile": {"text": "Automobile"},
            "label:has(#selectsilver)": {
                "text": "",
                "control_id": "selectsilver",
                "control_type": "radio",
                "control_value": "Silver",
            },
        }

    def locator(self, selector):
        return _FactsLocator(self, selector)


class _SequencedLLM(_ScriptedLLM):
    def __init__(self, decisions, final_texts):
        super().__init__(decisions, None)
        self.final_texts = list(final_texts)
        self.synthesis_prompts = []

    def generate(self, *, system, user, **kwargs):
        self.synthesis_prompts.append(user)
        return self.final_texts.pop(0)


def _record_choice_template(llm):
    page = _FactsPage()
    with mock.patch.object(agent, "async_playwright", lambda: _FakePlaywright(_FakeBrowser(page))), \
         mock.patch.object(agent, "extract_page", _fake_extract):
        script = asyncio.run(
            agent.generate_data_driven_template(
                "https://app.example.test/",
                ["Click Automobile", "Select the Silver price option"],
                "__TEST_DATA_ID__ [__TEST_TYPE__] Quote",
                "The quote is sent",
                sample_data={"pricing_tier": "Silver"},
                markers={"pricing_tier": "__TEST_DATA_01__"},
                llm=llm,
            )
        )
    return script


_CHOICE_DECISIONS = [
    _decision("click", "#nav_automobile"),
    _decision("done"),
    _decision("click", "label:has(#selectsilver)"),
    _decision("done"),
    # The appended "Verify the expected result" step: its first done is sent
    # back to ask for an assertion, and the second is accepted.
    _decision("done"),
    _decision("done"),
]


def test_template_trace_records_what_a_clicked_choice_carries():
    full = (
        "import { test, expect } from '@playwright/test';\n"
        "test('t', async ({ page }) => { await page.locator('#nav_automobile').click();\n"
        "await page.locator(\"label:has(input[value='__TEST_DATA_01__'])\").click(); });"
    )
    llm = _SequencedLLM(_CHOICE_DECISIONS, [full])

    assert _record_choice_template(llm) == full
    prompt = llm.synthesis_prompts[0]
    # The empty label's hidden input value is what ties it to the data value.
    assert '"control_value": "Silver"' in prompt
    assert '"text": "Automobile"' in prompt
    assert "never select it by text" in prompt
    assert "Never replace it with a URL the trace reached later" in prompt
    assert len(llm.synthesis_prompts) == 1


def test_template_that_drops_a_verified_click_is_regenerated_once():
    dropped = (
        "import { test, expect } from '@playwright/test';\n"
        "test('t', async ({ page }) => {\n"
        "await page.locator(\"label:has(input[value='__TEST_DATA_01__'])\").click(); });"
    )
    full = dropped.replace("{\n", "{ await page.locator('#nav_automobile').click();\n", 1)
    llm = _SequencedLLM(_CHOICE_DECISIONS, [dropped, full])

    assert _record_choice_template(llm) == full
    assert len(llm.synthesis_prompts) == 2
    assert "left out these verified clicks from the trace: #nav_automobile" in llm.synthesis_prompts[1]
    # The data-valued choice may be rewritten with a marker, so it is never demanded verbatim.
    assert "label:has(#selectsilver)" not in llm.synthesis_prompts[1].split("REJECTED")[1]


def test_missing_trace_clicks_ignores_quote_style_and_data_valued_selectors():
    history = [
        {"action": "click", "selector": 'a[href="quote.php"]'},
        {"action": "click", "selector": "label:has(#selectsilver)"},
        {"action": "fill", "selector": "#name"},
    ]
    script = "await page.locator(\"a[href='quote.php']\").click();"

    assert agent._missing_trace_clicks(script, history, {"tier": "Silver"}) == []
    assert agent._missing_trace_clicks("", history, {"tier": "Silver"}) == ['a[href="quote.php"]']


# ---------------------------------------------------------- object repository keys

_LOGIN_SCRIPT = "\n".join([
    "import { test, expect } from '@playwright/test';",
    "test('Login', async ({ page }) => {",
    "  await page.locator('[data-test=\"username\"]').fill(process.env.TARGET_USERNAME!);",
    "  await page.locator('#login').click();",
    "});",
])


def _resolver(keys):
    async def resolve(page, selector):
        return keys.get(selector)

    return resolve


def test_stored_elements_are_written_as_object_repository_keys():
    llm = _ScriptedLLM(
        [
            _decision("fill", '[data-test="username"]', "standard_user"),
            _decision("click", "#login"),
            _decision("done"),
        ],
        _LOGIN_SCRIPT,
    )

    script, _, _ = _run(
        llm, ["Log in"], object_resolver=_resolver({'[data-test="username"]': "home.username"})
    )

    assert "(await orx(page, 'home.username')).fill(process.env.TARGET_USERNAME!)" in script
    # An element the repository doesn't store keeps its verified selector.
    assert "page.locator('#login').click()" in script
    # The model never sees keys or orx; only the finished script changes.
    assert "orx" not in llm.synthesis_prompt and "home.username" not in llm.synthesis_prompt


def test_a_failing_resolver_keeps_raw_selectors_and_recording_goes_on():
    async def broken(page, selector):
        raise RuntimeError("lookup failed")

    llm = _ScriptedLLM(
        [_decision("fill", '[data-test="username"]', "standard_user"), _decision("click", "#login"), _decision("done")],
        _LOGIN_SCRIPT,
    )

    script, page, _ = _run(llm, ["Log in"], object_resolver=broken)

    assert script == _LOGIN_SCRIPT
    assert [action for action, _, _ in page.actions] == ["type", "click"]


def test_a_failed_action_records_no_key():
    looked_up = []

    async def resolve(page, selector):
        looked_up.append(selector)
        return {"#missing": "home.missing", "#login": "home.login"}[selector]

    llm = _ScriptedLLM(
        [_decision("click", "#missing"), _decision("click", "#login"), _decision("done")],
        "await page.locator('#login').click();",
    )

    script, _, _ = _run(
        llm, ["Log in"], object_resolver=resolve
    )

    assert script == "await (await orx(page, 'home.login')).click();"
    assert looked_up == ["#missing", "#login"]


def test_a_selector_matched_to_two_keys_stays_raw():
    keys = agent._SelectorKeys()
    keys.add("#menu", "home.menu")
    keys.add("#menu", "inventory_html.menu")
    keys.add("#menu", "home.menu")
    keys.add("#login", "home.login")

    script = keys.apply("await page.locator('#menu').click();\nawait page.locator('#login').click();")

    assert script == "await page.locator('#menu').click();\nawait (await orx(page, 'home.login')).click();"


# ---------------------------------------------------------- the written script keeps to the recording


def test_a_script_that_invents_a_locator_is_written_again():
    invented = "import { test } from '@playwright/test';\nawait expect(page.locator('.error')).toBeVisible();"
    good = "import { test } from '@playwright/test';\nawait page.locator(\"#login\").click();"
    llm = _SequencedLLM([_decision("click", "#login"), _decision("done")], [invented, good])

    script, _, _ = _run(llm, ["Click login"])

    assert script == good
    assert "locators that are not in the trace: locator(.error)" in llm.synthesis_prompts[1]


def test_the_recording_is_written_out_when_the_llm_keeps_inventing_locators():
    invented = "await page.getByText('Sign in').click();"
    llm = _SequencedLLM(
        [_decision("click", "#login"), _decision("done"), _decision("assert_visible", "#cc_type"), _decision("done")],
        [invented, invented],
    )

    script, _, _ = _run(llm, ["Click login", "Verify the card form is shown"])

    assert "getByText" not in script
    assert script.index("page.goto") < script.index("page.locator('#login').click()")
    assert "await expect(page.locator('#cc_type')).toBeVisible();" in script
    assert script.endswith("});") and "throw" not in script


def test_a_step_that_could_not_be_checked_makes_the_script_fail():
    llm = _ScriptedLLM(
        [_decision("click", "#login"), _decision("done"), *[_decision("assert_visible", "#missing")] * 6],
        "import { test } from '@playwright/test';\ntest('Login', async ({ page }) => {\n"
        "  await page.locator('#login').click();\n});",
    )

    script, _, _ = _run(llm, ["Click login", "Verify it's shown"])

    # Left out, the script would pass without checking anything.
    assert script.endswith(
        "  throw new Error('Could not be recorded on the live page: step 2, Verify it\\'s shown');\n});"
    )


def test_live_script_records_its_prompt_versions():
    """Spec 0017, AC-2: the live verified script names the prompts that wrote it."""
    from backend.services.ai_provenance import collect_provenance, note_llm_call, prompt_version

    class _AnsweringLLM(_ScriptedLLM):
        def generate(self, **kwargs):
            note_llm_call("generation", "fake-model")
            return super().generate(**kwargs)

    llm = _AnsweringLLM(
        [_decision("click", "#login"), _decision("done")],
        "import { test } from '@playwright/test';",
    )
    with collect_provenance() as record:
        _run(llm, ["Click login"])

    assert record.result().prompts == [
        f"script_generator_agent/step@{prompt_version(agent._STEP_RULES)}",
        f"script_generator_agent/system@{prompt_version(agent._SYSTEM_PROMPT)}",
    ]
    # The step prompt still carries the rules the LLM follows.
    assert agent._STEP_RULES in llm.prompts[0]


def test_a_framed_element_is_proven_only_with_its_whole_frame_chain():
    """Spec 0025, AC-4: the recorded frame path is part of the locator."""
    from backend.agents.script_generator_agent import _invented_locators, playwright_line

    history = [
        {"selector": "#pay", "frame": ["#payment"], "action": "click"},
        {"selector": "#top", "action": "click"},
    ]
    written = playwright_line("click", "#pay", frame=["#payment"])
    assert written == "await page.frameLocator('#payment').locator('#pay').click();"

    assert _invented_locators(f"{written}\nawait page.locator('#top').click();", history) == []
    assert _invented_locators("await page.frameLocator('#other').locator('#pay').click();", history) == [
        "frameLocator(#other)"
    ]
    # The framed selector alone, on the main page, was never proven.
    assert _invented_locators("await page.locator('#pay').click();", history) == ["locator(#pay)"]
