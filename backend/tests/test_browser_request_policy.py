"""Request rules for the inspection and recording browsers (spec 0025, AC-7).

The private address rule lives in the egress proxy; `test_browser_egress_proxy.py`
covers the proxy itself. The browser tests here launch Chromium through it against
a local server, so they skip when no browser is installed. `localhost` stands in
for a private host: it resolves to a loopback address but is not the target host
`127.0.0.1`.
"""

import asyncio
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from backend.agents.application_reconnaissance_agent import ApplicationReconnaissanceAgent
from backend.services.browser_egress_proxy import guarded_browser
from backend.services.browser_request_policy import (
    CONTEXT_OPTIONS,
    PRIVATE_MOVE,
    RequestPolicy,
    is_private_address,
    is_web_url,
    origin_of,
)


def _lookup(table):
    def lookup(host):
        if host not in table:
            raise OSError("no such host")
        return list(table[host])

    return lookup


def test_private_loopback_link_local_and_reserved_addresses_are_private():
    for address in ("10.0.0.1", "192.168.1.1", "127.0.0.1", "169.254.169.254", "::1", "fe80::1%eth0",
                    "::ffff:10.0.0.1", "100.64.0.1", "0.0.0.0", "224.0.0.1", "not an address"):
        assert is_private_address(address), address
    assert not is_private_address("93.184.216.34")
    assert not is_private_address("2606:2800:220:1:248:1893:25c8:1946")


def test_origin_drops_default_ports_credentials_and_paths():
    assert origin_of("https://user:pw@Shop.Example:443/a?b=1") == "https://shop.example"
    assert origin_of("http://127.0.0.1:8080/x") == "http://127.0.0.1:8080"
    assert origin_of("data:text/html,hi") == ""


def test_each_host_is_judged_by_its_looked_up_addresses_once_per_session():
    async def run():
        lookups = []
        table = {"cdn.example": ["93.184.216.34"], "intranet.example": ["10.1.2.3"],
                 "mixed.example": ["93.184.216.34", "127.0.0.1"], "shop.example": ["10.9.9.9"],
                 "v6.example": ["2606:2800:220:1:248:1893:25c8:1946", "93.184.216.34"]}

        def lookup(host):
            lookups.append(host)
            return _lookup(table)(host)

        policy = RequestPolicy("http://shop.example/", keep_origin=True, lookup=lookup)
        results = {host: await policy.resolve(host) for host in (
            "shop.example", "cdn.example", "intranet.example", "mixed.example", "nowhere.example",
            "169.254.169.254", "[::1]", "v6.example",
        )}
        await policy.resolve("CDN.example")
        return results, lookups

    results, lookups = asyncio.run(run())

    # The target host is allowed even though it is private, and it is connected to the same way.
    assert (results["shop.example"].private, results["shop.example"].addresses) == (False, ("10.9.9.9",))
    assert not results["cdn.example"].private
    assert results["intranet.example"].private and results["mixed.example"].private
    # A failed lookup counts as private; literal addresses are their own one item list.
    assert results["nowhere.example"].private and results["nowhere.example"].addresses == ()
    assert results["169.254.169.254"].addresses == ("169.254.169.254",) and results["169.254.169.254"].private
    assert results["[::1]"].addresses == ("::1",) and results["[::1]"].private
    # The order the lookup returned is kept, with no preference for IPv4 or IPv6.
    assert results["v6.example"].addresses == ("2606:2800:220:1:248:1893:25c8:1946", "93.184.216.34")
    assert lookups.count("cdn.example") == 1 and "169.254.169.254" not in lookups


def test_a_numeric_host_is_judged_by_its_lookup_never_by_its_text():
    """2130706433 is 127.0.0.1 to most resolvers; whatever this one says, it is never public."""
    async def run():
        return await RequestPolicy("http://shop.example/", keep_origin=True).resolve("2130706433")

    info = asyncio.run(run())
    assert info.private
    assert info.addresses in ((), ("127.0.0.1",))


