"""Step aware page extractor for live script recording (spec 0025).

Reads a live Playwright page and lists its elements, the ones most related to
the current step first. Every listed element has a selector that matches exactly
that one element, checked by Playwright itself, so the saved script and the
recording agree. An element with no such selector is left out and counted.

Open shadow roots and same origin iframes are read too (AC-4). A frame from
another origin is never read or acted on. Each iframe on the way to an element
is named by a selector that matches only that iframe in its parent, and
`locate` and `locator_code` build the live locator and the script line from
the very same selectors.

Raw page HTML and a typed value are never returned. A read only or disabled
field, and an editable text field still holding the value its page arrived
with, are listed with that value (AC-29).
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from functools import lru_cache
from pathlib import Path
from typing import Any, Sequence
from urllib.parse import urlsplit

from playwright.async_api import Error as PlaywrightError
from pydantic import BaseModel, Field

_SOURCE_PATH = Path(__file__).with_name("page_extractor.js")

MAX_CANDIDATES = 1500
SETTLE_QUIET_MS = 500
_SETTLE_POLL_MS = 100
# A page that navigates while it is read throws away the read; try again this often.
_READ_ATTEMPTS = 3

_COUNT_JS = """() => document.readyState === 'loading' ? -1 : document.querySelectorAll(
  'a, button, input, select, textarea, label, summary, [role], [data-testid], [data-test], h1, h2, h3'
).length"""

# 1 only when the selector finds the element it was built for, and nothing else.
_MATCH_JS = "(found, [page, index]) => found.length === 1 && found[0] !== page.nodes[index] ? 0 : found.length"
_SAME_JS = "(found, el) => found.length === 1 && found[0] !== el ? 0 : found.length"
_ORIGIN_JS = "() => self.origin"

# Frames read per page, and how deep they may nest.
MAX_FRAMES = 20
MAX_FRAME_DEPTH = 3

_WORD = re.compile(r"[^\W_]+")
_CAMEL = re.compile(r"(?<=[a-z])(?=[A-Z])")
_STOP_WORDS = frozenset(
    "a an and are as at be by click enter expected fill for from has in into is it its make no of on open or "
    "page press select should shown shows sure that the then this to type verify with action test data holds "
    "precondition result each are na".split()
)


_SHOWN_FIELDS = (
    "role", "name", "text", "label", "placeholder", "type", "options", "rules", "near", "read_only", "prefilled", "value",
    "value_cut",
)


class PageElement(BaseModel):
    """One element the model may act on, named by `ref`."""

    ref: str
    role: str = ""
    name: str = ""
    text: str = ""
    label: str = ""
    placeholder: str = ""
    type: str = ""
    options: list[str] = Field(default_factory=list)
    rules: dict[str, Any] = Field(default_factory=dict)
    # Text around the element, only when another element has the same role and name.
    near: str = ""
    # A read only or disabled input or textarea, with the value the app wrote in it, at most 200
    # characters, also when empty (AC-29). A password or hidden field never has a value here.
    read_only: bool = False
    # An editable text field still holding the value its page arrived with, which no one typed
    # (AC-29). A field changed after the page loaded, or typed into by the recorder, never has one.
    prefilled: bool = False
    value: str = ""
    value_cut: bool = False
    # An input, select, textarea, or editable region. Not shown: `assert_text` is refused on
    # one listed without a value, because its text may be what was typed (AC-30).
    field: bool = False
    # The field's `name` attribute. Not shown: site content matches dataset fields with it.
    name_attr: str = ""
    selector: str
    # Iframe selectors from the main page down to the element; empty for the main page.
    frame: list[str] = Field(default_factory=list)
    match_count: int = 1
    # Found only by its position, so a layout change breaks it.
    fragile: bool = False
    # A message that has disappeared: it can be checked, never clicked or filled (AC-21).
    gone: bool = False

    @property
    def shows_value(self) -> bool:
        """Listed with its value, so `assert_text` checks it by that whole value (AC-30)."""
        return self.read_only or self.prefilled

    def prompt_line(self) -> str:
        """One compact JSON line. The selector stays out, because our code writes the locator."""
        shown: dict[str, Any] = {"ref": self.ref, "role": self.role}
        for key in _SHOWN_FIELDS[1:]:
            value = getattr(self, key)
            if value and not (key in ("text", "label") and value == self.name):
                shown[key] = value
        if self.shows_value:
            # An empty read only field is listed with its empty value, so a check can wait for it.
            shown["value"] = self.value
        if self.gone:
            shown["gone"] = True
        return json.dumps(shown, separators=(",", ":"), ensure_ascii=False)


class PageState(BaseModel):
    outline: str = ""
    elements: list[PageElement] = Field(default_factory=list)
    total: int = 0
    not_shown: int = 0
    without_unique_selector: int = 0
    # Iframes not read: another origin, or no selector that names only that iframe.
    frames_left_out: int = 0
    # Where the next group starts, for extract_page(offset=...).
    next_offset: int = 0


@lru_cache(maxsize=1)
def extractor_source() -> str:
    return _SOURCE_PATH.read_text(encoding="utf-8")


def ts_string(text: str) -> str:
    """A TypeScript string literal, in single quotes as the scripts are written."""
    escaped = json.dumps(text, ensure_ascii=False)[1:-1].replace('\\"', '"').replace("'", "\\'")
    return f"'{escaped}'"


def locator_code(selector: str, frame: Sequence[str] = ()) -> str:
    """The script's locator for an element: `page.frameLocator(...).locator(...)` inside frames."""
    chain = "page" + "".join(f".frameLocator({ts_string(step)})" for step in frame)
    return f"{chain}.locator({ts_string(selector)})"


