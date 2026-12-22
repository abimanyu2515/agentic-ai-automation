"""Request rules for the inspection and recording browsers (spec 0025, AC-7).

| Request                                         | Inspection | Recorder |
|-------------------------------------------------|------------|----------|
| To the target host                              | allowed    | allowed  |
| To a private, loopback, or link local address   | blocked    | blocked  |
| Page files and data calls to another public host| allowed    | allowed  |
| Main page moves to another origin               | blocked    | allowed  |
| Any redirect hop                                | checked    | checked  |

The private address rule lives in the egress proxy
(`browser_egress_proxy.py`), which every browser connection passes through,
redirect hops included. This policy is its memory: one lookup per host per
browser session, kept in the order the resolver returned it, so the proxy
connects to exactly the addresses that were checked. A failed lookup counts as
private.

A Playwright route sees only the first request of a redirect chain, so the
route here checks one thing only: during inspection, the main page may not
move to another origin. `readable_problem` checks the page's final address
before anything reads it.

Service workers are blocked through `CONTEXT_OPTIONS`.
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import socket
from dataclasses import dataclass
from typing import Optional
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

# Pass to browser.new_context(**CONTEXT_OPTIONS).
CONTEXT_OPTIONS = {"service_workers": "block"}

PRIVATE_MOVE = "The page moved to a private network address, so it was not read"
OTHER_SITE_MOVE = "The page moved to another site, so it was not read"


def origin_of(url: str) -> str:
    """scheme://host[:port] in lower case, or "" for an address without a host."""
    parts = urlsplit(url or "")
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return ""
    host = parts.hostname.lower()
    if ":" in host:
        host = f"[{host}]"
    default = {"http": 80, "https": 443}[parts.scheme]
    try:
        port = parts.port
    except ValueError:
        return ""
    return f"{parts.scheme}://{host}" + (f":{port}" if port and port != default else "")


def is_web_url(url: str) -> bool:
    """Only http and https addresses are ever opened; file:, ftp: and the rest never reach page.goto."""
    parts = urlsplit(url or "")
    return parts.scheme.lower() in ("http", "https") and bool(parts.hostname)


def host_of(url: str) -> str:
    return (urlsplit(url or "").hostname or "").lower()


def is_private_address(address: str) -> bool:
    """Anything that is not a public internet address: private, loopback, link local, reserved."""
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return True
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return not ip.is_global or ip.is_multicast


def _lookup(host: str) -> list[str]:
    """Every address of the host, in the order the resolver returned them, without repeats."""
    results = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(result[4][0] for result in results))


def is_public_host(host: str, lookup=_lookup) -> bool:
    """True when the host resolves, and only to public addresses. The target host gets no exception."""
    try:
        addresses = lookup(host)
    except (OSError, UnicodeError):
        return False  # a failed lookup counts as private
    return bool(addresses) and not any(is_private_address(address) for address in addresses)


@dataclass(frozen=True)
class HostInfo:
    private: bool
    addresses: tuple[str, ...]