def test_the_route_keeps_only_the_inspection_origin_rule():
    async def run():
        inspection = RequestPolicy("http://shop.example/", keep_origin=True, lookup=_lookup({}))
        recorder = RequestPolicy("http://shop.example/", keep_origin=False, lookup=_lookup({}))
        return {
            "private file": await inspection.problem("http://10.0.0.5/lib.js", False),
            "leave": await inspection.problem("https://cdn.example/", True),
            "stay": await inspection.problem("http://shop.example/cart", True),
            "sso": await recorder.problem("https://cdn.example/login", True),
            "data": await inspection.problem("data:text/html,x", True),
        }

    # The private address rule is the proxy's, so the route never sees it.
    assert asyncio.run(run()) == {"private file": None, "leave": "navigation", "stay": None, "sso": None, "data": None}


def test_only_http_and_https_addresses_are_opened():
    assert is_web_url("https://shop.example/") and is_web_url("HTTP://shop.example")
    for url in ("file:///etc/passwd", "ftp://files.example/", "javascript:alert(1)", "http:///x", ""):
        assert not is_web_url(url), url


class _Site(BaseHTTPRequestHandler):
    pages: dict = {}
    hits: list = []

    def log_message(self, *args):
        pass

    def do_GET(self):
        self.hits.append(f"{self.headers['Host'].split(':')[0]}{self.path}")
        page = self.pages.get(self.path)
        if isinstance(page, tuple):
            self.send_response(302)
            self.send_header("Location", page[1])
            self.end_headers()
            return
        self.send_response(200 if page is not None else 404)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write((page or "").encode())


@pytest.fixture()
def site():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    _Site.hits = []
    port = server.server_port
    _Site.pages = {
        "/": (
            f'<h1>Shop</h1><button>Buy</button><img src="http://localhost:{port}/private.png">'
            '<img src="http://169.254.169.254/latest/meta-data">'
            f'<a id="away" href="http://localhost:{port}/away">Away</a>'
        ),
        "/to-private": ("redirect", f"http://localhost:{port}/secret"),
        "/with-script": '<h1>Shop</h1><script src="/script.js"></script>',
        "/script.js": ("redirect", f"http://localhost:{port}/evil.js"),
        "/evil.js": "document.title = 'ran'",
        "/secret": "<h1>Internal</h1><button>Admin</button>",
        "/away": "<p>away</p>",
    }
    yield f"http://127.0.0.1:{port}", port
    server.shutdown()


def _in_browser(target, use, keep_origin=True):
    async def run():
        from playwright.async_api import async_playwright

        policy = RequestPolicy(f"{target}/", keep_origin=keep_origin)
        async with async_playwright() as playwright:
            try:
                guard = guarded_browser(playwright, policy, headless=True)
                browser = await guard.__aenter__()
            except Exception as exc:  # pragma: no cover - depends on the machine
                pytest.skip(f"Chromium is not available: {exc}")
            try:
                context = await browser.new_context(**CONTEXT_OPTIONS)
                await policy.attach(context)
                return await use(await context.new_page(), policy)
            finally:
                await guard.__aexit__(None, None, None)

    return asyncio.run(run())


def test_inspection_reads_the_target_and_blocks_private_hosts_and_leaving(site):
    target, port = site
    agent = ApplicationReconnaissanceAgent()

    async def use(page, policy):
        info = await agent._inspect_page(page, f"{target}/", [], False, policy)
        await page.click("#away")
        await page.wait_for_timeout(300)
        return info, page.url, policy

    info, url, policy = _in_browser(target, use)

    assert [element["name"] for element in info["elements"] if element["role"] == "button"] == ["Buy"]
    assert "localhost/private.png" not in _Site.hits and "localhost/away" not in _Site.hits
    assert policy.refused_hosts == {"localhost", "169.254.169.254"} and policy.blocked_navigation == 1
    # The blocked move leaves Chromium on its error page, never on the other site.
    assert "localhost" not in url
    assert "localhost" not in policy.summary() and "169.254" not in policy.summary()


