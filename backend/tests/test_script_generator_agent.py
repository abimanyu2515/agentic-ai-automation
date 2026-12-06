import asyncio
import unittest.mock as mock

import pytest

from backend.agents import script_generator_agent as agent
from backend.agents.script_generator_agent import AgentDecision, generate_accurate_test_script
from backend.services.llm import LLMServiceError


class _FakeLocator:
    def __init__(self, page, selector):
        self.page = page
        self.selector = selector

    @property
    def first(self):
        return self

    async def fill(self, value, timeout):
        if self.selector not in self.page.valid_selectors:
            raise TimeoutError(f"Timeout waiting for {self.selector}")
        self.page.actions.append(("fill", self.selector, value))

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

    async def evaluate(self, script):
        # [label, value] pairs, as the option reader's script returns them.
        return self.page.options.get(self.selector, [])


class _FakePage:
    url = "https://app.example.test/"

    def __init__(self):
        self.valid_selectors = {'[data-test="username"]', "#login", "#cc_type"}
        self.actions = []
        self.visited = None
        self.options = {
            "#cc_type": [["Select Credit Card Type", ""], ["VISA", "VISA"], ["Master Card", "MAST"]],
        }

    async def goto(self, url, **kwargs):
        self.visited = url

    async def wait_for_timeout(self, ms):
        return None

    def locator(self, selector):
        return _FakeLocator(self, selector)


class _FakeBrowser:
    def __init__(self, page):
        self.page = page
        self.closed = False

    async def new_context(self):
        return self

    async def new_page(self):
        return self.page

    async def close(self):
        self.closed = True


class _FakePlaywright:
    def __init__(self, browser):
        self.chromium = self
        self.browser = browser

    async def launch(self, headless):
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
        return response_model(**decision)

    def generate(self, *, system, user, **kwargs):
        self.synthesis_prompt = user
        return self.final_text


async def _fake_page_state(page):
    return {"aria_snapshot": "- textbox", "interactive_elements": [{"recommendedSelector": "#login"}]}


def _decision(action, selector="", value=None):
    return {
        "action": action,
        "selector": selector,
        "value": value,
        "ts_playwright_code": f"await page.locator('{selector}').{action}();",
        "reasoning": "test",
    }


def _run(llm, steps, **kwargs):
    page = _FakePage()
    browser = _FakeBrowser(page)
    with mock.patch.object(agent, "async_playwright", lambda: _FakePlaywright(browser)), \
         mock.patch.object(agent, "extract_page_state", _fake_page_state):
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
        ("fill", '[data-test="username"]', "standard_user"),
        ("click", "#login", None),
    ]
    assert browser.closed
    # The failed locator's error is fed back on the retry.
    assert "LAST ACTION FAILED WITH ERROR" in llm.prompts[3]
    assert "Timeout waiting for #missing" in llm.prompts[3]
    # Only verified selectors reach the synthesis trace.
    assert "#missing" not in llm.synthesis_prompt
    assert "#login" in llm.synthesis_prompt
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
         mock.patch.object(agent, "extract_page_state", _fake_page_state), \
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
        AgentDecision(**_decision("hover", "#x"))


def test_agent_decision_accepts_done_without_selector():
    # Many models send null or omit selector when a step is finished.
    assert AgentDecision(action="done", selector=None).selector is None
    assert AgentDecision(action="done").ts_playwright_code == ""


def test_action_without_selector_is_fed_back_as_error():
    llm = _ScriptedLLM(
        [{"action": "click", "selector": None}, _decision("click", "#login"), _decision("done")],
        "import { test } from '@playwright/test';",
    )

    _, page, _ = _run(llm, ["Click login"])

    assert page.actions == [("click", "#login", None)]
    assert 'Action "click" needs a selector' in llm.prompts[1]


def test_step_calls_use_longer_timeout_and_compact_context():
    llm = _ScriptedLLM([_decision("done")], "import { test } from '@playwright/test';")

    _run(llm, ["Open page"])

    assert llm.timeouts == [agent.STEP_LLM_TIMEOUT]
    assert '{"recommendedSelector":"#login"}' in llm.prompts[0]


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

    assert page.actions == [("fill", '[data-test="username"]', "real-user")]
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
         mock.patch.object(agent, "extract_page_state", _fake_page_state):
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
    assert page.actions == [("fill", '[data-test="username"]', "locked_user")]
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
         mock.patch.object(agent, "extract_page_state", _fake_page_state):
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
         mock.patch.object(agent, "extract_page_state", _fake_page_state):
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
    assert page.actions == [("fill", '[data-test="username"]', "real-user")]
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
         mock.patch.object(agent, "extract_page_state", _fake_page_state):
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
    assert [action for action, _, _ in page.actions] == ["fill", "click"]


def test_a_failed_action_records_no_key():
    llm = _ScriptedLLM(
        [_decision("click", "#missing"), _decision("click", "#login"), _decision("done")],
        "await page.locator('#missing').click();\nawait page.locator('#login').click();",
    )

    script, _, _ = _run(
        llm, ["Log in"], object_resolver=_resolver({"#missing": "home.missing", "#login": "home.login"})
    )

    assert script == "await page.locator('#missing').click();\nawait (await orx(page, 'home.login')).click();"


def test_a_selector_matched_to_two_keys_stays_raw():
    keys = agent._SelectorKeys()
    keys.add("#menu", "home.menu")
    keys.add("#menu", "inventory_html.menu")
    keys.add("#menu", "home.menu")
    keys.add("#login", "home.login")

    script = keys.apply("await page.locator('#menu').click();\nawait page.locator('#login').click();")

    assert script == "await page.locator('#menu').click();\nawait (await orx(page, 'home.login')).click();"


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
