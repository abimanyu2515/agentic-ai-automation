"""The local egress proxy of the inspection and recorder browsers (spec 0025, AC-7, AC-26).

Every connection the browser makes passes through here, every redirect hop and
loopback address included, so the private address rule holds where a Playwright
route cannot reach. For each request the proxy:

1. reads the host and port, from `CONNECT host:port` or a plain HTTP request
   with a full address
2. asks `RequestPolicy` for the host's addresses, looked up once per browser
   session, and refuses a private host with 403
3. connects to those same addresses, in order, and never looks the host up
   again, so a host that changes its answer cannot get past the check

Tunnels (HTTPS and WebSocket) are copied both ways without being read. A plain
HTTP request is sent with `Connection: close`, one request per client
connection. The proxy listens on 127.0.0.1 only and lets out only what the
policy allows, so another local program gains nothing by using it.

Use `guarded_browser`, which starts the proxy, launches Chromium through it,
and closes the browser first, then the proxy. When the proxy cannot start it
raises `NetworkGuardUnavailable`, and nothing is launched.
"""

from __future__ import annotations

import asyncio
import logging
import socket
import time
from contextlib import asynccontextmanager
from typing import Awaitable, Callable, Optional
from urllib.parse import urlsplit

from backend.services.browser_request_policy import RequestPolicy

logger = logging.getLogger(__name__)

GUARD_UNAVAILABLE = "The browser's network guard could not start, so no page was read"
BLOCKED_BODY = b"Blocked: private network address"

# Keep all traffic on proxied TCP: WebRTC over UDP and QUIC cannot pass the proxy,
# DNS over HTTPS would hide lookups, and guessed early connections would add to
# the refused count.
LAUNCH_ARGS = [
    "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
    "--disable-quic",
    "--disable-features=DnsOverHttps,NetworkPrediction",
]

HEADER_LIMIT = 64 * 1024
CONNECT_TIMEOUT = 5.0
IDLE_TIMEOUT = 30.0
MAX_CLIENTS = 256
_CHUNK = 64 * 1024

Connector = Callable[[str, int], Awaitable[tuple[asyncio.StreamReader, asyncio.StreamWriter]]]


class NetworkGuardUnavailable(RuntimeError):
    """The egress proxy could not start. Nothing may run without it (AC-26)."""

    def __init__(self, message: str = GUARD_UNAVAILABLE) -> None:
        super().__init__(message)


class _Refuse(Exception):
    def __init__(self, status: str, body: bytes = b"") -> None:
        super().__init__(status)
        self.status = status
        self.body = body


def split_target(method: str, target: str) -> tuple[str, int, str]:
    """(host, port, path) of a proxy request. The host has no IPv6 brackets.

    CONNECT needs `host:port`. A plain request needs a full http:// or ws://
    address, and uses port 80 when none is given. Raises ValueError otherwise.
    """
    if method.upper() == "CONNECT":
        parts = urlsplit(f"//{target}")
        port = parts.port  # ValueError on a bad port
        if not parts.hostname or port is None:
            raise ValueError("CONNECT needs host:port")
        return parts.hostname.lower(), port, ""
    parts = urlsplit(target)
    if parts.scheme.lower() not in ("http", "ws") or not parts.hostname:
        raise ValueError("a plain request needs a full http:// address")
    port = parts.port or 80
    path = parts.path or "/"
    if parts.query:
        path = f"{path}?{parts.query}"
    return parts.hostname.lower(), port, path


async def _open(address: str, port: int):
    return await asyncio.open_connection(address, port, limit=_CHUNK)