def test_a_redirect_to_a_private_host_is_never_read(site):
    target, _ = site
    agent = ApplicationReconnaissanceAgent()

    async def use(page, policy):
        return await agent._inspect_page(page, f"{target}/to-private", [], False, policy), policy

    info, policy = _in_browser(target, use)

    assert info["error"] == PRIVATE_MOVE
    assert info["elements"] == [] and policy.refused_hosts == {"localhost"}
    # The proxy answered the hop itself; the private server never saw it.
    assert "localhost/secret" not in _Site.hits


def test_service_workers_are_blocked():
    assert CONTEXT_OPTIONS == {"service_workers": "block"}


class _FakePage:
    def __init__(self, url):
        self.url = url


def test_origin_of_refuses_addresses_it_cannot_name():
    assert origin_of("ftp://files.example/x") == ""
    assert origin_of("http://shop.example:99999/") == ""
    assert origin_of("http:///no-host") == ""
    assert origin_of("http://[::1]:8080/a") == "http://[::1]:8080"
    assert origin_of("HTTPS://Shop.Example:8443") == "https://shop.example:8443"


def test_a_page_is_readable_only_on_the_target_origin_and_a_public_host():
    """AC-7: inspection reads only the target origin; error pages hold nothing from the network."""
    lookup = _lookup({"shop.example": ["93.184.216.34"], "other.example": ["93.184.216.35"],
                      "intranet.example": ["10.0.0.5"]})

    async def run():
        inspection = RequestPolicy("http://shop.example/", keep_origin=True, lookup=lookup)
        recorder = RequestPolicy("http://shop.example/", keep_origin=False, lookup=lookup)
        return {
            "target": await inspection.readable_problem(_FakePage("http://shop.example/cart")),
            "other": await inspection.readable_problem(_FakePage("https://other.example/")),
            "private": await inspection.readable_problem(_FakePage("http://intranet.example/")),
            "error page": await inspection.readable_problem(_FakePage("chrome-error://chromewebdata/")),
            "blank": await inspection.readable_problem(_FakePage("about:blank")),
            "recorder other": await recorder.readable_problem(_FakePage("https://other.example/login")),
            "recorder private": await recorder.readable_problem(_FakePage("http://intranet.example/")),
        }

    assert asyncio.run(run()) == {
        "target": None,
        "other": "The page moved to another site, so it was not read",
        "private": "The page moved to a private network address, so it was not read",
        "error page": None,
        "blank": None,
        "recorder other": None,
        "recorder private": "The page moved to a private network address, so it was not read",
    }


def test_the_summary_is_empty_when_nothing_was_blocked_and_never_names_an_address():
    policy = RequestPolicy("http://shop.example/", keep_origin=True)
    assert policy.summary() == ""

    policy.note_refused("intranet.example")
    policy.blocked_navigation = 1
    assert policy.summary() == (
        "1 connection to a private network address was blocked; 1 move of the page to another site was blocked"
    )

    policy.note_refused("[::1]")
    policy.blocked_navigation = 3
    assert policy.summary() == (
        "2 connections to a private network address were blocked; 3 moves of the page to another site were blocked"
    )
    assert "intranet" not in policy.summary() and "::1" not in policy.summary()


class _FakeFrame:
    parent_frame = None


class _FakeRequest:
    def __init__(self, url, navigation=False, redirected_from=None):
        self.url = url
        self._navigation = navigation
        self.frame = _FakeFrame()
        self.redirected_from = redirected_from

    def is_navigation_request(self):
        return self._navigation


class _FakeRoute:
    def __init__(self, request):
        self.request = request
        self.outcome = None

    async def continue_(self):
        self.outcome = "continued"

    async def abort(self, reason):
        self.outcome = f"aborted:{reason}"


