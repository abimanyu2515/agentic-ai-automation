"""Messages that disappear before a step can check them (spec 0025, AC-21 to AC-25).

The recording tests launch Chromium against a small local site, so they skip
when no browser is installed. The tests of the script order need no browser.
"""

import asyncio
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from backend.agents import script_generator_agent as agent
from backend.services import agent_activity
from backend.services.message_watcher import MessageWatcher
from backend.services.vanished_checks import ScriptValues, VanishedChecks

# show(text, ms) adds a message and removes it again.
_SCRIPT = """<script>
  const show = (text, ms, cls = 'toast') => {
    const el = document.createElement('div');
    el.className = cls; el.textContent = text; document.body.append(el);
    setTimeout(() => el.remove(), ms);
  };
</script>"""

_PAGES = {
    "/": f"""{_SCRIPT}<h1>Shop</h1>
      <button id="add" onclick="show('Added to cart', 1500)">Add to cart</button>
      <button id="flash" onclick="show('Coupon applied', 400)">Apply coupon</button>
      <button id="load" onclick="show('Loading...', 1500, 'spinner')">Reload list</button>
      <button id="broken" style="position:relative" onclick="show('Never recorded', 1500)">Broken</button>
      <button id="leave" onclick="show('Order saved', 5000); setTimeout(() => location.href = '/next', 1500)">Save order</button>
      <button id="slow" onclick="show('Order flashed', 400); setTimeout(() => location.href = '/slow', 500)">Slow order</button>
      <input id="note" aria-label="Note">""",
    "/next": "<h1>Orders</h1><button id='other'>Other</button>",
    "/slow": "<h1>Orders</h1>",
    "/welcome": f"{_SCRIPT}<h1>Home</h1><script>show('Welcome back', 1500, 'alert')</script><button id='go'>Go</button>",
}


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/slow":
            time.sleep(1.5)
        body = _PAGES.get(self.path, "").encode()
        self.send_response(200 if body else 404)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def site():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


class _SlowLLM:
    """Scripted decisions. Each names its element, and can wait first, as a real model does."""

    def __init__(self, decisions, scripts=("",)):
        self.decisions, self.scripts = list(decisions), list(scripts)
        self.prompts, self.synthesis = [], []

    def structured_generate(self, *, user, response_model, **kwargs):
        self.prompts.append(user)
        action, name, value, wait = (*self.decisions.pop(0), None, None, 0)[:4]
        time.sleep(wait or 0)
        ref = name
        if name and not name.startswith("ref:"):
            found = [item for item in _listed(user) if item.get("name") == name]
            ref = found[-1]["ref"] if found else "missing"
        return response_model(action=action, element_ref=(ref or "").removeprefix("ref:") or None, value=value)

    def generate(self, *, system, user, **kwargs):
        self.synthesis.append(user)
        return self.scripts.pop(0)


def _listed(prompt):
    return [json.loads(line) for line in prompt.splitlines() if line.startswith('{"ref"')]


def _gone(prompt):
    return [item["name"] for item in _listed(prompt) if item.get("gone")]


def _record(url, steps, decisions, **kwargs):
    """The recorded trace, the LLM, and the activity notes."""
    llm, notes = _SlowLLM(decisions), []
    token = agent_activity._sink.set(lambda name, message, ai: notes.append(message))
    try:
        trace = asyncio.run(agent._record_verified_trace(url, steps, "Shop", llm, None, None, **kwargs))
    except Exception as exc:
        if "Executable doesn't exist" in str(exc):  # pragma: no cover - depends on the machine
            pytest.skip("Chromium is not available")
        raise
    finally:
        agent_activity._sink.reset(token)
    return trace, llm, notes


def _shape(trace):
    return [(entry["action"], entry["step_number"], bool(entry.get("vanished"))) for entry in trace]


# ---------------------------------------------------------------- recording