class EgressProxy:
    """One proxy for one browser session. Use as `async with EgressProxy(policy) as proxy`."""

    def __init__(
        self,
        policy: RequestPolicy,
        *,
        connect: Connector = _open,
        connect_timeout: float = CONNECT_TIMEOUT,
        idle_timeout: float = IDLE_TIMEOUT,
        max_clients: int = MAX_CLIENTS,
    ) -> None:
        self.policy = policy
        self._connect = connect
        self.connect_timeout = connect_timeout
        self.idle_timeout = idle_timeout
        self._slots = asyncio.Semaphore(max_clients)
        self._socket: Optional[socket.socket] = None
        self._accepting: Optional[asyncio.Task] = None
        self._clients: set[asyncio.Task] = set()
        self.address = ""

    def _open_socket(self) -> socket.socket:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.bind(("127.0.0.1", 0))
            sock.listen(512)
            sock.setblocking(False)
        except BaseException:
            sock.close()
            raise
        return sock

    async def __aenter__(self) -> "EgressProxy":
        try:
            self._socket = self._open_socket()
        except OSError as exc:
            logger.error("The egress proxy could not start: %s", type(exc).__name__)
            raise NetworkGuardUnavailable() from exc
        self.address = f"http://127.0.0.1:{self._socket.getsockname()[1]}"
        self._accepting = asyncio.ensure_future(self._accept_loop())
        return self

    async def __aexit__(self, *exc_info) -> None:
        await self.close()

    async def close(self) -> None:
        """Stop accepting and cancel every open tunnel, so nothing waits on them."""
        tasks = [task for task in (self._accepting, *self._clients) if task is not None]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self._clients.clear()
        if self._socket is not None:
            self._socket.close()
            self._socket = None

    async def _accept_loop(self) -> None:
        loop = asyncio.get_running_loop()
        while True:
            # Past the limit, new connections wait in the listen queue.
            await self._slots.acquire()
            try:
                conn, peer = await loop.sock_accept(self._socket)
            except asyncio.CancelledError:
                self._slots.release()
                raise
            except OSError:
                self._slots.release()
                await asyncio.sleep(0.05)
                continue
            if peer[0] != "127.0.0.1":
                conn.close()
                self._slots.release()
                continue
            task = asyncio.ensure_future(self._serve(conn))
            self._clients.add(task)
            task.add_done_callback(self._client_done)

    def _client_done(self, task: asyncio.Task) -> None:
        self._clients.discard(task)
        self._slots.release()

    async def _serve(self, conn: socket.socket) -> None:
        conn.setblocking(False)
        reader, writer = await asyncio.open_connection(sock=conn, limit=HEADER_LIMIT)
        upstream: Optional[asyncio.StreamWriter] = None
        try:
            try:
                head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), self.idle_timeout)
            except (asyncio.LimitOverrunError, ValueError):
                raise _Refuse("431 Request Header Fields Too Large")
            try:
                request_line, *header_lines = head[:-4].decode("latin-1").split("\r\n")
                method, target, version = request_line.split(" ")
                host, port, path = split_target(method, target)
            except ValueError:
                raise _Refuse("400 Bad Request")
            info = await self._check(host)
            up_reader, upstream = await self._connect_any(info.addresses, port)
            if method.upper() == "CONNECT":
                writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                await writer.drain()
                await self._tunnel(reader, writer, up_reader, upstream)
            else:
                await self._forward(method, path, version, header_lines, reader, writer, up_reader, upstream)
        except _Refuse as refusal:
            await self._answer(writer, refusal.status, refusal.body)
        except (asyncio.IncompleteReadError, asyncio.TimeoutError, ConnectionError, OSError):
            pass
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("Egress proxy request failed", exc_info=True)
        finally:
            for side in (upstream, writer):
                if side is not None:
                    side.close()

    async def _check(self, host: str):
        try:
            info = await self.policy.resolve(host)
        except Exception:
            logger.warning("Egress proxy check failed; the connection was refused")
            info = None
        if info is None or info.private or not info.addresses:
            # Counted before the answer is written, so a failed load can already see it.
            self.policy.note_refused(host)
            raise _Refuse("403 Forbidden", BLOCKED_BODY)
        return info

    async def _connect_any(self, addresses, port):
        """The checked addresses in order, each with its own timeout. Never a second lookup."""
        for address in addresses:
            try:
                return await asyncio.wait_for(self._connect(address, port), self.connect_timeout)
            except (OSError, asyncio.TimeoutError):
                continue
        raise _Refuse("502 Bad Gateway")

    @staticmethod
    async def _answer(writer: asyncio.StreamWriter, status: str, body: bytes = b"") -> None:
        try:
            writer.write(
                f"HTTP/1.1 {status}\r\nContent-Type: text/plain\r\nContent-Length: {len(body)}\r\n"
                f"Connection: close\r\n\r\n".encode("latin-1") + body
            )
            await writer.drain()
        except (ConnectionError, OSError):
            pass

    async def _forward(self, method, path, version, header_lines, reader, writer, up_reader, upstream) -> None:
        headers = [line for line in header_lines if line and ":" in line]
        names = {line.split(":", 1)[0].strip().lower(): line.split(":", 1)[1].strip() for line in headers}
        # A ws:// upgrade keeps its Connection header and becomes a tunnel to the checked address.
        upgrade = "upgrade" in names and "upgrade" in names.get("connection", "").lower()
        kept = [
            line for line in headers
            if not line.split(":", 1)[0].strip().lower().startswith("proxy-")
            and (upgrade or line.split(":", 1)[0].strip().lower() not in ("connection", "keep-alive"))
        ]
        if not upgrade:
            kept.append("Connection: close")
        upstream.write(f"{method} {path} {version}\r\n".encode("latin-1"))
        upstream.write(("\r\n".join(kept) + "\r\n\r\n").encode("latin-1"))
        await upstream.drain()
        if upgrade:
            await self._tunnel(reader, writer, up_reader, upstream)
            return
        # One request per client connection: copy this request's body only, as it arrives.
        body = asyncio.ensure_future(self._copy_body(names, reader, upstream))
        try:
            await self._copy(up_reader, writer, _Clock(self.idle_timeout))
        finally:
            body.cancel()
            await asyncio.gather(body, return_exceptions=True)

    async def _copy_body(self, names, reader, upstream) -> None:
        idle = self.idle_timeout
        if "chunked" in names.get("transfer-encoding", "").lower():
            while True:
                line = await asyncio.wait_for(reader.readuntil(b"\r\n"), idle)
                upstream.write(line)
                size = int(line.split(b";", 1)[0].strip() or b"0", 16)
                if size == 0:
                    while True:  # trailers, up to the empty line
                        trailer = await asyncio.wait_for(reader.readuntil(b"\r\n"), idle)
                        upstream.write(trailer)
                        if trailer == b"\r\n":
                            break
                    break
                upstream.write(await asyncio.wait_for(reader.readexactly(size + 2), idle))
                await upstream.drain()
        else:
            remaining = int(names.get("content-length", "0") or 0)
            while remaining > 0:
                data = await asyncio.wait_for(reader.read(min(remaining, _CHUNK)), idle)
                if not data:
                    break
                upstream.write(data)
                remaining -= len(data)
                await upstream.drain()
        await upstream.drain()

    async def _tunnel(self, reader, writer, up_reader, upstream) -> None:
        """Bytes both ways until both sides end. One side ending closes the other's write end."""
        clock = _Clock(self.idle_timeout)
        await asyncio.gather(
            self._copy(reader, upstream, clock, half_close=True),
            self._copy(up_reader, writer, clock, half_close=True),
            return_exceptions=True,
        )

    @staticmethod
    async def _copy(src, dst, clock: "_Clock", half_close: bool = False) -> None:
        try:
            while True:
                try:
                    data = await asyncio.wait_for(src.read(_CHUNK), clock.remaining())
                except asyncio.TimeoutError:
                    if clock.idle():
                        raise
                    continue  # the other direction was busy meanwhile
                if not data:
                    break
                clock.touch()
                dst.write(data)
                await dst.drain()
        except (asyncio.TimeoutError, ConnectionError, OSError):
            # Idle or broken: close both sides, which also ends the other direction.
            dst.close()
            raise
        if half_close and dst.can_write_eof():
            try:
                dst.write_eof()
            except (OSError, RuntimeError):
                pass


class _Clock:
    """When a tunnel or request last moved a byte, in either direction."""

    def __init__(self, idle_timeout: float) -> None:
        self.idle_timeout = idle_timeout
        self.last = time.monotonic()

    def touch(self) -> None:
        self.last = time.monotonic()

    def remaining(self) -> float:
        return max(0.01, self.idle_timeout - (time.monotonic() - self.last))

    def idle(self) -> bool:
        return time.monotonic() - self.last >= self.idle_timeout


@asynccontextmanager
async def guarded_browser(playwright, policy: RequestPolicy, **launch_options):
    """Chromium whose every connection passes through a new egress proxy.

    Raises `NetworkGuardUnavailable` before the launch when the proxy cannot start.
    On exit the browser closes first, then the proxy.
    """
    args = [*LAUNCH_ARGS, *launch_options.pop("args", [])]
    async with EgressProxy(policy) as proxy:
        browser = await playwright.chromium.launch(proxy={"server": proxy.address}, args=args, **launch_options)
        try:
            yield browser
        finally:
            await browser.close()
