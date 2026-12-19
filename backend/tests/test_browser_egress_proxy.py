"""The egress proxy of the inspection and recorder browsers (spec 0025, AC-7, AC-26).

No browser here: a raw client speaks to the proxy, and a local server stands in
for the upstream site. A fake `connect` records which address the proxy dialled,
so the tests can use public addresses without leaving the machine.
"""

import asyncio
import socket

import pytest

from backend.agents.application_reconnaissance_agent import ApplicationReconnaissanceAgent
from backend.services import browser_egress_proxy
from backend.services.browser_egress_proxy import (
    BLOCKED_BODY,
    GUARD_UNAVAILABLE,
    EgressProxy,
    NetworkGuardUnavailable,
    split_target,
)
from backend.services.browser_request_policy import RequestPolicy


def _lookup(table):
    def lookup(host):
        if host not in table:
            raise OSError("no such host")
        return list(table[host])

    return lookup


async def _upstream():
    """A tiny HTTP server that answers every request with what it received."""
    received = []

    async def handle(reader, writer):
        head = await reader.readuntil(b"\r\n\r\n")
        body = b""
        text = head.decode("latin-1")
        for line in text.split("\r\n"):
            if line.lower().startswith("content-length:"):
                body = await reader.readexactly(int(line.split(":", 1)[1]))
        if "transfer-encoding: chunked" in text.lower():
            while True:
                size = int((await reader.readuntil(b"\r\n")).strip(), 16)
                if size == 0:
                    await reader.readuntil(b"\r\n")
                    break
                body += (await reader.readexactly(size + 2))[:-2]
        received.append((text, body))
        reply = b"seen:" + body
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % len(reply) + reply)
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    return server, server.sockets[0].getsockname()[1], received


async def _echo():
    async def handle(reader, writer):
        while data := await reader.read(1024):
            writer.write(data)
            await writer.drain()
        writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    return server, server.sockets[0].getsockname()[1]


async def _ask(proxy, raw: bytes) -> bytes:
    host, port = proxy.address.removeprefix("http://").split(":")
    reader, writer = await asyncio.open_connection(host, int(port))
    writer.write(raw)
    await writer.drain()
    answer = await asyncio.wait_for(reader.read(), 5)
    writer.close()
    return answer


def _dialler(port, dialled, unreachable=()):
    """Connect to the local server whatever address was asked for, and note the address."""
    async def connect(address, _port):
        dialled.append(address)
        if address in unreachable:
            raise ConnectionRefusedError()
        return await asyncio.open_connection("127.0.0.1", port)

    return connect


def test_split_target_reads_both_request_forms():
    assert split_target("CONNECT", "Shop.Example:443") == ("shop.example", 443, "")
    assert split_target("CONNECT", "[::1]:8443") == ("::1", 8443, "")
    assert split_target("GET", "http://shop.example/a?b=1") == ("shop.example", 80, "/a?b=1")
    assert split_target("GET", "ws://[::1]:9000") == ("::1", 9000, "/")
    for method, target in (("CONNECT", "shop.example"), ("CONNECT", "shop.example:99999"),
                           ("GET", "/relative"), ("GET", "https://shop.example/"), ("GET", "ftp://x/")):
        with pytest.raises(ValueError):
            split_target(method, target)


@pytest.mark.parametrize("raw", [
    b"GET http://127.0.0.1:{port}/ HTTP/1.1\r\nHost: x\r\n\r\n",
    b"GET http://localhost:{port}/ HTTP/1.1\r\nHost: x\r\n\r\n",
    b"GET http://[::1]:{port}/ HTTP/1.1\r\nHost: x\r\n\r\n",
    b"CONNECT 169.254.169.254:443 HTTP/1.1\r\n\r\n",
    b"CONNECT intranet.example:443 HTTP/1.1\r\n\r\n",
    b"GET http://2130706433:{port}/ HTTP/1.1\r\nHost: x\r\n\r\n",
])
def test_a_private_host_that_is_not_the_target_is_refused(raw):
    async def run():
        server, port, received = await _upstream()
        policy = RequestPolicy("http://shop.example/", keep_origin=False,
                               lookup=_lookup({"localhost": ["127.0.0.1"], "intranet.example": ["10.1.2.3"]}))
        async with EgressProxy(policy) as proxy:
            answer = await _ask(proxy, raw.replace(b"{port}", str(port).encode()))
        server.close()
        return answer, received, policy

    answer, received, policy = asyncio.run(run())
    assert answer.startswith(b"HTTP/1.1 403") and answer.endswith(BLOCKED_BODY)
    # Nothing was written to the private host, and the answer never names an address.
    assert received == [] and policy.refused == 1
    assert b"127.0.0.1" not in answer and b"169.254" not in answer