def test_a_message_that_went_is_checked_from_a_later_step(site):
    keys = agent._SelectorKeys()
    trace, llm, _ = _record(
        site,
        ["Click Add to cart", "Verify the page heading", "Verify the Added to cart message"],
        [
            ("click", "Add to cart"),
            ("done", None, None, 2),
            ("assert_visible", "Shop"), ("done",),
            ("click", "Added to cart"),
            ("assert_text", "Added to cart", "Removed from cart"),
            ("assert_text", "Added to cart", "Added  to cart"), ("done",),
        ],
        selector_keys=keys,
    )

    # It goes before the ordinary check, with the step of the action that showed it.
    assert _shape(trace) == [("click", 1, False), ("assert_text", 1, True), ("assert_visible", 2, False)]
    assert trace[1]["checked_in_step"] == 3 and trace[1]["step_goal"] == "Click Add to cart"
    assert "toContainText('Added  to cart');" in trace[1]["ts_playwright_code"]
    assert "can only be checked" in llm.prompts[5]
    assert 'but it showed "Added to cart"' in llm.prompts[6]
    assert trace[1]["selector"] in keys.ambiguous


def test_a_new_action_ends_the_offer(site):
    _, llm, _ = _record(
        site, ["Click Add to cart", "Enter a note about the cart"],
        [("click", "Add to cart"), ("done", None, None, 2), ("fill", "Note", "hello"), ("done",)],
    )

    assert _gone(llm.prompts[2]) == ["Added to cart"]
    assert _gone(llm.prompts[3]) == []
    assert "hello" not in json.dumps(_listed(llm.prompts[3]))


def test_a_message_shown_just_before_the_page_moves_on_is_offered_on_the_next_page(site):
    trace, llm, _ = _record(
        site, ["Click Save order", "Verify the order was saved"],
        [("click", "Save order"), ("done", None, None, 2), ("assert_visible", "Order saved"), ("done",)],
    )

    assert "/next" in llm.prompts[2]
    assert _shape(trace) == [("click", 1, False), ("assert_visible", 1, True)]
    assert trace[1]["url"] == f"{site}/"


@pytest.mark.parametrize("button,message", [("Apply coupon", "Coupon applied"), ("Slow order", "Order flashed")])
def test_a_flash_is_not_offered_and_the_panel_says_it_was_too_brief(site, button, message):
    _, llm, notes = _record(
        site, [f"Click {button}", f"Verify the {message} message"],
        [("click", button), ("done", None, None, 1), ("done",), ("done",)],
    )

    assert all(_gone(prompt) == [] for prompt in llm.prompts)
    assert any("too brief to check (shown for 0." in note for note in notes)


def test_other_text_is_offered_only_when_the_step_names_it(site):
    _, llm, _ = _record(
        site, ["Click Reload list", "Verify the heading", "Verify the Loading text"],
        [("click", "Reload list"), ("done", None, None, 2), ("assert_visible", "Shop"), ("done",),
         ("assert_visible", "Loading..."), ("done",)],
    )

    assert _gone(llm.prompts[2]) == []
    assert _gone(llm.prompts[4]) == ["Loading..."]


def test_a_check_that_passed_while_the_message_showed_moves_behind_its_action(site):
    trace, _, _ = _record(
        site, ["Click Add to cart", "Verify the heading and the message", "Enter a note"],
        [
            ("click", "Add to cart"), ("done",),
            ("assert_visible", "Shop"), ("assert_visible", "Added to cart"), ("done", None, None, 2),
            ("fill", "Note", "x"), ("done",),
        ],
    )

    assert _shape(trace) == [
        ("click", 1, False), ("assert_visible", 1, True), ("assert_visible", 2, False), ("fill", 3, False),
    ]


def test_a_message_that_goes_while_the_model_decides_is_still_checked(site):
    trace, llm, _ = _record(
        site, ["Click Add to cart and verify the message"],
        [("click", "Add to cart"), ("assert_visible", "Added to cart", None, 2), ("done",)],
    )

    assert _gone(llm.prompts[1]) == []
    assert _shape(trace) == [("click", 1, False), ("assert_visible", 1, True)]


def test_a_message_of_the_first_page_load_is_checked_first(site):
    trace, _, _ = _record(
        f"{site}/welcome", ["Click Go", "Verify the heading"],
        [("show_more", None, None, 2), ("assert_visible", "Welcome back"), ("click", "Go"), ("done",),
         ("assert_visible", "Home"), ("done",)],
    )

    assert _shape(trace)[:2] == [("assert_visible", 1, True), ("click", 1, False)]


