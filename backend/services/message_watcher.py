"""Remembers messages that show for a few seconds while a script is recorded (spec 0025, AC-21 to AC-25).

The recorder asks the LLM what to do next, which takes seconds, so a short
message such as "Added to cart" is gone before a step can check it. The saved
script has no such delay. `MessageWatcher` follows the page from the inside
(message_watcher.js) and lists the messages that appeared since the last
recorded action and have gone, each with a selector that matched exactly one
element while it was showing.

The text is untrusted page content. It is kept in memory for one recording,
and everything the page sends is checked for type and size, because the page
itself could call the binding. A watcher that fails never stops a recording.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import re
import time
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Optional

from playwright.async_api import Error as PlaywrightError
from pydantic import BaseModel

from backend.services.page_extractor import extraction_settings, extractor_source, focus_words, shared_words

logger = logging.getLogger(__name__)

_SOURCE_PATH = Path(__file__).with_name("message_watcher.js")
_BINDING = "__recordedMessages"
_STATE = f"{_BINDING}State"

# A message must appear this soon after an action finished to belong to it.
APPEARS_WITHIN_MS = 10_000
MAX_OFFERED = 10
MAX_PER_ACTION = 50
_TEXT_LIMITS = {"message": 300, "text": 200}
_SELECTOR_WAIT_S = 2
_MAX_CANDIDATES = 12
# The extractor cuts an element's text at one of these lengths.
_CUT_LENGTHS = (80, 200)

# 1 only when the selector finds the message's own element, and nothing else.
_MATCH_JS = (
    f"(found, id) => found.length === 1 && window.{_STATE} && found[0] === window.{_STATE}.element(id) ? 1 : 0"
)
# A page that navigates or closes while it is read is normal, not a broken watcher.
_LEAVING = re.compile(r"context was destroyed|navigat|closed|detached|crashed", re.IGNORECASE)


def now_ms() -> float:
    """The clock the page uses too (`Date.now()`), because the browser runs on this machine."""
    return time.time() * 1000


class Sighting(BaseModel):
    """One element showing one text, from when it became visible until it went."""

    key: str
    kind: str
    text: str
    url: str = ""
    start: float
    seen: float
    end: Optional[float] = None
    selector: str = ""
    fragile: bool = False
    selector_tried: bool = False

    @property
    def gone(self) -> bool:
        return self.end is not None

    @property
    def shown_ms(self) -> float:
        return (self.seen if self.end is None else self.end) - self.start


@lru_cache(maxsize=1)
def _init_script() -> str:
    return (
        "(() => {\n"
        "if (window !== window.top) return;\n"
        "try {\n"
        f"const rules = (\n{extractor_source()}\n)({{ maxCandidates: 0, focusWords: [] }});\n"
        f"(\n{_SOURCE_PATH.read_text(encoding='utf-8')}\n)(rules, {json.dumps(_BINDING)});\n"
        "} catch (e) {\n"
        f"window[{json.dumps(_BINDING)}]({{ failed: true }});\n"
        "}\n})();"
    )


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _squash(text: str) -> str:
    return " ".join(text.split())


class MessageWatcher:
    """The messages of one recording. Attach it before the first page opens."""

    def __init__(self, min_visible_ms: Optional[int] = None, on_failure: Optional[Callable[[], None]] = None) -> None:
        self.min_visible_ms = (
            extraction_settings().min_message_visible_ms if min_visible_ms is None else min_visible_ms
        )
        self.failed = False
        self._on_failure = on_failure
        self._page = None
        self._doc = ""
        self._sightings: dict[str, Sighting] = {}
        self._forgotten: set[str] = set()
        self._tasks: set[asyncio.Task] = set()
        # The last recorded action. Sightings count from its start.
        self._started = 0.0
        self._finished = 0.0
        # Start of the first action since then that was sent and failed.
        self._dropped_from: Optional[float] = None

    # ------------------------------------------------------------ the page

    async def attach(self, context) -> None:
        try:
            await context.expose_binding(_BINDING, self._receive)
            await context.add_init_script(_init_script())
        except Exception as exc:
            self._fail("could not start", exc)

    def watch(self, page) -> None:
        """Only this page's messages count, not those of a popup."""
        self._page = page

    def _fail(self, what: str, exc: Optional[BaseException] = None) -> None:
        if self.failed:
            return
        self.failed = True
        self._sightings.clear()
        # The error text can hold page content, so only its type is logged.
        logger.warning("Message watcher %s: %s", what, type(exc).__name__ if exc else "reported by the page")
        if self._on_failure is not None:
            self._on_failure()

    def _receive(self, source, report=None) -> None:
        """Called from the page, by the watcher's script or by anyone else in it."""
        if self.failed or source["page"] != self._page or source["frame"] != self._page.main_frame:
            return
        self._take(report)

    def _take(self, report: Any) -> None:
        if not isinstance(report, dict):
            return
        if report.get("failed") is True:
            self._fail("failed in the page")
            return
        doc = report.get("doc")
        if not isinstance(doc, str) or not 0 < len(doc) <= 60:
            return
        if report.get("hello") is True and doc != self._doc:
            # A new document: what the last one showed ended when it was last seen.
            self._doc = doc
            for sighting in self._sightings.values():
                if sighting.end is None and not sighting.key.startswith(f"{doc}:"):
                    sighting.end = sighting.seen
        sightings, live = report.get("sightings"), report.get("live")
        for raw in sightings[:500] if isinstance(sightings, list) else []:
            self._merge(doc, raw)
        for pair in live[:1000] if isinstance(live, list) else []:
            if isinstance(pair, list) and len(pair) == 2 and _number(pair[0]) and _number(pair[1]):
                known = self._sightings.get(f"{doc}:{pair[0]}")
                if known and known.end is None:
                    known.seen = max(known.seen, pair[1])

    def _merge(self, doc: str, raw: Any) -> None:
        """Add or update one sighting. Reports can repeat or arrive late, so this gives the same result."""
        if not isinstance(raw, dict) or raw.get("kind") not in tuple(_TEXT_LIMITS):
            return
        number, text, start, seen, end = (raw.get(name) for name in ("id", "text", "start", "seen", "end"))
        if not all(map(_number, (number, start, seen))) or not (end is None or _number(end)) or not isinstance(text, str):
            return
        key = f"{doc}:{number}"
        sighting = self._sightings.get(key)
        if sighting is None:
            if start < self._started or key in self._forgotten:
                return
            text = _squash(text)[:_TEXT_LIMITS[raw["kind"]]]
            if not text:
                return
            url = raw.get("url")
            sighting = Sighting(
                key=key, kind=raw["kind"], text=text, url=url[:2000] if isinstance(url, str) else "",
                start=start, seen=max(start, seen),
            )
            self._sightings[key] = sighting
            self._limit()
        sighting.seen = max(sighting.seen, seen)
        if end is not None:
            sighting.end = max(sighting.start, end)
        elif raw.get("ready") is True and not sighting.selector_tried and key in self._sightings:
            sighting.selector_tried = True
            task = asyncio.ensure_future(self._find_selector(sighting, number))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

    def _limit(self) -> None:
        """Keep 50 per action. Other text goes before messages, the oldest first."""
        while len(self._sightings) > MAX_PER_ACTION:
            oldest = min(self._sightings.values(), key=lambda one: (one.kind == "message", one.start))
            del self._sightings[oldest.key]
            self._forgotten.add(oldest.key)

    async def _find_selector(self, sighting: Sighting, number: float) -> None:
        """The first of the extractor's selectors that matches only this element, while it shows."""
        page = self._page
        try:
            candidates = await page.evaluate(f"id => window.{_STATE} ? window.{_STATE}.selectors(id) : null", number)
            for candidate in candidates[:_MAX_CANDIDATES] if isinstance(candidates, list) else []:
                selector = candidate.get("selector") if isinstance(candidate, dict) else None
                if not isinstance(selector, str) or not 0 < len(selector) <= 1000:
                    continue
                try:
                    matched = await page.locator(selector).evaluate_all(_MATCH_JS, number) == 1
                except PlaywrightError as exc:
                    if _LEAVING.search(str(exc)):
                        return
                    continue
                if matched:
                    sighting.selector, sighting.fragile = selector, candidate.get("fragile") is True
                    return
        except PlaywrightError:
            return  # the message or its page has gone, so it has no selector
        except Exception as exc:
            self._fail("could not read a message", exc)

    async def refresh(self) -> None:
        """Take in what the page has not reported yet, so a message that just ended is not missed."""
        if self.failed or self._page is None:
            return
        try:
            self._take(await self._page.evaluate(f"() => window.{_STATE} ? window.{_STATE}.report() : null"))
        except Exception as exc:
            if not (isinstance(exc, PlaywrightError) and _LEAVING.search(str(exc))):
                self._fail("could not be read", exc)
                return
        if self._tasks:
            await asyncio.wait(set(self._tasks), timeout=_SELECTOR_WAIT_S)

    # ------------------------------------------------------------ the recording

    def action_recorded(self, started: float, finished: float) -> None:
        """A click, fill, select, key press, or the first page load worked. Older messages no longer count."""
        self._started, self._finished, self._dropped_from = started, finished, None
        self._sightings = {key: one for key, one in self._sightings.items() if one.start >= started}

    def action_failed(self, started: float) -> None:
        """An action was sent and failed. What followed it would not appear in the script."""
        self._dropped_from = started if self._dropped_from is None else min(self._dropped_from, started)

    def _current(self) -> list[Sighting]:
        latest = self._finished + APPEARS_WITHIN_MS
        return [
            one for one in self._sightings.values()
            if self._started <= one.start <= latest and (self._dropped_from is None or one.start < self._dropped_from)
        ]

    def after_action_ms(self, sighting: Sighting) -> float:
        return sighting.start - self._finished

    def offered(self, focus_text: str) -> list[Sighting]:
        """The vanished messages a check may use now, most related to the step first."""
        focus = focus_words(focus_text)
        ranked = sorted(
            (
                (shared_words(one.text, focus), one) for one in self._current()
                if one.gone and one.selector and one.shown_ms >= self.min_visible_ms
            ),
            key=lambda pair: (-pair[0], pair[1].kind != "message", -pair[1].start),
        )
        found: dict[tuple[str, str], Sighting] = {}
        for shared, one in ranked:
            if shared or one.kind == "message":
                found.setdefault((one.selector, one.text), one)
        return list(found.values())[:MAX_OFFERED]

    def find(self, selector: str, text: str) -> Optional[Sighting]:
        """The latest sighting of a listed element, by its selector and the text the list showed."""
        text = _squash(text)
        if not text:
            return None
        matches = [
            one for one in self._current()
            if (one.text == text or (len(text) in _CUT_LENGTHS and one.text.startswith(text)))
            and one.selector in (selector, "")
        ]
        return max(matches, key=lambda one: (bool(one.selector), one.start), default=None)

    def shown_by(self, selector: str, text: str) -> Optional[Sighting]:
        """What the element a check just passed on is showing, when that appeared after the last action."""
        matches = [one for one in self._current() if one.selector == selector]
        return max(matches, key=lambda one: one.start, default=None) or self.find(selector, text)

    def too_brief(self, focus_text: str) -> list[Sighting]:
        """Messages the step is about that went before they could be checked (AC-23)."""
        focus = focus_words(focus_text)
        return [
            one for one in self._current()
            if one.gone and one.shown_ms < self.min_visible_ms and shared_words(one.text, focus)
        ]