def test_a_plain_request_goes_out_in_path_form_without_proxy_headers_and_with_its_body():
    async def run():
        server, port, received = await _upstream()
        policy = RequestPolicy(f"http://127.0.0.1:{port}/", keep_origin=False)
        async with EgressProxy(policy) as proxy:
            plain = await _ask(proxy, (
                f"POST http://127.0.0.1:{port}/form?a=1 HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
                "Proxy-Authorization: secret\r\nProxy-Connection: keep-alive\r\nConnection: keep-alive\r\n"
                "Content-Length: 5\r\n\r\nhello"
            ).encode())
            chunked = await _ask(proxy, (
                f"POST http://127.0.0.1:{port}/c HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked\r\n\r\n"
                "3\r\nabc\r\n2\r\nde\r\n0\r\n\r\n"
            ).encode())
        server.close()
        return plain, chunked, received

    plain, chunked, received = asyncio.run(run())
    assert plain.endswith(b"seen:hello") and chunked.endswith(b"seen:abcde")
    head, body = received[0]
    assert head.startswith("POST /form?a=1 HTTP/1.1\r\n") and body == b"hello"
    assert "Proxy-" not in head and "Connection: close" in head and "keep-alive" not in head


def test_a_tunnel_copies_bytes_both_ways_to_the_checked_address():
    async def run():
        server, port = await _echo()
        policy = RequestPolicy("https://shop.example/", keep_origin=False,
                               lookup=_lookup({"cdn.example": ["93.184.216.34"]}))
        dialled = []
        async with EgressProxy(policy, connect=_dialler(port, dialled)) as proxy:
            host, proxy_port = proxy.address.removeprefix("http://").split(":")
            reader, writer = await asyncio.open_connection(host, int(proxy_port))
            writer.write(b"CONNECT cdn.example:443 HTTP/1.1\r\n\r\n")
            established = await reader.readuntil(b"\r\n\r\n")
            writer.write(b"ping")
            await writer.drain()
            echoed = await asyncio.wait_for(reader.readexactly(4), 5)
            writer.close()
        server.close()
        return established, echoed, dialled

    established, echoed, dialled = asyncio.run(run())
    assert established.startswith(b"HTTP/1.1 200") and echoed == b"ping"
    assert dialled == ["93.184.216.34"]


def test_a_host_that_changes_its_answer_is_dialled_only_at_the_checked_address():
    """AC-7: the lookup runs once per session, so a second, private answer is never used."""
    answers = iter([["93.184.216.34"], ["127.0.0.1"]])
    calls = []

    async def run():
        server, port, _ = await _upstream()
        policy = RequestPolicy("http://shop.example/", keep_origin=False,
                               lookup=lambda host: (calls.append(host), next(answers))[1])
        dialled = []
        async with EgressProxy(policy, connect=_dialler(port, dialled)) as proxy:
            for _ in range(2):
                await _ask(proxy, b"GET http://rebind.example/ HTTP/1.1\r\nHost: rebind.example\r\n\r\n")
        server.close()
        return dialled, policy

    dialled, policy = asyncio.run(run())
    assert dialled == ["93.184.216.34", "93.184.216.34"] and calls == ["rebind.example"]
    assert policy.refused == 0


def test_the_second_address_is_used_when_the_first_cannot_be_reached():
    async def run():
        server, port, _ = await _upstream()
        policy = RequestPolicy("http://shop.example/", keep_origin=False,
                               lookup=_lookup({"two.example": ["93.184.216.34", "93.184.216.35"]}))
        dialled = []
        connect = _dialler(port, dialled, unreachable={"93.184.216.34"})
        async with EgressProxy(policy, connect=connect) as proxy:
            answer = await _ask(proxy, b"GET http://two.example/ HTTP/1.1\r\nHost: two.example\r\n\r\n")
        server.close()
        return answer, dialled, policy

    answer, dialled, policy = asyncio.run(run())
    assert answer.startswith(b"HTTP/1.1 200") and dialled == ["93.184.216.34", "93.184.216.35"]
    assert policy.refused == 0