def test_a_refused_click_keeps_the_offer_and_a_failed_one_ends_it_for_what_follows(site, monkeypatch):
    real = agent.execute_live_playwright_action

    async def failing(page, action, element, value=None, on_sent=None, typed_marks=None):
        await real(page, action, element, value, on_sent, typed_marks)
        if element.name == "Broken":
            raise TimeoutError("the click did not finish")

    monkeypatch.setattr(agent, "execute_live_playwright_action", failing)
    _, llm, _ = _record(
        site, ["Click Add to cart, then Broken"],
        [("click", "Add to cart"), ("click", "ref:e1", None, 2), ("click", "Broken"), ("show_more", None, None, 2), ("done",)],
    )

    assert "from an earlier list" in llm.prompts[2]
    assert _gone(llm.prompts[2]) == ["Added to cart"]
    # "Never recorded" followed a click the script will not contain.
    assert _gone(llm.prompts[4]) == ["Added to cart"]


def test_a_watcher_that_cannot_start_leaves_one_note_and_recording_goes_on(site, monkeypatch):
    async def broken(self, context):
        self._fail("could not start")

    monkeypatch.setattr(MessageWatcher, "attach", broken)
    trace, _, notes = _record(site, ["Click Add to cart"], [("click", "Add to cart"), ("done",)])

    assert _shape(trace) == [("click", 1, False)]
    assert sum("short messages are not remembered" in note for note in notes) == 1


# ---------------------------------------------------------------- what the page sends


def _watcher():
    watcher = MessageWatcher(min_visible_ms=1000)
    watcher.action_recorded(1000, 2000)
    watcher._take({"doc": "d", "hello": True})
    return watcher


def _sighting(number=1, text="Saved", start=1500, end=4000, **more):
    return {"id": number, "kind": "message", "text": text, "url": "", "start": start, "seen": start, "end": end, **more}


@pytest.mark.parametrize("junk", [
    None, 5, [], {"doc": 5}, {"doc": "d", "sightings": "x", "live": 3}, {"doc": "d", "sightings": [None, {"kind": []}]},
    {"doc": "d", "sightings": [_sighting(start=float("nan"))]},
    {"doc": "d", "sightings": [_sighting(text=5)]}, {"doc": "d", "sightings": [_sighting(start="1")]},
    {"doc": "d", "live": [[{}, 1], [1]]},
])
def test_reports_of_the_wrong_shape_are_ignored(junk):
    watcher = _watcher()
    watcher._take(junk)
    assert watcher._current() == []


def test_sightings_are_limited_and_messages_outlive_other_text():
    watcher = _watcher()
    watcher._take({"doc": "d", "sightings": [_sighting(0, "m" * 999)]})
    for number in range(1, 80):
        watcher._take({"doc": "d", "sightings": [{**_sighting(number, f"text {number}"), "kind": "text"}]})

    kept = watcher._current()
    assert len(kept) == 50
    assert [len(one.text) for one in kept if one.kind == "message"] == [300]


def test_only_messages_within_ten_seconds_of_the_action_count():
    watcher = _watcher()
    watcher._take({"doc": "d", "sightings": [
        _sighting(1, "before", 900), _sighting(2, "in time", 12_000, 14_000), _sighting(3, "late", 12_001, 14_000),
    ]})

    assert [one.text for one in watcher._current()] == ["in time"]


def test_leaving_the_page_ends_a_message_when_it_was_last_seen():
    watcher = _watcher()
    watcher._take({"doc": "d", "sightings": [_sighting(end=None)], "live": [[1, 1900]]})
    watcher._take({"doc": "next", "hello": True})

    assert watcher._current()[0].shown_ms == 400


# ---------------------------------------------------------------- the written script


def _entry(action, selector, value=None, **more):
    return {
        "step_number": 1, "step_goal": "", "url": "", "action": action, "selector": selector, "value": value,
        "ts_playwright_code": agent.playwright_line(action, selector, value, more.get("timeout_ms")), **more,
    }


