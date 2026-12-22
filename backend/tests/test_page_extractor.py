"""The step aware page extractor (spec 0025, AC-1, AC-3, AC-5, AC-6).

The reading tests launch Chromium, so they skip when no browser is installed.
"""

import asyncio
import json
import time
from uuid import uuid4

import pytest

from backend.config.settings import PageExtractionConfig
from backend.services.page_extractor import extract_page, focus_words, shape_outline

SETTINGS = PageExtractionConfig(settle_timeout_ms=3000)


def _with_page(html, use):
    async def run():
        from playwright.async_api import async_playwright

        async with async_playwright() as playwright:
            try:
                browser = await playwright.chromium.launch(headless=True)
            except Exception as exc:  # pragma: no cover - depends on the machine
                pytest.skip(f"Chromium is not available: {exc}")
            page = await browser.new_page()
            try:
                await page.set_content(html)
                return await use(page)
            finally:
                await browser.close()

    return asyncio.run(run())


def _read(html, focus, **settings):
    """The state, and how many elements Playwright finds for each listed selector."""

    async def use(page):
        state = await extract_page(page, focus, settings=SETTINGS.model_copy(update=settings))
        return state, [await page.locator(element.selector).count() for element in state.elements]

    return _with_page(html, use)


def _named(state, name):
    return [element for element in state.elements if element.name == name]


def test_every_listed_selector_matches_one_element():
    state, counts = _read(
        """
        <div id="same"><button>Save</button></div><div id="same"><button>Save</button></div>
        <ul><li><a href="/x">Open</a></li><li><a href="/x">Open</a></li></ul>
        <input name="q" aria-label="Search"><input name="q" aria-label="Filter">
        <button id="weird:id 1">It's "quoted" \\ text</button>
        <form id="one"><input name="city"></form><form id="two"><input name="city"></form>
        """,
        "Click Save",
    )

    assert counts and set(counts) == {1}
    # Two elements share the id, so it is never used alone.
    assert "#same" not in [element.selector for element in state.elements]
    assert len(_named(state, "Save")) == 2
    assert {"#one input[name=\"city\"]", "#two input[name=\"city\"]"} <= {e.selector for e in state.elements}


def test_each_selector_finds_the_element_it_describes():
    async def use(page):
        state = await extract_page(page, "Add Blue Top to the cart", settings=SETTINGS)
        first = next(element for element in state.elements if element.name == "Add to cart")
        return first, await page.locator(first.selector).get_attribute("data-for")

    first, owner = _with_page(
        "".join(
            f'<div class="card"><h4>{name}</h4><a data-for="{name}">Add to cart</a></div>'
            for name in ("Winter Coat", "Red Dress", "Blue Top")
        ),
        use,
    )

    # Same text three times: what surrounds each link tells them apart.
    assert owner == "Blue Top"
    assert "Blue Top" in first.near and first.fragile


def test_a_control_named_in_the_step_is_listed_first_even_when_it_is_last_on_the_page():
    controls = "".join(f"<button>Item {index}</button>" for index in range(300))
    state, _ = _read(f"{controls}<button>Download invoice</button>", "Click Download invoice")

    assert state.elements[0].name == "Download invoice"
    assert len(state.elements) == 120
    assert state.total == 301 and state.not_shown == 181


def test_the_next_group_continues_without_repeats():
    async def use(page):
        settings = SETTINGS.model_copy(update={"max_elements": 20, "max_element_chars": 1000})
        seen, offset, states = [], 0, []
        while True:
            state = await extract_page(page, "Click", offset=offset, first_ref=len(seen) + 1, settings=settings, settle=False)
            states.append(state)
            seen += state.elements
            offset = state.next_offset
            if not state.not_shown:
                return seen, states

    seen, states = _with_page("".join(f"<p><button>Button {index}</button></p>" for index in range(50)), use)

    assert len(states) > 2
    assert sorted(element.name for element in seen) == sorted(f"Button {index}" for index in range(50))
    assert [element.ref for element in seen] == [f"e{index + 1}" for index in range(50)]