def test_the_route_blocks_leaving_and_lets_everything_else_through():
    async def run():
        policy = RequestPolicy("http://shop.example/", keep_origin=True, lookup=_lookup({}))
        routes = {
            "file": _FakeRoute(_FakeRequest("https://cdn.example/lib.js")),
            "private file": _FakeRoute(_FakeRequest("http://169.254.169.254/latest")),
            "leave": _FakeRoute(_FakeRequest("https://cdn.example/", navigation=True)),
        }
        for route in routes.values():
            await policy._route(route)
        return {name: route.outcome for name, route in routes.items()}, policy

    outcomes, policy = asyncio.run(run())

    assert outcomes == {"file": "continued", "private file": "continued", "leave": "aborted:blockedbyclient"}
    assert (policy.refused, policy.blocked_navigation) == (0, 1)


def test_a_failed_load_gets_the_private_reason_only_for_its_own_hosts():
    """AC-7: a blocked tracker on an unrelated host never changes why a load failed."""
    policy = RequestPolicy("http://shop.example/", keep_origin=False, lookup=_lookup({}))

    # A tracker refused while the page failed for another reason.
    mark = policy.mark()
    policy._watch_navigation(_FakeRequest("http://shop.example/", navigation=True))
    policy.note_refused("tracker.internal")
    assert policy.failure_reason(mark, "http://shop.example/") is None

    # The requested address itself was refused.
    mark = policy.mark()
    policy.note_refused("intranet.example")
    assert policy.failure_reason(mark, "http://intranet.example/x") == PRIVATE_MOVE

    # A hop of the redirect chain was refused; the hop's request names where it came from.
    mark = policy.mark()
    first = _FakeRequest("https://cdn.example/start", navigation=True)
    policy._watch_navigation(first)
    policy._watch_navigation(_FakeRequest("https://10.0.0.5/admin", navigation=True, redirected_from=first))
    policy.note_refused("10.0.0.5")
    assert policy.failure_reason(mark) == PRIVATE_MOVE

    # A refusal from before the mark does not count.
    assert policy.failure_reason(policy.mark(), "http://intranet.example/x") is None
    # Requests that are not the main page's navigations are not part of the chain.
    mark = policy.mark()
    policy._watch_navigation(_FakeRequest("http://pixel.internal/p.gif"))
    policy.note_refused("pixel.internal")
    assert policy.failure_reason(mark) is None


def test_a_public_script_that_redirects_to_a_private_host_never_reaches_it_or_runs(site):
    """AC-7, measured flaw of 2026-12-19: the hop used to skip the route and run in the page."""
    target, _ = site

    async def use(page, policy):
        await page.goto(f"{target}/with-script", wait_until="load")
        return await page.title(), policy

    for keep_origin in (True, False):  # inspection, then the recorder's rules
        _Site.hits.clear()
        title, policy = _in_browser(target, use, keep_origin=keep_origin)
        assert "localhost/evil.js" not in _Site.hits
        assert title == "" and policy.refused_hosts == {"localhost"}


def test_the_target_host_is_reached_through_the_proxy_even_on_a_private_address(site):
    target, _ = site

    async def use(page, policy):
        await page.goto(f"{target}/", wait_until="load")
        return await page.inner_text("h1"), policy

    heading, policy = _in_browser(target, use)
    assert heading == "Shop" and "127.0.0.1/" in _Site.hits


def test_recording_stops_when_the_main_page_redirects_to_a_private_host(site):
    """AC-7: the recorder never reads or acts on a page that moved to a private address."""
    from backend.agents import script_generator_agent

    target, _ = site

    class NoLLM:
        def structured_generate(self, **kwargs):  # pragma: no cover - must never be reached
            raise AssertionError("the page must not be read")

    try:
        asyncio.run(script_generator_agent._record_verified_trace(
            target_url=f"{target}/to-private", steps=["Click Admin"], test_title="Shop",
            llm=NoLLM(), username=None, password=None,
        ))
    except RuntimeError as err:
        if "Executable doesn't exist" in str(err):  # pragma: no cover - depends on the machine
            pytest.skip("Chromium is not available")
        assert str(err) == f"Recording stopped at step 1: {PRIVATE_MOVE}"
    else:
        pytest.fail("recording went on")
    assert "localhost/secret" not in _Site.hits