_CLICK = _entry("click", "#add")
_NEXT = _entry("click", "#next")
_TOAST = _entry("assert_visible", ".toast", vanished=True, message_started_at=1)
_CHECK = "await expect(page.locator('.toast')).toBeVisible();"


def _checks(history, goto="await page.goto('https://x.test/'", values=None):
    return VanishedChecks(history, goto, agent._vanished_line, values)


def _script(*lines, goto="await page.goto('https://x.test/');"):
    return "\n".join([
        "import { test, expect } from '@playwright/test';", "", "test('t', async ({ page }) => {",
        *(f"  {line}" for line in (goto, *lines)), "});",
    ])


def test_a_check_in_place_is_accepted_with_comments_logs_and_other_quotes():
    checks = _checks([_CLICK, _TOAST, _NEXT])
    script = _script(
        'await page.locator("#add").click(); // add it', "// --- Step 2: it's shown ---", "console.log('a; b');",
        "await expect(", '    page.locator(".toast"),', "  ).toBeVisible();", "await page.locator('#next').click();",
    )

    assert checks.problems(script) == []
    assert checks.place(script) == script


def test_a_check_after_a_later_click_is_moved_and_nothing_else_changes():
    checks = _checks([_CLICK, _TOAST, _NEXT])
    click, following = "await page.locator('#add').click();", "await page.locator('#next').click();"
    script = _script(click, following, _CHECK, "// end")

    assert "directly after `await page.locator('#add').click();`" in checks.problems(script)[0]
    assert checks.place(script) == _script(click, _CHECK, following, "// end")


def test_a_check_that_was_left_out_is_put_back():
    script = _script("await page.locator('#add').click();", "await page.locator('#next').click();")

    assert _checks([_CLICK, _TOAST, _NEXT]).place(script) == _script(
        "await page.locator('#add').click();", _CHECK, "await page.locator('#next').click();"
    )


def test_a_rewritten_copy_of_the_check_is_removed():
    script = _script(
        "const toast = page.locator('.toast');", "await page.locator('#add').click();",
        "await page.locator('#next').click();", "await expect(toast).toBeVisible();",
        "await expect(page.locator('.toast'), 'shown').toHaveText('Added');",
    )

    assert _checks([_CLICK, _TOAST, _NEXT]).place(script) == _script(
        "const toast = page.locator('.toast');", "await page.locator('#add').click();", _CHECK,
        "await page.locator('#next').click();",
    )


def test_the_same_line_twice_is_matched_by_its_occurrence():
    checks = _checks([_CLICK, dict(_CLICK), _TOAST])
    click = "await page.locator('#add').click();"

    assert checks.problems(_script(click, _CHECK, click))
    assert checks.place(_script(click, _CHECK, click)) == _script(click, click, _CHECK)
    # One click too few: the action can't be told, so its line counts as not found.
    assert checks.place(_script(click, _CHECK)) is None


def test_an_ordinary_check_of_the_same_element_stays():
    ordinary = _entry("assert_visible", ".toast")
    checks = _checks([_NEXT, ordinary, _CLICK, _TOAST])
    before, click = ["await page.locator('#next').click();", _CHECK], "await page.locator('#add').click();"

    assert checks.problems(_script(*before, click, _CHECK)) == []
    assert checks.place(_script(*before, click, "await page.reload();", _CHECK)) == _script(
        *before, click, _CHECK, "await page.reload();"
    )


def test_a_first_page_message_follows_goto_in_either_kind_of_script():
    assert _checks([_TOAST, _CLICK]).place(_script("await page.locator('#add').click();")) == _script(
        _CHECK, "await page.locator('#add').click();"
    )
    goto = "await page.goto(BASE_URL);"
    template = _checks([_TOAST, _CLICK], "await page.goto(BASE_URL", ScriptValues())
    assert template.place(_script("await page.locator('#add').click();", goto=goto)) == _script(
        _CHECK, "await page.locator('#add').click();", goto=goto
    )