def test_menus_options_messages_and_editable_regions_are_listed():
    state, _ = _read(
        """
        <ul role="menu"><li role="menuitem">Rename</li></ul>
        <div role="listbox"><div role="option">Large</div></div>
        <div role="switch" aria-label="Dark mode" style="width:9px;height:9px"></div>
        <div role="combobox" aria-label="Country" style="width:9px;height:9px"></div>
        <div contenteditable="true" aria-label="Notes">x</div>
        <div role="alert">Saved</div><p aria-live="polite">3 results</p>
        <span class="field-error">Must be a number</span>
        """,
        "Open the page",
    )

    roles = {element.role: element.name for element in state.elements}
    assert roles["menuitem"] == "Rename"
    assert roles["option"] == "Large"
    assert roles["switch"] == "Dark mode"
    assert roles["combobox"] == "Country"
    assert roles["textbox"] == "Notes"
    assert roles["alert"] == "Saved"
    assert roles["status"] == "3 results"
    assert roles["message"] == "Must be a number"


def test_fields_carry_labels_options_and_rules_but_never_their_value():
    async def use(page):
        await page.locator("#user").fill("typed-secret")
        await page.locator("#about").fill("typed-secret too")
        return await extract_page(page, "Enter the seats", settings=SETTINGS)

    state = _with_page(
        """
        <form>
          <label for="user">User name</label><input id="user" required maxlength="12">
          <div><label>Number of Seats</label><select id="seats"><option>1</option><option>2</option></select></div>
          <textarea id="about" aria-label="About"></textarea>
          <input type="submit" value="Send quote"><input type="hidden" name="token" value="hidden-secret">
        </form>
        """,
        use,
    )

    by_name = {element.name: element for element in state.elements if element.role != "text"}
    assert by_name["User name"].rules == {"required": True, "maxlength": "12"}
    # The label sits beside its field without being linked to it.
    assert by_name["Number of Seats"].options == ["1", "2"]
    assert by_name["Send quote"].role == "button"
    assert "secret" not in json.dumps([element.model_dump() for element in state.elements])


def test_styled_checkboxes_offer_their_label():
    state, counts = _read(
        """
        <style>.cover input { position: absolute; opacity: 0 }</style>
        <label class="cover"><input id="speeding" type="checkbox"> Speeding</label>
        <label class="cover"><input type="radio" name="size" value="S"> Small</label>
        <input type="checkbox" id="terms"><label for="terms">I agree</label>
        """,
        "Select the hobby Speeding",
    )

    selectors = {element.selector for element in state.elements if element.role == "label"}
    assert selectors == {
        "label:has(#speeding)", 'label:has(input[name="size"][value="S"])', 'label[for="terms"]',
    }
    assert set(counts) == {1}


def test_reading_waits_for_late_content_but_not_for_ever():
    late = """
    <div id="root"></div>
    <script>
      let n = 0;
      const timer = setInterval(() => {
        root.insertAdjacentHTML('beforeend', `<button>Late ${n}</button>`);
        if (++n === 5) clearInterval(timer);
      }, 300);
    </script>"""
    state, _ = _read(late, "Click Late 4")
    assert _named(state, "Late 4")

    async def use(page):
        started = time.monotonic()
        await extract_page(page, "Click", settings=SETTINGS.model_copy(update={"settle_timeout_ms": 1500}))
        return time.monotonic() - started

    endless = "<div id=root></div><script>setInterval(() => root.append(document.createElement('button')), 50)</script>"
    assert 1.4 < _with_page(endless, use) < 5


# ---------------------------------------------------------- without a browser


def test_outline_puts_dialogs_main_and_forms_first_and_drops_addresses():
    snapshot = "\n".join([
        "- navigation:",
        "  - link \"Home\":",
        "    - /url: https://app.example.test/?token=1",
        "- main:",
        "  - heading \"Cart\"",
        "  - dialog \"Confirm\":",
        "    - button \"Yes\"",
        "- form:",
        "  - textbox \"Email\"",
    ])

    outline = shape_outline(snapshot, 6000)

    order = [outline.index(text) for text in ("Confirm", "Cart", "Email", "Home")]
    assert order == sorted(order)
    assert "/url" not in outline and "token" not in outline
    assert len(shape_outline(snapshot, 20)) == 20