def test_when_every_address_fails_the_answer_is_502_and_no_refusal_is_counted():
    async def run():
        policy = RequestPolicy("http://shop.example/", keep_origin=False,
                               lookup=_lookup({"down.example": ["93.184.216.34"]}))
        async with EgressProxy(policy, connect=_dialler(1, [], unreachable={"93.184.216.34"})) as proxy:
            answer = await _ask(proxy, b"CONNECT down.example:443 HTTP/1.1\r\n\r\n")
        return answer, policy

    answer, policy = asyncio.run(run())
    assert answer.startswith(b"HTTP/1.1 502") and policy.refused == 0


def test_the_target_host_may_use_any_port_even_on_a_private_address():
    async def run():
        server, port, received = await _upstream()
        policy = RequestPolicy("http://127.0.0.1:3000/", keep_origin=False)
        async with EgressProxy(policy) as proxy:
            answer = await _ask(proxy, f"GET http://127.0.0.1:{port}/api HTTP/1.1\r\nHost: x\r\n\r\n".encode())
        server.close()
        return answer, received

    answer, received = asyncio.run(run())
    assert answer.startswith(b"HTTP/1.1 200") and received[0][0].startswith("GET /api ")


def test_bad_requests_are_refused_without_a_connection():
    async def run():
        policy = RequestPolicy("http://shop.example/", keep_origin=False, lookup=_lookup({}))
        async with EgressProxy(policy) as proxy:
            no_port = await _ask(proxy, b"CONNECT shop.example HTTP/1.1\r\n\r\n")
            relative = await _ask(proxy, b"GET / HTTP/1.1\r\nHost: shop.example\r\n\r\n")
            huge = await _ask(proxy, b"GET http://shop.example/ HTTP/1.1\r\nX: " + b"a" * 70_000 + b"\r\n\r\n")
        return no_port, relative, huge, policy

    no_port, relative, huge, policy = asyncio.run(run())
    assert no_port.startswith(b"HTTP/1.1 400") and relative.startswith(b"HTTP/1.1 400")
    assert huge.startswith(b"HTTP/1.1 431") and policy.refused == 0


def test_a_check_that_fails_refuses_the_connection_instead_of_letting_it_out():
    def broken_lookup(host):
        raise ValueError("resolver bug")

    async def run():
        policy = RequestPolicy("http://shop.example/", keep_origin=False, lookup=broken_lookup)
        async with EgressProxy(policy) as proxy:
            answer = await _ask(proxy, b"CONNECT cdn.example:443 HTTP/1.1\r\n\r\n")
        return answer, policy

    answer, policy = asyncio.run(run())
    assert answer.startswith(b"HTTP/1.1 403") and policy.refused == 1


def test_an_idle_tunnel_is_closed():
    async def run():
        server, port = await _echo()
        policy = RequestPolicy("https://shop.example/", keep_origin=False,
                               lookup=_lookup({"cdn.example": ["93.184.216.34"]}))
        async with EgressProxy(policy, connect=_dialler(port, []), idle_timeout=0.3) as proxy:
            host, proxy_port = proxy.address.removeprefix("http://").split(":")
            reader, writer = await asyncio.open_connection(host, int(proxy_port))
            writer.write(b"CONNECT cdn.example:443 HTTP/1.1\r\n\r\n")
            await reader.readuntil(b"\r\n\r\n")
            rest = await asyncio.wait_for(reader.read(), 5)  # ends when the proxy closes
            writer.close()
        server.close()
        return rest

    assert asyncio.run(run()) == b""