class RequestPolicy:
    """The request rules for one browser session.

    `keep_origin` is True for inspection: the main page may not move to another
    origin. The recorder leaves it False, so single sign on keeps working.
    """

    def __init__(self, target_url: str, keep_origin: bool, lookup=_lookup) -> None:
        self.target_origin = origin_of(target_url)
        self.target_host = host_of(target_url)
        self.keep_origin = keep_origin
        self._lookup = lookup
        self._hosts: dict[str, asyncio.Future] = {}
        self.blocked_navigation = 0
        # Hosts the proxy refused, in order, one item per refused connection.
        self._refusals: list[str] = []
        # Hosts of main page navigations and their redirect hops, in order.
        self._navigations: list[set[str]] = []

    # Lookups

    async def resolve(self, host: str) -> HostInfo:
        """The host's addresses, and whether it is private. The target host is never private."""
        host = host.lower().strip("[]")
        if not host:
            return HostInfo(True, ())
        if host not in self._hosts:
            # Shared, so many connections to one new host make one lookup.
            self._hosts[host] = asyncio.ensure_future(self._resolve(host))
        return await asyncio.shield(self._hosts[host])

    async def _resolve(self, host: str) -> HostInfo:
        if _is_literal(host):
            addresses = (host,)
        else:
            try:
                # Odd forms such as 2130706433 are judged by what the lookup returns, never by the text.
                addresses = tuple(await asyncio.to_thread(self._lookup, host))
            except (OSError, UnicodeError):
                addresses = ()  # a failed lookup counts as private
        if host == self.target_host:
            return HostInfo(False, addresses)
        return HostInfo(not addresses or any(is_private_address(address) for address in addresses), addresses)

    async def is_private_host(self, host: str) -> bool:
        return (await self.resolve(host)).private

    # Refusals, reported by the egress proxy

    @property
    def refused(self) -> int:
        return len(self._refusals)

    @property
    def refused_hosts(self) -> set[str]:
        return set(self._refusals)

    def note_refused(self, host: str) -> None:
        self._refusals.append(host.lower().strip("[]"))

    def mark(self) -> tuple[int, int]:
        """A point in time, for `failure_reason`. Take it right before a load or an action."""
        return len(self._refusals), len(self._navigations)

    def navigated_since(self, mark: tuple[int, int]) -> bool:
        """Whether the main page started loading another page since `mark`."""
        return len(self._navigations) > mark[1]

    def failure_reason(self, mark: tuple[int, int], url: str = "") -> Optional[str]:
        """The private address reason, when a host refused since `mark` is the host of `url`
        or of a main page navigation, or one of its redirect hops, since `mark`. Otherwise None,
        so a blocked tracker on an unrelated host never changes why a load failed."""
        refused = set(self._refusals[mark[0]:])
        if not refused:
            return None
        hosts = {host_of(url)} if url else set()
        for navigation in self._navigations[mark[1]:]:
            hosts |= navigation
        return PRIVATE_MOVE if refused & hosts else None

    # The browser side

    async def problem(self, url: str, main_navigation: bool) -> Optional[str]:
        """Why the route stops a request, or None. Only the inspection origin rule lives here."""
        parts = urlsplit(url or "")
        if parts.scheme not in ("http", "https"):
            return None  # data:, blob: and the like never reach the network
        if self.keep_origin and main_navigation and origin_of(url) != self.target_origin:
            return "navigation"
        return None

    async def readable_problem(self, page) -> Optional[str]:
        """Why the page's current document may not be read, or None. Call it before every read."""
        url = page.url
        if not url.startswith(("http://", "https://")):
            return None  # an error page or about:blank holds nothing from the network
        if await self.is_private_host(host_of(url)):
            return PRIVATE_MOVE
        if self.keep_origin and origin_of(url) != self.target_origin:
            return OTHER_SITE_MOVE
        return None

    async def attach(self, context) -> None:
        if self.keep_origin:
            await context.route("**/*", self._route)
        context.on("request", self._watch_navigation)

    async def _route(self, route) -> None:
        request = route.request
        try:
            reason = await self.problem(request.url, _is_main_navigation(request))
        except Exception:  # never let a rule error open the request
            logger.warning("Request policy check failed; the request was blocked")
            reason = "error"
        if reason is None:
            await route.continue_()
            return
        self.blocked_navigation += 1
        await route.abort("blockedbyclient")

    def _watch_navigation(self, request) -> None:
        try:
            if not _is_main_navigation(request):
                return
            hosts = set()
            hop = request
            while hop is not None:
                hosts.add(host_of(hop.url))
                hop = hop.redirected_from
            self._navigations.append(hosts - {""})
        except Exception:
            pass

    def summary(self) -> str:
        """An activity note about what was blocked, or "" when nothing was. Never holds an address."""
        parts = []
        if self.refused == 1:
            parts.append("1 connection to a private network address was blocked")
        elif self.refused:
            parts.append(f"{self.refused} connections to a private network address were blocked")
        if self.blocked_navigation == 1:
            parts.append("1 move of the page to another site was blocked")
        elif self.blocked_navigation:
            parts.append(f"{self.blocked_navigation} moves of the page to another site were blocked")
        return "; ".join(parts)


def _is_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host.strip("[]").split("%", 1)[0])
        return True
    except ValueError:
        return False


def _is_main_navigation(request) -> bool:
    if not request.is_navigation_request():
        return False
    try:
        frame = request.frame
        return frame.parent_frame is None
    except Exception:
        return True  # unknown frame: treat it as the page itself, the safer choice
