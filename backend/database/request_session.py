"""One database session per API request (spec 0022).

Each HTTP request gets one lazy `Session`. `get_db`, the project repository and
every store use it, so a request never holds two pooled connections at once.
Code with no active request session (workers, agents, threads, streams after
`end_request_session()`) gets a short session per outermost call instead.

The holder lives in a ContextVar that `RequestSessionMiddleware` sets before the
app runs. FastAPI runs sync dependencies and routes on worker threads with a
copy of the request's context, so they all see the same holder object. A
`ContextVar.set()` inside a dependency would stay in that thread's copy, which
is why only the middleware sets it.
"""

from __future__ import annotations

import contextvars
import functools
import logging
import threading
from contextlib import contextmanager
from typing import Any, Callable, Iterator

import anyio
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

logger = logging.getLogger(__name__)

# Tests swap this for a sessionmaker on their own engine. None means the app's
# `backend.database.db.SessionLocal` (imported lazily, so importing this module
# never creates the engine).
_session_factory: Callable[[], Session] | None = None


def session_factory() -> Callable[[], Session]:
    if _session_factory is not None:
        return _session_factory
    from backend.database.db import SessionLocal

    return SessionLocal


class RequestSession:
    """The lazy holder for one request's session. Opens it on first use, from
    whichever thread asks first; closes it once, when the request ends."""

    __slots__ = ("_session", "active", "_lock")

    def __init__(self) -> None:
        self._session: Session | None = None
        self.active = True
        self._lock = threading.Lock()

    @property
    def opened(self) -> bool:
        return self._session is not None

    def get(self) -> Session | None:
        with self._lock:
            if not self.active:
                return None
            if self._session is None:
                self._session = session_factory()()
            return self._session

    def end(self, commit: bool = False) -> None:
        """Mark the holder inactive, then commit (streams) or roll back, and
        close. Safe to call more than once."""
        with self._lock:
            self.active = False
            session, self._session = self._session, None
        if session is None:
            return
        try:
            if commit:
                session.commit()
        except Exception:
            logger.exception("Committing the request session failed; rolling back")
            session.rollback()
        finally:
            session.close()


_request_session: contextvars.ContextVar[RequestSession | None] = contextvars.ContextVar(
    "request_session", default=None
)
# The short session an outermost data_session() call opened outside a request,
# so nested calls in the same call chain reuse it.
_call_session: contextvars.ContextVar[Session | None] = contextvars.ContextVar(
    "request_session_call", default=None
)


def current_session() -> Session | None:
    """The request's session while a request session is active, else None."""
    holder = _request_session.get()
    return holder.get() if holder is not None else None


@contextmanager
def data_session() -> Iterator[Session]:
    """The session for one repository or store call. Inside a request: the
    request session, never closed here. Outside: a fresh session, closed when
    the outermost call returns. Callers keep their own commit and rollback."""
    session = current_session()
    if session is not None:
        yield session
        return
    outer = _call_session.get()
    if outer is not None:
        yield outer
        return
    session = session_factory()()
    token = _call_session.set(session)
    try:
        yield session
    finally:
        _call_session.reset(token)
        session.close()


def request_session_scope() -> Iterator[Session]:
    """The dependency behind `get_db`. Yields the request session and leaves
    closing it to the middleware. With no request session (the app called
    without the middleware) it opens and closes its own."""
    session = current_session()
    if session is not None:
        yield session
        return
    session = session_factory()()
    try:
        yield session
    finally:
        session.close()


def end_request_session() -> None:
    """Commit and close the request session now. Streaming routes call this
    after their checks, so an open stream holds no connection (AC-6). Copy the
    plain values the stream needs out of ORM objects first."""
    holder = _request_session.get()
    if holder is not None:
        holder.end(commit=True)


def detach_request_session(func: Callable) -> Callable:
    """Wrap func so it runs with no request session: work handed to another
    thread gets short sessions of its own, never the request's (AC-7)."""

    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any):
        token = _request_session.set(None)
        try:
            return func(*args, **kwargs)
        finally:
            _request_session.reset(token)

    return wrapper


def pool_status() -> str:
    bind = getattr(session_factory(), "kw", {}).get("bind")
    pool = getattr(bind, "pool", None)
    return pool.status() if pool is not None else "unknown"


def log_pool_exhausted() -> None:
    logger.warning("Database pool exhausted: %s", pool_status())


def is_pool_timeout(exc: BaseException | None) -> bool:
    seen = set()
    while exc is not None and id(exc) not in seen:
        if isinstance(exc, PoolTimeoutError):
            return True
        seen.add(id(exc))
        exc = exc.__cause__ or exc.__context__
    return False


async def _end_holder(holder: RequestSession) -> None:
    if not holder.opened:
        holder.active = False
        return
    # Closing rolls back over the network: keep it off the event loop, and
    # finish it even when the request was cancelled (client went away).
    with anyio.CancelScope(shield=True):
        await run_in_threadpool(holder.end)


class RequestSessionMiddleware:
    """Pure ASGI middleware: one lazy session per HTTP request. Register it
    innermost (added first), so its `send` sees the route's own final body
    message: the session then ends before BackgroundTasks start, and they fall
    back to short sessions with no extra code."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        holder = RequestSession()
        token = _request_session.set(holder)
        response_started = False

        async def send_then_end(message):
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)
            if message["type"] == "http.response.body" and not message.get("more_body", False):
                await _end_holder(holder)

        try:
            await self.app(scope, receive, send_then_end)
        except Exception as exc:
            # Before the first byte the exception handler answers 503 (AC-8);
            # after it there is nobody to answer, so only log.
            if response_started and is_pool_timeout(exc):
                log_pool_exhausted()
            raise
        finally:
            await _end_holder(holder)
            _request_session.reset(token)