def test_closing_the_proxy_ends_open_tunnels():
    async def run():
        server, port = await _echo()
        policy = RequestPolicy("https://shop.example/", keep_origin=False,
                               lookup=_lookup({"cdn.example": ["93.184.216.34"]}))
        proxy = EgressProxy(policy, connect=_dialler(port, []))
        await proxy.__aenter__()
        host, proxy_port = proxy.address.removeprefix("http://").split(":")
        reader, writer = await asyncio.open_connection(host, int(proxy_port))
        writer.write(b"CONNECT cdn.example:443 HTTP/1.1\r\n\r\n")
        await reader.readuntil(b"\r\n\r\n")
        await asyncio.wait_for(proxy.close(), 2)
        rest = await asyncio.wait_for(reader.read(), 2)
        server.close()
        return rest

    assert asyncio.run(run()) == b""


def test_the_proxy_listens_on_loopback_only():
    async def run():
        async with EgressProxy(RequestPolicy("http://shop.example/", keep_origin=False)) as proxy:
            return proxy.address

    assert asyncio.run(run()).startswith("http://127.0.0.1:")


def _cannot_bind(self):
    raise OSError("address in use")


def test_a_proxy_that_cannot_bind_raises_network_guard_unavailable(monkeypatch):
    monkeypatch.setattr(EgressProxy, "_open_socket", _cannot_bind)

    async def run():
        async with EgressProxy(RequestPolicy("http://shop.example/", keep_origin=False)):
            pass

    with pytest.raises(NetworkGuardUnavailable, match="network guard could not start"):
        asyncio.run(run())


def test_inspection_reads_no_page_when_the_guard_cannot_start(monkeypatch):
    """AC-26: one error page per requested address, and an activity note that says why."""
    monkeypatch.setattr(EgressProxy, "_open_socket", _cannot_bind)
    notes = []
    monkeypatch.setattr(
        "backend.agents.application_reconnaissance_agent.record_activity",
        lambda name, message, *args, **kwargs: notes.append(message),
    )
    agent = ApplicationReconnaissanceAgent()

    context = asyncio.run(agent._reconnoiter(None, "https://shop.example/", [], urls=[
        "https://shop.example/", "https://shop.example/cart",
    ]))

    assert [page["error"] for page in context["pages"]] == [GUARD_UNAVAILABLE, GUARD_UNAVAILABLE]
    assert all(page["elements"] == [] for page in context["pages"])
    assert notes == [f"Inspection: {GUARD_UNAVAILABLE}"]


def test_recording_does_not_start_when_the_guard_cannot_start(monkeypatch):
    """AC-26: recording raises before any page opens, with the same reason."""
    from backend.agents import script_generator_agent

    monkeypatch.setattr(EgressProxy, "_open_socket", _cannot_bind)
    notes = []
    monkeypatch.setattr(script_generator_agent, "record_activity",
                        lambda name, message, *args, **kwargs: notes.append(message))

    with pytest.raises(NetworkGuardUnavailable, match="network guard could not start"):
        asyncio.run(script_generator_agent._record_verified_trace(
            target_url="https://shop.example/", steps=["Open the page"], test_title="Shop",
            llm=None, username=None, password=None,
        ))
    assert notes[-1].endswith(GUARD_UNAVAILABLE)


def test_the_browser_is_launched_through_the_proxy_with_the_flags_that_keep_traffic_on_it():
    class FakeBrowser:
        closed = False

        async def close(self):
            FakeBrowser.closed = True

    class FakeChromium:
        options = None

        async def launch(self, **options):
            FakeChromium.options = options
            return FakeBrowser()

    class FakePlaywright:
        chromium = FakeChromium()

    async def run():
        policy = RequestPolicy("http://shop.example/", keep_origin=False)
        async with browser_egress_proxy.guarded_browser(FakePlaywright(), policy, headless=True) as browser:
            assert isinstance(browser, FakeBrowser)
            address = FakeChromium.options["proxy"]["server"]
            # The proxy is up while the browser runs.
            with socket.create_connection(("127.0.0.1", int(address.rsplit(":", 1)[1])), timeout=2):
                pass
        return address

    address = asyncio.run(run())
    assert address.startswith("http://127.0.0.1:") and FakeBrowser.closed
    assert FakeChromium.options["headless"] is True
    assert {"--disable-quic", "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
            "--disable-features=DnsOverHttps,NetworkPrediction"} <= set(FakeChromium.options["args"])