def locate(page, selector: str, frame: Sequence[str] = ()):
    """The live locator `locator_code` writes, so the recording runs what the script will run."""
    scope = page
    for step in frame:
        scope = scope.frame_locator(step)
    return scope.locator(selector)


async def frame_problem(page, frame: Sequence[str]) -> str | None:
    """Why the frame path no longer leads to one iframe at each level, or None when it does."""
    scope = page
    for depth, step in enumerate(frame):
        count = await scope.locator(step).count()
        if count != 1:
            return f"the frame around it now matches {count} elements"
        if depth < len(frame) - 1:
            scope = scope.frame_locator(step)
    return None


def extraction_settings():
    from backend.config.settings import get_settings

    return get_settings().page_extraction


def _words(text: str) -> set[str]:
    """Lower case words, with a plural s dropped so `seats` finds `Number of Seats` and `seat`."""
    found = set()
    for word in _WORD.findall(_CAMEL.sub(" ", text or "")):
        word = word.lower()
        found.add(word[:-1] if len(word) > 3 and word.endswith("s") else word)
    return found


def focus_words(focus_text: str) -> set[str]:
    return {word for word in _words(focus_text) if word not in _STOP_WORDS}


def shared_words(text: str, focus: set[str]) -> int:
    """How many of the step's words the text holds."""
    return len(_words(text) & focus)


def score(item: dict, focus: set[str], focus_text: str) -> float:
    """How related an element is to the step. Higher comes first."""
    # A listed value counts, so a step that names "Hotel Creek" finds the field showing it (AC-29).
    name = " ".join(str(item.get(key) or "") for key in ("name", "label", "placeholder", "text", "value"))
    named = _words(name) & focus
    attribute = (item.get("attribute") or "").lower()
    points = 3.0 * len(named)
    points += 1.0 * len(_words(f"{item.get('heading') or ''} {item.get('near') or ''}") & focus)
    points += 1.0 * sum(word in attribute for word in focus - named if len(word) > 2)
    points += 1.0 * len(_words(" ".join(item.get("options") or [])) & focus)
    caption = (item.get("name") or "").strip().lower()
    if len(caption) > 2 and re.search(rf"(?<!\w){re.escape(caption)}(?!\w)", focus_text.lower()):
        points += 4.0
    if item.get("in_dialog"):
        points += 3.0
    if item.get("field") and item.get("in_form"):
        points += 1.5
    if item.get("role") in ("alert", "status", "message") and item.get("text"):
        points += 2.0
    if item.get("in_navigation") and not named:
        points -= 3.0
    return points


_BLOCK = re.compile(r"^(\s*)- '?(dialog|alertdialog|main|form)\b")
_ADDRESS = re.compile(r"^\s*- /url:")
_PRIORITY = {"dialog": 0, "alertdialog": 0, "main": 1, "form": 2}


def shape_outline(snapshot: str, max_chars: int) -> str:
    """The aria outline without link addresses: dialogs, then main content, then forms, then the rest."""
    lines = [line for line in snapshot.splitlines() if line.strip() and not _ADDRESS.match(line)]
    blocks: list[tuple[int, list[str]]] = []
    rest: list[str] = []

    def take(start: int, end: int, taken: list[str]) -> None:
        """Split lines[start:end] into priority blocks and the lines that stay in `taken`."""
        index = start
        while index < end:
            match = _BLOCK.match(lines[index])
            if not match:
                taken.append(lines[index])
                index += 1
                continue
            indent = len(match.group(1))
            stop = index + 1
            while stop < end and len(lines[stop]) - len(lines[stop].lstrip()) > indent:
                stop += 1
            block: list[str] = [lines[index]]
            blocks.append((_PRIORITY[match.group(2)], block))
            if match.group(2) == "main":
                # A dialog inside main still comes first.
                take(index + 1, stop, block)
            else:
                block.extend(lines[index + 1:stop])
            index = stop

    take(0, len(lines), rest)
    ordered = [line for _, block in sorted(blocks, key=lambda item: item[0]) for line in block] + rest
    return "\n".join(ordered)[:max_chars]