def test_focus_words_drop_filler_and_plurals():
    assert focus_words("Click the Seats button and verify annualMileage") == {"seat", "button", "annual", "mileage"}


# ---------------------------------------------------------------- frames and shadow DOM (AC-4)

_SITE = "http://app.test"
_FRAMED_PAGE = """
<h1>Checkout</h1>
<div id="host"></div>
<script>
  const root = document.getElementById('host').attachShadow({ mode: 'open' });
  root.innerHTML = '<label>Coupon <input name="coupon"></label><button>Apply coupon</button>';
</script>
<iframe id="payment" srcdoc="<label for=card>Card number</label><input id=card><button>Pay now</button>
  <iframe title=inner srcdoc='<button>Confirm order</button>'></iframe>"></iframe>
<iframe id="ads" src="http://other.test/ad"></iframe>
"""


def _with_site(html, use):
    """A page on a real origin, so same origin frames can be told from others. Nothing leaves the machine."""

    async def run():
        from playwright.async_api import async_playwright

        async with async_playwright() as playwright:
            try:
                browser = await playwright.chromium.launch(headless=True)
            except Exception as exc:  # pragma: no cover - depends on the machine
                pytest.skip(f"Chromium is not available: {exc}")
            page = await browser.new_page()
            try:
                await page.route(f"{_SITE}/**", lambda route: route.fulfill(content_type="text/html", body=html))
                await page.route(
                    "http://other.test/**",
                    lambda route: route.fulfill(content_type="text/html", body="<button>Buy ad</button>"),
                )
                await page.goto(f"{_SITE}/")
                await page.wait_for_load_state("load")
                return await use(page)
            finally:
                await browser.close()

    return asyncio.run(run())


def test_same_origin_frames_and_open_shadow_roots_are_read_and_usable():
    from backend.services.page_extractor import locate, locator_code

    async def use(page):
        state = await extract_page(page, "Apply coupon, pay now, and confirm order", settings=SETTINGS)
        counts = [await locate(page, e.selector, e.frame).count() for e in state.elements]
        confirm = next(e for e in state.elements if e.name == "Confirm order")
        await locate(page, confirm.selector, confirm.frame).click()
        return state, counts

    state, counts = _with_site(_FRAMED_PAGE, use)
    names = {element.name: element for element in state.elements}

    assert set(counts) == {1}
    assert names["Apply coupon"].frame == [] and names["Coupon"].frame == []
    assert names["Pay now"].frame == ["#payment"] and names["Card number"].frame == ["#payment"]
    assert names["Confirm order"].frame == ["#payment", 'iframe[title="inner"]']
    assert locator_code(names["Pay now"].selector, names["Pay now"].frame).startswith("page.frameLocator('#payment')")
    # The frame from another origin is never read, and it is counted.
    assert "Buy ad" not in names and state.frames_left_out == 1


def test_a_shadow_selector_is_unique_across_shadow_roots():
    page = """
    <button name="go">Go</button>
    <div id="a"></div>
    <script>
      document.getElementById('a').attachShadow({ mode: 'open' }).innerHTML = '<button name="go">Go</button>';
    </script>
    """
    state, counts = _read(page, "Click Go")

    assert set(counts) == {1}
    # Playwright finds both buttons by name, so neither may use it alone.
    assert 'button[name="go"]' not in [element.selector for element in state.elements]
    assert len(_named(state, "Go")) == 2


def test_a_frame_that_no_selector_names_alone_is_left_out():
    from backend.services.page_extractor import readable_frames

    async def use(page):
        # Two frames that differ only by position still get a position selector each.
        paths, left_out = await readable_frames(page)
        return [path for _, path in paths], left_out

    paths, left_out = _with_site(
        '<iframe srcdoc="<button>One</button>"></iframe><iframe srcdoc="<button>Two</button>"></iframe>', use,
    )
    assert left_out == 0 and len(paths) == 3 and len({tuple(path) for path in paths}) == 3