def test_several_checks_of_one_action_keep_the_recorded_order():
    late = _entry("assert_text", "#status", "Done", vanished=True, message_started_at=9, timeout_ms=15000)
    checks = _checks([_CLICK, _TOAST, late])
    second = "await expect(page.locator('#status')).toContainText('Done', { timeout: 15000 });"
    click = "await page.locator('#add').click();"

    assert checks.problems(_script(click, second, _CHECK))
    assert checks.place(_script(click, second, _CHECK)) == _script(click, _CHECK, second)


def test_code_inside_blocks_and_regular_expressions_is_read_right():
    script = _script(
        "await expect(page).toHaveURL(/it's\\/[/(]x/);",
        "for (const item of ['a']) {", "  console.log(item);", "}",
        "await test.step('add', async () => {", "  await page.locator('#add').click();", "});", _CHECK,
    )

    placed = _checks([_CLICK, _TOAST]).place(script)
    assert "    await page.locator('#add').click();\n    " + _CHECK + "\n  });" in placed
    assert placed.count(_CHECK) == 1


def test_a_template_is_compared_and_written_with_markers():
    values = ScriptValues.of(
        {"item": "Blue Top", "same": "Blue Top", "size": "M", "who": "tom"},
        {"item": "__TEST_DATA_01__", "same": "__TEST_DATA_02__", "size": "__TEST_DATA_03__", "who": "__TEST_DATA_04__"},
    )
    fill = _entry("fill", "#size", "M")
    pick = _entry("click", 'a:text-is("Blue Top")')
    toast = _entry("assert_text", ".toast", "Blue Top added for customer", vanished=True, message_started_at=1)
    checks = _checks([fill, pick, toast, _NEXT], "await page.goto(BASE_URL", values)
    lines = ["await page.locator('#size').fill('__TEST_DATA_03__');", "await page.locator(`a:text-is(\"__TEST_DATA_02__\")`).click();"]
    last = "await page.locator('#next').click();"

    placed = checks.place(_script(*lines, last, goto="await page.goto(BASE_URL);"))

    # "tom" inside "customer" is a coincidence, so it stays.
    check = "await expect(page.locator('.toast')).toContainText('__TEST_DATA_01__ added for customer');"
    assert placed == _script(*lines, check, last, goto="await page.goto(BASE_URL);")
    assert checks.place(_script(last, goto="await page.goto(BASE_URL);")) is None


def test_a_template_reads_a_vault_login_as_its_marker():
    values = ScriptValues.of({"user": agent.USERNAME_PLACEHOLDER}, {"user": "__TEST_DATA_01__"})
    checks = _checks([_entry("fill", "#user", agent.USERNAME_PLACEHOLDER), _TOAST], values=values)

    for value in ("'__TEST_DATA_01__'", "process.env.TARGET_USERNAME!", "process.env.TARGET_USERNAME as string"):
        assert checks.problems(_script(f"await page.locator('#user').fill({value});", _CHECK)) == []


# ---------------------------------------------------------------- typed actions (AC-28)


def _typed(selector, value):
    return {
        **_entry("fill", selector, value), "typed": True,
        "ts_playwright_code": agent.playwright_line("fill", selector, value, typed=True),
    }


_ENGINE = _typed("#engine", "3000")
_RANGE = _entry("assert_text", ".error", "Must be a number", vanished=True, message_started_at=1)
_RANGE_CHECK = "await expect(page.locator('.error')).toContainText('Must be a number');"
_CLEAR = "await page.locator('#engine').clear();"
_TYPE = "await page.locator('#engine').pressSequentially('3000');"
_NEXT_LINE = "await page.locator('#next').click();"


def test_a_typed_action_is_found_by_its_typing_statement_on_one_line_or_two():
    checks = _checks([_ENGINE, _RANGE, _NEXT])
    split = _script(_CLEAR, _TYPE, _RANGE_CHECK, _NEXT_LINE)

    assert _ENGINE["ts_playwright_code"] == f"{_CLEAR} {_TYPE}"
    assert checks.problems(_script(f"{_CLEAR} {_TYPE}", _RANGE_CHECK, _NEXT_LINE)) == []
    assert checks.problems(split) == []
    # After a later click, or between the clear and the typing, the check is moved behind the typing.
    assert checks.place(_script(_CLEAR, _TYPE, _NEXT_LINE, _RANGE_CHECK)) == split
    assert checks.problems(_script(_CLEAR, _RANGE_CHECK, _TYPE, _NEXT_LINE))
    assert checks.place(_script(_CLEAR, _RANGE_CHECK, _TYPE, _NEXT_LINE)) == split