async def wait_until_settled(page, timeout_ms: int) -> None:
    """Wait until the element count holds still for 500 ms, for at most `timeout_ms`.

    Waits for the page's own files first, within the same limit: a page built by
    scripts holds still on its empty shell while they load.
    """
    deadline = time.monotonic() + timeout_ms / 1000
    try:
        await page.wait_for_load_state("load", timeout=max(timeout_ms, 1))
    except PlaywrightError:
        pass
    last, since = None, time.monotonic()
    while True:
        try:
            count = await page.evaluate(_COUNT_JS)
        except PlaywrightError:
            count = None  # navigating
        now = time.monotonic()
        if count is None or count < 0 or count != last:
            last, since = count, now
        elif (now - since) * 1000 >= SETTLE_QUIET_MS:
            return
        if now >= deadline:
            return
        await asyncio.sleep(_SETTLE_POLL_MS / 1000)


async def _outline(page, max_chars: int) -> str:
    try:
        return shape_outline(await page.locator("body").aria_snapshot(timeout=5000), max_chars)
    except PlaywrightError:
        return "outline unavailable"


def _could_share_origin(url: str, origin: str) -> bool:
    """Whether a frame's address allows its origin to be the page's, checked before the frame is touched."""
    if url in ("", "about:blank", "about:srcdoc"):
        return True  # these take the origin of the page that made them
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return False
    return f"{parts.scheme}://{parts.netloc}".lower() == origin.lower()


async def _frame_selector(parent, child) -> str | None:
    """The first selector that matches the child's iframe, and only it, in the parent frame."""
    element = await child.frame_element()
    helper = await parent.evaluate_handle(extractor_source(), {"maxCandidates": 0, "focusWords": []})
    try:
        candidates = await helper.evaluate("(page, el) => page.selectorsOf(el)", element)
        for candidate in candidates:
            try:
                if await parent.locator(candidate["selector"]).evaluate_all(_SAME_JS, element) == 1:
                    return candidate["selector"]
            except PlaywrightError as exc:
                if "Execution context was destroyed" in str(exc):
                    raise
        return None
    finally:
        await helper.dispose()
        await element.dispose()


async def readable_frames(page) -> tuple[list[tuple[Any, list[str]]], int]:
    """The main frame and every same origin frame under it, each with its iframe selector path.

    Also returns how many frames were left out. A frame from another origin is
    never evaluated: its address rules it out first, and its origin is checked
    again before it is read.
    """
    origin = await page.main_frame.evaluate(_ORIGIN_JS)
    frames: list[tuple[Any, list[str]]] = [(page.main_frame, [])]
    left_out = 0
    queue = [(page.main_frame, [])]
    while queue:
        parent, path = queue.pop(0)
        for child in parent.child_frames:
            if child.is_detached():
                continue
            if len(frames) > MAX_FRAMES or len(path) >= MAX_FRAME_DEPTH or not _could_share_origin(child.url, origin):
                left_out += 1
                continue
            try:
                if origin == "null" or await child.evaluate(_ORIGIN_JS) != origin:
                    left_out += 1
                    continue
                selector = await _frame_selector(parent, child)
            except PlaywrightError:
                left_out += 1  # the frame changed while it was read
                continue
            if selector is None:
                left_out += 1
                continue
            frames.append((child, [*path, selector]))
            queue.append((child, [*path, selector]))
    return frames, left_out


async def _unique_selector(scope, handle, index: int, candidates: list[dict]) -> dict | None:
    for candidate in candidates:
        try:
            if await scope.locator(candidate["selector"]).evaluate_all(_MATCH_JS, [handle, index]) == 1:
                return candidate
        except PlaywrightError as exc:
            if "Execution context was destroyed" in str(exc):
                raise
    return None


async def _with_selectors(frames: list[tuple[Any, Any]], items: list[dict]) -> list[tuple[dict, dict | None]]:
    """Each item with the first of its selectors that finds only that element in its frame, or None."""
    found: dict[int, dict | None] = {}
    for number, (frame, handle) in enumerate(frames):
        mine = [(position, item) for position, item in enumerate(items) if item["_frame"] == number]
        if not mine:
            continue
        indices = [item["index"] for _, item in mine]
        candidates = await handle.evaluate("(page, indices) => page.selectorsFor(indices)", indices)
        results = await asyncio.gather(*(
            _unique_selector(frame, handle, index, options) for index, options in zip(indices, candidates)
        ))
        found.update({position: result for (position, _), result in zip(mine, results)})
    return [(item, found[position]) for position, item in enumerate(items)]