def test_the_recorder_acts_inside_a_frame_and_refuses_an_ambiguous_frame():
    from backend.agents.script_generator_agent import execute_live_playwright_action

    async def use(page):
        state = await extract_page(page, "Pay now", settings=SETTINGS)
        pay = next(element for element in state.elements if element.name == "Pay now")
        await execute_live_playwright_action(page, "click", pay)
        # A second iframe with the same id makes the frame path match two frames.
        await page.evaluate("""() => {
          const copy = document.createElement('iframe');
          copy.id = 'payment';
          document.body.append(copy);
        }""")
        try:
            await execute_live_playwright_action(page, "click", pay)
        except ValueError as exc:
            return pay, str(exc)
        return pay, ""

    pay, refused = _with_site(_FRAMED_PAGE, use)

    assert pay.frame == ["#payment"]
    assert refused == f"{pay.ref}: the frame around it now matches 2 elements"


def test_inspection_lists_framed_elements_with_the_locator_to_write():
    """Spec 0025, AC-8: inspection evidence comes from this extractor, frames included."""
    from backend.agents.application_reconnaissance_agent import ApplicationReconnaissanceAgent
    from backend.models.test_case import TestCase

    case = TestCase(title="Pay", steps=["Click Pay now"], expected_result="Paid", scenario_id=uuid4())
    elements = _with_site(_FRAMED_PAGE, lambda page: ApplicationReconnaissanceAgent()._extract_elements(page, [case]))
    pay = next(element for element in elements if element["name"] == "Pay now")

    assert elements[0] is pay
    assert pay["frame"] == ["#payment"] and pay["match_count"] == 1
    assert pay["locator"] == f"page.frameLocator('#payment').locator('{pay['selector']}')"
    assert "Buy ad" not in [element["name"] for element in elements]


_TYPING_PAGE = """
<label for="engine">Engine performance</label>
<input id="engine" type="number" value="1">
<p id="range" role="alert" hidden>Must be a number between 1 and 2000</p>
<script>
  // Like Tricentis: the range is checked on key presses only, so fill never shows it.
  document.querySelector('#engine').addEventListener('keyup', (event) => {
    document.querySelector('#range').hidden = Number(event.target.value) <= 2000;
  });
</script>
<label for="name">Name</label><input id="name" value="old text">
<label for="day">Day</label><input id="day" type="date">
<label for="notes">Notes</label><textarea id="notes"></textarea>
<div id="bio" contenteditable="true" aria-label="Bio">old bio</div>
"""


def _typing(use):
    """Runs `use(page, field)` on the typing page, where `field(name)` is the listed element."""
    from backend.agents.script_generator_agent import execute_live_playwright_action

    async def run(page):
        state = await extract_page(page, "Engine performance Name Day Notes Bio", settings=SETTINGS)

        async def act(name, value):
            # The field, not its label, which is listed under the same name.
            element = next(element for element in state.elements if element.name == name and element.role != "text")
            return await execute_live_playwright_action(page, "fill", element, value)

        return await use(page, act)

    return _with_page(_TYPING_PAGE, run)


def test_typing_key_by_key_fires_the_checks_a_site_runs_on_each_key():
    """Spec 0025, AC-27: 3000 as the engine performance shows the range message, as on Tricentis."""

    async def use(page, act):
        typed = await act("Engine performance", "3000")
        return typed, await page.input_value("#engine"), await page.is_visible("#range")

    assert _typing(use) == (True, "3000", True)


def test_a_typed_field_ends_with_the_new_text_only_also_an_editable_region():
    async def use(page, act):
        await act("Name", "Ada")
        await act("Bio", "New bio")
        return await page.input_value("#name"), await page.inner_text("#bio")

    assert _typing(use) == ("Ada", "New bio")