def test_a_clear_is_never_taken_for_a_copy_or_a_misplaced_line():
    checks = _checks([_ENGINE, _RANGE, _typed("#engine", "12"), _NEXT])
    script = _script(_CLEAR, _TYPE, _RANGE_CHECK, _CLEAR, "await page.locator('#engine').pressSequentially('12');", _NEXT_LINE)

    assert checks.problems(script) == []
    assert checks.place(script) == script


def test_a_template_types_its_marker_and_keeps_the_check_after_it():
    values = ScriptValues.of({"engine": "3000"}, {"engine": "__TEST_DATA_01__"})
    checks = _checks([_ENGINE, _RANGE, _NEXT], "await page.goto(BASE_URL", values)
    goto = "await page.goto(BASE_URL);"
    typed = (
        "await page.locator('#engine').clear(); "
        "await page.locator('#engine').pressSequentially('__TEST_DATA_01__');"
    )

    assert checks.problems(_script(typed, _RANGE_CHECK, _NEXT_LINE, goto=goto)) == []
    assert checks.place(_script(typed, _NEXT_LINE, _RANGE_CHECK, goto=goto)) == _script(
        typed, _RANGE_CHECK, _NEXT_LINE, goto=goto
    )


# ---------------------------------------------------------------- both writers use the check


def _write(monkeypatch, history, scripts, template=False):
    async def recorded(*args, **kwargs):
        return history

    monkeypatch.setattr(agent, "_record_verified_trace", recorded)
    llm = _SlowLLM([], scripts)
    if template:
        written = agent.generate_data_driven_template(
            "https://x.test/", ["Click"], "__TEST_DATA_ID__", "Added", {"item": "Blue Top"},
            {"item": "__TEST_DATA_01__"}, llm=llm,
        )
    else:
        written = agent.generate_accurate_test_script("https://x.test/", ["Click"], "t", llm=llm)
    return asyncio.run(written), llm


def test_a_misplaced_check_gets_one_rewrite_and_then_code_places_it(monkeypatch):
    click, following = "await page.locator('#add').click();", "await page.locator('#next').click();"
    wrong = _script(click, following, _CHECK)

    script, llm = _write(monkeypatch, [_CLICK, _TOAST, _NEXT], [wrong, wrong])

    assert script == _script(click, _CHECK, following)
    assert len(llm.synthesis) == 2
    assert '"vanished": true` checks a message' in llm.synthesis[0]
    assert "must come once, directly after" in llm.synthesis[1]


def test_a_script_without_the_action_is_written_from_the_trace(monkeypatch):
    script, _ = _write(monkeypatch, [_CLICK, _TOAST], [_script(_CHECK)] * 2)

    assert script.index("#add") < script.index(".toast")


def test_a_template_without_the_action_is_kept_with_a_note(monkeypatch):
    goto, notes = "await page.goto(BASE_URL);", []
    token = agent_activity._sink.set(lambda name, message, ai: notes.append(message))
    template = _script("for (const id of ['#add']) {", "  await page.locator(id).click(); // '#add'", "}", _CHECK, goto=goto)
    try:
        script, _ = _write(monkeypatch, [_CLICK, _TOAST], [template] * 2, template=True)
    finally:
        agent_activity._sink.reset(token)

    assert script == template
    assert any("template is kept" in note for note in notes)


def test_scripts_without_vanished_checks_are_left_alone(monkeypatch):
    script, llm = _write(monkeypatch, [_CLICK], [_script("await page.locator('#add').click();")])

    assert script == _script("await page.locator('#add').click();") and len(llm.synthesis) == 1
    assert "vanished" not in llm.synthesis[0]
