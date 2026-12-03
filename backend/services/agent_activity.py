"""
Live agent activity: the "What the agents are doing" panel.

An agent describes a step with `BaseAgent.report(...)`, which calls
`record_activity`. The step goes to the sink of the current context, or
nowhere when the caller did not ask for a feed. Like llm_context, the sink
lives in a contextvar, so worker threads need `run_in_context`.

Messages are shown to the user: never put credentials, test data values,
record ids or raw exception text in them.

Steps live in memory in this process, like script generation jobs. A backend
restart loses the feed, never the generated results.
"""

import contextvars
import logging
import re
import threading
import time
from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable, Iterator
from uuid import UUID

from backend.services.llm_context import PROJECT_PATH_RE

logger = logging.getLogger(__name__)

ACTIVITY_HEADER = b"x-activity-id"
MAX_STEPS_PER_RUN = 200
IDLE_RUN_TTL_SECONDS = 3600

# (agent, message, ai)
Sink = Callable[[str, str, bool], None]

_sink: contextvars.ContextVar[Sink | None] = contextvars.ContextVar("agent_activity_sink", default=None)


def current_sink() -> Sink | None:
    """The sink of this context, for work that outlives the request (see script_generation_jobs)."""
    return _sink.get()


@contextmanager
def activity_sink(sink: Sink) -> Iterator[None]:
    """Send every step recorded inside the block to `sink`."""
    token = _sink.set(sink)
    try:
        yield
    finally:
        _sink.reset(token)


def record_activity(agent: str, message: str, ai: bool = False) -> None:
    """Record one step. `ai` marks a step whose result came from an LLM call.
    Never raises: the feed must not break the agent it describes."""
    sink = _sink.get()
    if sink is None:
        return
    try:
        sink(agent, message, ai)
    except Exception:
        logger.warning("Could not record activity for %s", agent, exc_info=True)


def script_size(script: str) -> str:
    """How steps describe a generated script: its size, never its content."""
    checks = len(re.findall(r"\bexpect(?:\.\w+)?\(|^\s*assert\b", script, re.MULTILINE))
    return f"{len(script.splitlines())} lines, {checks} assertion(s)"


@dataclass(frozen=True)
class AgentActivity:
    seq: int
    agent: str
    message: str
    ai: bool
    at: datetime


@dataclass
class _Run:
    steps: deque = field(default_factory=lambda: deque(maxlen=MAX_STEPS_PER_RUN))
    last_seq: int = 0
    updated_at: float = field(default_factory=time.monotonic)


@dataclass(frozen=True)
class _StoreSink:
    """Comparable, so one feed is never added twice to the same job."""

    store: "AgentActivityStore"
    project_id: UUID
    activity_id: UUID

    def __call__(self, agent: str, message: str, ai: bool) -> None:
        self.store.add(self.project_id, self.activity_id, agent, message, ai)


class AgentActivityStore:
    """Steps per (project, activity id). The browser chooses the activity id."""

    def __init__(self, ttl_seconds: float = IDLE_RUN_TTL_SECONDS):
        self._ttl_seconds = ttl_seconds
        self._runs: dict[tuple[UUID, UUID], _Run] = {}
        self._lock = threading.Lock()

    def add(self, project_id: UUID, activity_id: UUID, agent: str, message: str, ai: bool = False) -> None:
        with self._lock:
            self._prune()
            run = self._runs.setdefault((project_id, activity_id), _Run())
            run.last_seq += 1
            run.updated_at = time.monotonic()
            run.steps.append(AgentActivity(run.last_seq, agent, message, ai, datetime.now(timezone.utc)))

    def steps(self, project_id: UUID, activity_id: UUID, after: int = 0) -> list[AgentActivity]:
        """Steps newer than `after`, oldest first. Empty for an unknown run,
        since the page polls before the first agent has reported."""
        with self._lock:
            run = self._runs.get((project_id, activity_id))
            return [step for step in run.steps if step.seq > after] if run else []

    def sink_for(self, project_id: UUID, activity_id: UUID) -> Sink:
        return _StoreSink(self, project_id, activity_id)

    def _prune(self) -> None:
        """Drop runs idle past the TTL. Call with the lock held."""
        cutoff = time.monotonic() - self._ttl_seconds
        for key in [key for key, run in self._runs.items() if run.updated_at < cutoff]:
            del self._runs[key]


agent_activity_store = AgentActivityStore()


class AgentActivityMiddleware:
    """Pure ASGI middleware: a project request with a valid X-Activity-Id
    header records its agents' steps under that id. Nothing is stored until an
    agent runs, so a request refused by the route leaves no trace."""

    def __init__(self, app, store: AgentActivityStore = agent_activity_store):
        self.app = app
        self.store = store

    async def __call__(self, scope, receive, send):
        sink = self._sink(scope)
        if sink is None:
            await self.app(scope, receive, send)
            return
        with activity_sink(sink):
            await self.app(scope, receive, send)

    def _sink(self, scope) -> Sink | None:
        if scope.get("type") != "http":
            return None
        raw = next((value for name, value in scope.get("headers", []) if name == ACTIVITY_HEADER), None)
        match = PROJECT_PATH_RE.match(scope.get("path", ""))
        if raw is None or match is None:
            return None
        try:
            return self.store.sink_for(UUID(match.group(1)), UUID(raw.decode("ascii")))
        except ValueError:  # not a UUID, or not ASCII
            return None