def test_a_date_and_a_long_text_are_filled_not_typed():
    async def use(page, act):
        long = "word " * 50
        date_typed = await act("Day", "2026-12-19")
        notes_typed = await act("Notes", long)
        return date_typed, notes_typed, await page.input_value("#day"), await page.input_value("#notes") == long

    assert _typing(use) == (False, False, "2026-12-19", True)


def test_letters_typed_into_a_number_input_fail_with_the_reason():
    async def use(page, act):
        try:
            await act("Engine performance", "abc")
        except ValueError as exc:
            return str(exc)
        return ""

    assert _typing(use).endswith("took none of the typed text")


_READ_ONLY_PAGE = """
<label>Hotel <input id="hotel" readonly value="Hotel Creek"></label>
<label>Room <input id="room" disabled value="Double"></label>
<label>Price <input id="price" aria-readonly="true" value="AUD $ 125"></label>
<fieldset disabled><label>City <input id="city" value="Sydney"></label></fieldset>
<label>Address <textarea id="address" readonly>12 Main St
Sydney</textarea></label>
<label>Guest <input id="guest"></label>
<script>document.getElementById('guest').value = 'Ada Typed';</script>
<label>Secret <input id="secret" type="password" readonly value="hunter2"></label>
<input id="token" type="hidden" readonly value="abc123">
<label>Empty <input id="empty" readonly value=""></label>
"""


def test_read_only_fields_are_listed_with_their_value_and_editable_ones_never():
    """Spec 0025, AC-29."""
    state, _ = _read(_READ_ONLY_PAGE, "Check the hotel")
    shown = {element.name: element for element in state.elements if element.role != "text"}

    for name, value in {
        "Hotel": "Hotel Creek", "Room": "Double", "Price": "AUD $ 125", "City": "Sydney", "Address": "12 Main St\nSydney",
    }.items():
        assert shown[name].read_only and shown[name].value == value, name
    for name in ("Guest", "Secret"):
        assert not (shown[name].read_only or shown[name].prefilled) and shown[name].value == "", name
    # An empty read only field is listed with its empty value, so a check can wait for the app to write it.
    assert shown["Empty"].read_only and json.loads(shown["Empty"].prompt_line())["value"] == ""
    every = " ".join(element.prompt_line() for element in state.elements)
    assert "Ada Typed" not in every and "hunter2" not in every and "abc123" not in every
    # The newline stays inside the JSON string, so the line stays one line.
    address = shown["Address"].prompt_line()
    assert "\n" not in address and json.loads(address)["value"] == "12 Main St\nSydney"
    assert json.loads(shown["Hotel"].prompt_line())["read_only"] is True


def test_a_read_only_value_named_by_the_step_ranks_first_and_never_builds_a_selector():
    controls = "".join(f'<button id="b{i}">Action {i}</button>' for i in range(300))
    state, counts = _read(
        f'{controls}<input class="name" readonly value="Hotel Creek">', "Verify Hotel Creek is listed", max_elements=20,
    )

    assert state.elements[0].value == "Hotel Creek"
    assert "Creek" not in state.elements[0].selector and counts[0] == 1


def test_a_long_read_only_value_is_cut_and_marked():
    state, _ = _read(f'<label>Notes <input readonly value="{"x" * 250}"></label>', "Notes")
    notes = next(element for element in state.elements if element.read_only)

    assert notes.value == "x" * 200 and notes.value_cut


def test_a_read_only_field_is_checked_by_its_whole_value_and_never_filled():
    """Spec 0025, AC-29, AC-30."""
    from backend.agents.script_generator_agent import execute_live_playwright_action

    async def use(page):
        state = await extract_page(page, "Hotel Guest", settings=SETTINGS)
        field = {element.name: element for element in state.elements if element.role != "text"}
        results = []
        for action, name, value in [
            ("assert_text", "Hotel", "Hotel Creek"), ("assert_text", "Hotel", "Hotel"),
            ("fill", "Hotel", "Other"), ("assert_text", "Guest", "Ada"), ("assert_visible", "Guest", None),
        ]:
            try:
                await execute_live_playwright_action(page, action, field[name], value)
                results.append("passed")
            except (AssertionError, ValueError) as exc:
                results.append(str(exc).replace(field[name].ref, "eN"))
        return results, await page.input_value("#hotel")

    results, hotel = _with_page(_READ_ONLY_PAGE, use)

    assert results == [
        "passed",
        'eN holds "Hotel Creek"',
        "eN is read only; it can be checked, not filled",
        "eN is an editable field; check a message or a read only field instead",
        "passed",
    ]
    assert hotel == "Hotel Creek"


