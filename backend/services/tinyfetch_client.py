"""The only code that calls TinyFish (spec 0025, AC-13, AC-14).

TinyFetch is a TinyFish web service that loads a public page and returns its
HTML. It is asked only when a project's switch is on. This module holds the
rules for what may be sent, so no caller can skip them:

- a TinyFish key is set on the server
- the page is on the project's target origin
- the address has no query string, user information, or fragment
- every address the host resolves to is public; a failed lookup counts as private

The request holds page addresses and fixed options, nothing else: no
credentials, no test data, no requirement text.

After a 401, 402, or 429 the client stops calling TinyFish for a while. There
is no retry: the local browser is the fallback. Logs hold the page origin, the
result code, and the duration, never page text or the key.
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, field
from typing import Callable, Optional, Sequence
from urllib.parse import urlsplit

import httpx

from backend.services.browser_request_policy import host_of, is_public_host, is_web_url, origin_of

logger = logging.getLogger(__name__)

_FETCH_URL = "https://api.fetch.tinyfish.ai"
_MAX_URLS = 5
_PER_URL_TIMEOUT_MS = 45_000
_CACHE_TTL_SECONDS = 3600
# A larger page is cut before it is parsed.
_MAX_HTML_CHARS = 2_000_000
_PAUSE_STATUSES = (401, 402, 429)
_ERROR_CODE = re.compile(r"^[a-z_]{1,40}$")

# Why a page was not read, in words the activity panel can show.
NOT_PUBLIC = "the host is not public"
HAS_QUERY = "the address holds a query string, fragment, or user information"
OTHER_ORIGIN = "the page is not on the target site"
MOVED = "the page moved to another site"
PAUSED = "TinyFish refused the last call, so it is not asked for a while"
UNREACHABLE = "TinyFish could not be reached"
BAD_ANSWER = "TinyFish gave an unusable answer"


@dataclass(frozen=True)
class FetchedPage:
    url: str
    title: str
    html: str


@dataclass
class FetchResult:
    pages: dict[str, FetchedPage] = field(default_factory=dict)
    # Address to the reason it was not read.
    problems: dict[str, str] = field(default_factory=dict)


def _site_reader_settings():
    from backend.config.settings import get_settings

    return get_settings().site_reader


def tinyfetch_available() -> bool:
    """True when a TinyFish key is set on the server. Never tells the key."""
    return bool(_site_reader_settings().tinyfish_api_key)


class TinyFetchClient:
    def __init__(
        self,
        settings=None,
        transport: Optional[httpx.BaseTransport] = None,
        clock: Callable[[], float] = time.monotonic,
        public_host: Callable[[str], bool] = is_public_host,
    ) -> None:
        self._settings = settings
        self._transport = transport
        self._clock = clock
        self._public_host = public_host
        self._paused_until: Optional[float] = None

    @property
    def settings(self):
        return self._settings if self._settings is not None else _site_reader_settings()

    @property
    def available(self) -> bool:
        return bool(self.settings.tinyfish_api_key)

    @property
    def paused(self) -> bool:
        return self._paused_until is not None and self._clock() < self._paused_until

    def fetch(self, target_url: str, urls: Sequence[str]) -> FetchResult:
        """Read pages through TinyFish. Never raises: a page not read has a reason in `problems`."""
        result = FetchResult()
        if not self.available:
            result.problems = {url: "no TinyFish key is set" for url in urls}
            return result
        if self.paused:
            result.problems = {url: PAUSED for url in urls}
            return result
        allowed = []
        for url in urls:
            problem = self._send_problem(url, target_url)
            if problem:
                result.problems[url] = problem
            else:
                allowed.append(url)
        # Every allowed page has the target's host, so one lookup covers them all.
        if allowed and not self._public_host(host_of(target_url)):
            result.problems.update({url: NOT_PUBLIC for url in allowed})
            return result
        for start in range(0, len(allowed), _MAX_URLS):
            batch = allowed[start:start + _MAX_URLS]
            if self.paused:
                result.problems.update({url: PAUSED for url in batch})
            else:
                self._fetch_batch(target_url, batch, result)
        return result

    @staticmethod
    def _send_problem(url: str, target_url: str) -> Optional[str]:
        """Why an address must not be sent to TinyFish, or None."""
        if not is_web_url(url) or origin_of(url) != origin_of(target_url) or not origin_of(url):
            return OTHER_ORIGIN
        if "?" in url or "#" in url or "@" in urlsplit(url).netloc:
            return HAS_QUERY
        return None

    def _fetch_batch(self, target_url: str, urls: list[str], result: FetchResult) -> None:
        settings = self.settings
        origin = origin_of(target_url)
        started = time.perf_counter()
        code = "ok"
        try:
            # Redirects are not followed, so the key never goes to another host.
            with httpx.Client(
                timeout=settings.timeout_seconds, transport=self._transport, follow_redirects=False,
            ) as client:
                response = client.post(
                    _FETCH_URL,
                    headers={"X-API-Key": settings.tinyfish_api_key},
                    json={
                        "urls": urls,
                        "format": "html",
                        # Without it TinyFetch drops navigation.
                        "include_selectors": ["body"],
                        "iframe_links": False,
                        "ttl": _CACHE_TTL_SECONDS,
                        "per_url_timeout_ms": _PER_URL_TIMEOUT_MS,
                    },
                )
            code = str(response.status_code)
            if response.status_code in _PAUSE_STATUSES:
                self._paused_until = self._clock() + settings.pause_seconds
                problem = f"TinyFish refused the call ({code})"
                result.problems.update({url: problem for url in urls})
                return
            if response.status_code != 200:
                result.problems.update({url: f"TinyFish answered {code}" for url in urls})
                return
            self._read_answer(response.json(), origin, urls, result)
        except httpx.HTTPError as exc:
            code = type(exc).__name__
            result.problems.update({url: UNREACHABLE for url in urls})
        except ValueError:  # not JSON
            code = "bad_answer"
            result.problems.update({url: BAD_ANSWER for url in urls})
        finally:
            logger.info(
                "TinyFetch call: origin=%s code=%s pages=%s read=%s duration_ms=%s",
                origin, code, len(urls), sum(url in result.pages for url in urls),
                int((time.perf_counter() - started) * 1000),
            )

    @staticmethod
    def _read_answer(answer, origin: str, urls: list[str], result: FetchResult) -> None:
        """Read both `results` and `errors`: a 200 can hold failures."""
        if not isinstance(answer, dict):
            raise ValueError("unexpected answer")
        for item in answer.get("results") or []:
            url = item.get("url") if isinstance(item, dict) else None
            if url not in urls:
                continue
            final_url, html = item.get("final_url"), item.get("text")
            if final_url and origin_of(str(final_url)) != origin:
                result.problems[url] = MOVED
            elif isinstance(html, str) and html.strip():
                result.pages[url] = FetchedPage(
                    url=url, title=str(item.get("title") or "")[:200], html=html[:_MAX_HTML_CHARS],
                )
        for item in answer.get("errors") or []:
            url = item.get("url") if isinstance(item, dict) else None
            if url in urls and url not in result.pages:
                error = str(item.get("error") or "")
                result.problems[url] = f"TinyFish reported {error}" if _ERROR_CODE.match(error) else BAD_ANSWER
        for url in urls:
            if url not in result.pages:
                result.problems.setdefault(url, BAD_ANSWER)
