"""The step aware page extractor (spec 0025, AC-1, AC-3, AC-5, AC-6).

The reading tests launch Chromium, so they skip when no browser is installed.
"""

import asyncio
import json
import time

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
          <label for="user">User name</label><input id="user" required maxlength="12" value="typed-secret">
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