_PREFILLED_PAGE = """
<label>Hotel Name <input id="hotel_name_0" value="Hotel Creek" onkeypress="return false"></label>
<label>City <input id="city" value=""></label>
<label>Scripted <input id="scripted"></label>
<label>Secret <input id="password" type="password" value="hunter2"></label>
<label>Pin <input name="pin" value="1234"></label>
<label>Otp <input id="otp_code" value="5678"></label>
<label>Code <input id="code" autocomplete="one-time-code" value="9012"></label>
<label>Arrive <input id="arrive" type="date" value="2026-12-21"></label>
<label>Rooms <select id="rooms"><option selected>2</option></select></label>
<label>Note <textarea id="note">Late check in</textarea></label>
<script>document.getElementById('scripted').value = 'Set by script';</script>
"""


def _listed(state, name):
    return next(element for element in state.elements if element.name == name and element.role != "text")


def test_a_field_still_holding_its_page_value_is_listed_as_prefilled():
    """Spec 0025, AC-29: the Adactin hotel name, an editable input that blocks typing."""
    state, _ = _read(_PREFILLED_PAGE, "Verify Hotel Creek is listed")

    hotel = _listed(state, "Hotel Name")
    assert hotel.prefilled and not hotel.read_only and hotel.value == "Hotel Creek"
    assert state.elements[0].ref == hotel.ref
    assert json.loads(hotel.prompt_line())["prefilled"] is True
    assert _listed(state, "Note").prefilled and _listed(state, "Note").value == "Late check in"
    for name in ("City", "Scripted", "Secret", "Pin", "Otp", "Code", "Arrive", "Rooms"):
        element = _listed(state, name)
        assert not element.prefilled and element.value == "", name
    every = " ".join(element.prompt_line() for element in state.elements)
    for secret in ("hunter2", "1234", "5678", "9012", "Set by script"):
        assert secret not in every


def test_at_most_twenty_prefilled_fields_keep_their_value():
    fields = "".join(f'<label>Field {i} <input id="f{i}" value="Value {i}"></label>' for i in range(30))
    state, _ = _read(fields, "Check the fields")

    assert sum(element.prefilled for element in state.elements) == 20
    assert sum(bool(element.value) for element in state.elements) == 20


def _recorder_check(html, steps):
    """Runs `steps(page, read, act)`: `read()` lists the page with the recorder's typed marks, and
    `act(state, name, action, value)` runs one action on the listed field, as the recorder does."""
    from backend.agents.script_generator_agent import execute_live_playwright_action

    async def use(page):
        typed = set()

        async def read():
            return await extract_page(page, "Hotel City Destination", settings=SETTINGS, typed=typed)

        async def act(state, name, action, value=None):
            element = _listed(state, name)
            try:
                await execute_live_playwright_action(page, action, element, value, typed_marks=typed)
                return "passed"
            except (AssertionError, ValueError) as exc:
                return str(exc).replace(element.ref, "eN")

        return await steps(page, read, act)

    return _with_page(html, use)


def test_a_prefilled_field_is_checked_by_its_whole_value():
    """Spec 0025, AC-30."""

    async def steps(page, read, act):
        state = await read()
        return [
            await act(state, "Hotel Name", "assert_text", "Hotel Creek"),
            await act(state, "Hotel Name", "assert_text", "Hotel"),
        ]

    assert _recorder_check(_PREFILLED_PAGE, steps) == ["passed", 'eN holds "Hotel Creek"']