# At most this many prefilled fields per page read keep their value, in ranking order (AC-29).
MAX_PREFILLED = 20

async def extract_page(
    page, focus_text: str, offset: int = 0, first_ref: int = 1, settings=None, settle: bool = True,
    typed: set[tuple[tuple[str, ...], str]] | None = None,
) -> PageState:
    """The elements of the page that matter most for `focus_text`, and the page outline.

    `offset` continues a list at an earlier state's `next_offset`. `first_ref`
    is the number of the first reference, so references never repeat. `typed`
    holds `(frame, selector)` of every field the recorder filled or typed into;
    such a field is never listed as prefilled (AC-29).
    """
    typed = typed or set()
    settings = settings or extraction_settings()
    if settle:
        await wait_until_settled(page, settings.settle_timeout_ms)
    for attempt in range(1, _READ_ATTEMPTS + 1):
        try:
            return await _read(page, focus_text, offset, first_ref, settings, typed)
        except PlaywrightError:
            if attempt == _READ_ATTEMPTS:
                raise
            await wait_until_settled(page, settings.settle_timeout_ms)
    raise AssertionError("unreachable")


async def _read_frame(
    frame, focus: set[str], number: int, typed_selectors: Sequence[str] = ()
) -> tuple[Any, list[dict]]:
    handle = await frame.evaluate_handle(extractor_source(), {
        "maxCandidates": MAX_CANDIDATES, "focusWords": sorted(focus), "typedSelectors": list(typed_selectors),
    })
    items = await handle.evaluate("page => page.items")
    for item in items:
        item["_frame"] = number
    return handle, items


def _without_value(item: dict) -> None:
    for key in ("prefilled", "value", "value_cut"):
        item.pop(key, None)


async def _read(page, focus_text: str, offset: int, first_ref: int, settings, typed) -> PageState:
    focus = focus_words(focus_text)
    paths, frames_left_out = await readable_frames(page)
    frames: list[tuple[Any, Any]] = []
    frame_paths: list[list[str]] = []
    items: list[dict] = []
    try:
        for frame, path in paths:
            try:
                handle, found = await _read_frame(
                    frame, focus, len(frames), [selector for where, selector in typed if list(where) == path],
                )
            except PlaywrightError:
                if not path:
                    raise  # the page itself changed; extract_page reads it again
                frames_left_out += 1
                continue
            frames.append((frame, handle))
            frame_paths.append(path)
            items.extend(found)
        # Scored once, so dropping a value below does not move an element between groups.
        for item in items:
            item["_score"] = score(item, focus, focus_text)
        # sorted() is stable, so equal scores keep page order.
        ranked = sorted(items, key=lambda item: -item["_score"])
        prefilled = [item for item in ranked if item.get("prefilled")]
        for item in prefilled[MAX_PREFILLED:]:
            _without_value(item)
        elements: list[PageElement] = []
        left_out = chars = 0
        position = offset
        full = False
        size = settings.max_elements
        while position < len(ranked) and not full:
            # Groups start at fixed places, so a later call orders them the same way.
            start = position // size * size
            group = await _with_selectors(frames, ranked[start:start + size])
            # Among equal scores, an element found only by its position comes last.
            group.sort(key=lambda pair: (-pair[0]["_score"], bool(pair[1] and pair[1]["fragile"])))
            for item, selector in group[position - start:]:
                if selector is None:
                    left_out += 1
                    position += 1
                    continue
                if item.get("prefilled") and (tuple(frame_paths[item["_frame"]]), selector["selector"]) in typed:
                    # The framework built the typed field again, so the page's own mark is gone.
                    _without_value(item)
                element = PageElement(
                    ref=f"e{first_ref + len(elements)}", selector=selector["selector"], fragile=selector["fragile"],
                    frame=frame_paths[item["_frame"]], field=bool(item.get("field")),
                    name_attr=item.get("name_attr") or "",
                    **{key: item[key] for key in _SHOWN_FIELDS if key in item},
                )
                length = len(element.prompt_line()) + 1
                if elements and (len(elements) >= size or chars + length > settings.max_element_chars):
                    full = True
                    break
                elements.append(element)
                chars += length
                position += 1
        return PageState(
            outline=await _outline(page, settings.max_outline_chars) if not offset else "",
            elements=elements,
            total=len(items),
            not_shown=len(ranked) - position,
            without_unique_selector=left_out,
            frames_left_out=frames_left_out,
            next_offset=position,
        )
    finally:
        for _, handle in frames:
            try:
                await handle.dispose()
            except PlaywrightError:
                pass