def test_a_field_the_recorder_typed_into_is_never_prefilled():
    """Spec 0025, AC-29, AC-30: also when the framework copies the typed text into the attribute,
    and when it builds the field again as a new element."""
    html = """
    <label>Destination <input id="dest"></label>
    <script>
      document.getElementById('dest').addEventListener('input', (event) => {
        event.target.setAttribute('value', event.target.value);
      });
    </script>
    """

    async def steps(page, read, act):
        typed_into = await act(await read(), "Destination", "fill", "Paris")
        state = await read()
        copied = _listed(state, "Destination")
        refused = await act(state, "Destination", "assert_text", "Paris")
        await page.evaluate("""() => {
          const old = document.getElementById('dest');
          const again = document.createElement('input');
          again.id = 'dest';
          again.setAttribute('value', old.value);
          old.replaceWith(again);
        }""")
        rebuilt = _listed(await read(), "Destination")
        return typed_into, copied, refused, rebuilt

    typed_into, copied, refused, rebuilt = _recorder_check(html, steps)

    assert typed_into == "passed"
    assert not copied.prefilled and copied.value == ""
    assert refused == "eN is an editable field; check a message or a read only field instead"
    assert not rebuilt.prefilled and rebuilt.value == ""


def test_a_prefilled_field_that_changed_gives_no_value():
    """Spec 0025, AC-30."""

    async def steps(page, read, act):
        state = await read()
        await page.evaluate("document.getElementById('hotel_name_0').value = 'Changed'")
        return await act(state, "Hotel Name", "assert_text", "Hotel Creek")

    assert _recorder_check(_PREFILLED_PAGE, steps) == "eN changed since the page loaded"


def test_an_empty_read_only_field_is_checked_once_the_app_writes_it():
    """Spec 0025, AC-29, AC-30."""
    html = """
    <label>Total <input id="total" readonly></label>
    <button id="go" onclick="setTimeout(() => { document.getElementById('total').value = 'AUD $ 250'; }, 2000)">Book</button>
    """

    async def steps(page, read, act):
        state = await read()
        total = _listed(state, "Total")
        await page.click("#go")
        return total, await act(state, "Total", "assert_text", "AUD $ 250")

    total, result = _recorder_check(html, steps)

    assert total.read_only and total.value == "" and json.loads(total.prompt_line())["value"] == ""
    assert result == "passed"


def test_script_strings_escape_quotes_and_backslashes_and_keep_unicode():
    from backend.services.page_extractor import ts_string

    assert ts_string("plain") == "'plain'"
    assert ts_string("it's") == "'it\\'s'"
    assert ts_string('input[name="card"]') == "'input[name=\"card\"]'"
    assert ts_string("a\\b") == "'a\\\\b'"
    assert ts_string("line\nbreak") == "'line\\nbreak'"
    assert ts_string("Café ✓") == "'Café ✓'"


def test_locator_code_writes_every_frame_on_the_path_in_order():
    """Spec 0025, AC-4: the script names the whole iframe path, outermost first."""
    from backend.services.page_extractor import locator_code

    assert locator_code("#buy") == "page.locator('#buy')"
    assert locator_code("#ok", ["#payment", 'iframe[title="inner"]']) == (
        "page.frameLocator('#payment').frameLocator('iframe[title=\"inner\"]').locator('#ok')"
    )


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("", True),
        ("about:blank", True),
        ("about:srcdoc", True),
        ("http://shop.example/pay", True),
        ("HTTP://Shop.Example/pay", True),
        ("http://shop.example:8080/pay", False),
        ("https://shop.example/pay", False),
        ("http://ads.example/", False),
        ("data:text/html,hi", False),
        ("javascript:void(0)", False),
    ],
)
def test_a_frame_address_rules_out_another_origin_before_it_is_touched(url, expected):
    """Spec 0025, AC-4: a frame from another origin is never evaluated."""
    from backend.services.page_extractor import _could_share_origin

    assert _could_share_origin(url, "http://shop.example") is expected
