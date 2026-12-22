"""The dashboard activity feed (spec dashboard-activity-feed).

Feed entries are `audit_logs` rows whose `(action, module)` pair is in
`FEED_EVENTS` and whose `summary` and `project_ref` are set. This module owns
the write helper every new call site uses, the summary wording, the event
catalog, and the cursor paginated read.
"""
from __future__ import annotations

import base64
import binascii
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Iterable
from uuid import UUID

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from backend.database.db_models import AuditLogDB, UserDB

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------- actors without a user

ACTOR_JIRA = "Jira"
ACTOR_SELF_HEALING = "Self healing"
ACTOR_WORKSPACE = "Workspace"
ACTOR_BUG_AGENT = "Bug reporting agent"
ACTOR_EXECUTION_AGENT = "Execution agent"
ACTOR_SYSTEM = "System"

NAME_MAX_LENGTH = 80

# ---------------------------------------------------------------- event catalog


@dataclass(frozen=True)
class FeedEvent:
    category: str  # authoring | approvals | runs | quality
    outcome: Callable[[dict], str | None] = lambda _changes: None


def _fixed(outcome: str) -> Callable[[dict], str]:
    return lambda _changes: outcome


# (action, module) -> category and outcome rule. Only rows with one of these
# pairs appear in the feed (AC-5). Later build tasks add the other catalog rows.
FEED_EVENTS: dict[tuple[str, str], FeedEvent] = {
    ("RUN_PASS", "EXECUTION"): FeedEvent("runs", _fixed("passed")),
    ("RUN_FAIL", "EXECUTION"): FeedEvent("runs", _fixed("failed")),
    ("RUN_ERROR", "EXECUTION"): FeedEvent("runs", _fixed("error")),
}

RUN_FINISH_ACTIONS = {"passed": "RUN_PASS", "failed": "RUN_FAIL", "error": "RUN_ERROR"}

# ---------------------------------------------------------------- summaries


def _name(value: object) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= NAME_MAX_LENGTH else text[: NAME_MAX_LENGTH - 1] + "…"


def format_duration(seconds: float | None) -> str | None:
    """"12 s" under a minute, else "3 min"; None when no duration is known."""
    if seconds is None or seconds <= 0:
        return None
    if seconds < 60:
        return f"{max(1, round(seconds))} s"
    return f"{round(seconds / 60)} min"


def case_label(test_case) -> str:
    """The test case's reference id (US01-TC01), else its title."""
    return _name(getattr(test_case, "test_case_ref_id", None) or getattr(test_case, "title", None) or "a test case")


_TEMPLATES: dict[str, Callable[..., str]] = {
    "run_passed": lambda case, duration=None: (
        f"Run of {case} passed in {duration}" if duration else f"Run of {case} passed"
    ),
    "run_failed": lambda case, duration=None: (
        f"Run of {case} failed in {duration}" if duration else f"Run of {case} failed"
    ),
    # Never carries exception text (AC-10).
    "run_error": lambda case, duration=None: f"Run of {case} stopped with an error",
}


def feed_summary(kind: str, **values) -> str:
    """Every summary template lives here, so wording stays in one place.
    Record names are cut to 80 characters by the caller helpers above."""
    return _TEMPLATES[kind](**values)


# ---------------------------------------------------------------- write path


def record_feed_event(
    project_id: UUID,
    action: str,
    module: str,
    *,
    summary: str,
    user_id: UUID | None = None,
    actor_label: str | None = None,
    record_type: str | None = None,
    record_id: object | None = None,
    field_changes: dict | None = None,
) -> None:
    """Write one feed entry in its own session. Never raises (AC-11): a failed
    request session is never reused, and background threads need no session."""
    try:
        from backend.database.request_session import session_factory
        from backend.services.audit_service import log_audit

        session = session_factory()()
        try:
            log_audit(
                session, user_id, project_id, action, module, field_changes,
                record_type=record_type,
                record_id=None if record_id is None else str(record_id),
                summary=summary,
                actor_label=None if user_id is not None else actor_label,
            )
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()
    except Exception:
        logger.warning("Could not write the activity feed entry: project_id=%s action=%s", project_id, action)


def record_run_finished(
    project_id: UUID,
    execution_id: UUID,
    test_case,
    status: str,
    duration_seconds: float | None,
    *,
    user_id: UUID | None = None,
    actor_label: str | None = None,
) -> None:
    """The run finish entry of a single run (no batch). `status` is the
    ExecutionStatus value; a skipped run writes nothing."""
    action = RUN_FINISH_ACTIONS.get(status)
    if action is None:
        return
    record_feed_event(
        project_id, action, "EXECUTION",
        summary=feed_summary(f"run_{status}", case=case_label(test_case), duration=format_duration(duration_seconds)),
        user_id=user_id,
        actor_label=actor_label,
        record_type="execution",
        record_id=execution_id,
    )


# ---------------------------------------------------------------- read path


class InvalidCursor(ValueError):
    """A cursor that is not one this module wrote (answers 422)."""


_CURSOR_TIME = "%Y-%m-%dT%H:%M:%S.%f"


def _naive_utc(value: datetime) -> datetime:
    if value.tzinfo is not None:
        value = value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def encode_cursor(timestamp: datetime, row_id: UUID) -> str:
    raw = f"{_naive_utc(timestamp).strftime(_CURSOR_TIME)}|{row_id}"
    return base64.urlsafe_b64encode(raw.encode("utf-8")).decode("ascii")


def parse_cursor(cursor: str) -> tuple[datetime, UUID]:
    """Naive UTC timestamp and row id. Bad base64, timestamp, or UUID raise InvalidCursor."""
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        raw = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8")
        time_text, id_text = raw.split("|", 1)
        return datetime.strptime(time_text, _CURSOR_TIME), UUID(id_text)
    except (binascii.Error, UnicodeError, ValueError) as exc:
        raise InvalidCursor("Invalid cursor") from exc


def _as_utc(value: datetime) -> datetime:
    # SQLite returns naive datetimes; every stored time is UTC.
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _actor(row: AuditLogDB, users: dict[UUID, UserDB]) -> dict:
    user = users.get(row.user_id) if row.user_id is not None else None
    if user is not None:
        return {"kind": "user", "name": user.full_name or user.email}
    if row.user_id is None and row.actor_label:
        return {"kind": "source", "name": row.actor_label}
    return {"kind": "system", "name": ACTOR_SYSTEM}


def _record(row: AuditLogDB) -> dict | None:
    if not row.record_type:
        return None
    changes = row.field_changes if isinstance(row.field_changes, dict) else {}
    requirement_id = changes.get("requirement_id")
    return {
        "type": row.record_type,
        "id": row.record_id,
        "requirement_id": str(requirement_id) if requirement_id else None,
    }


def read_feed(
    db: Session,
    projects: dict[UUID, str],
    cursor: str | None = None,
    limit: int = 20,
) -> dict:
    """One page of feed entries from the given projects (id -> name), newest
    first. Returns `{items, next_cursor}`; items never carry `field_changes`."""
    if not projects:
        return {"items": [], "next_cursor": None}

    pairs = [and_(AuditLogDB.action == action, AuditLogDB.module == module) for action, module in FEED_EVENTS]
    query = select(AuditLogDB).where(
        AuditLogDB.project_ref.in_(list(projects)),
        AuditLogDB.summary.is_not(None),
        or_(*pairs),
    )
    if cursor:
        before_time, before_id = parse_cursor(cursor)
        if db.get_bind().dialect.name != "sqlite":
            # SQLite stores naive UTC text; PostgreSQL compares real instants.
            before_time = before_time.replace(tzinfo=timezone.utc)
        query = query.where(
            or_(
                AuditLogDB.timestamp < before_time,
                and_(AuditLogDB.timestamp == before_time, AuditLogDB.id < before_id),
            )
        )
    query = query.order_by(AuditLogDB.timestamp.desc(), AuditLogDB.id.desc()).limit(limit + 1)
    rows = list(db.execute(query).scalars())

    has_more = len(rows) > limit
    rows = rows[:limit]
    user_ids = {row.user_id for row in rows if row.user_id is not None}
    users = (
        {user.id: user for user in db.execute(select(UserDB).where(UserDB.id.in_(user_ids))).scalars()}
        if user_ids else {}
    )

    items = []
    for row in rows:
        event = FEED_EVENTS[(row.action, row.module)]
        changes = row.field_changes if isinstance(row.field_changes, dict) else {}
        items.append({
            "id": row.id,
            "timestamp": _as_utc(row.timestamp),
            "category": event.category,
            "summary": row.summary,
            "outcome": event.outcome(changes),
            "actor": _actor(row, users),
            "project": {"id": row.project_ref, "name": projects.get(row.project_ref, "")},
            "record": _record(row),
        })
    next_cursor = encode_cursor(rows[-1].timestamp, rows[-1].id) if has_more and rows else None
    return {"items": items, "next_cursor": next_cursor}


def project_names(projects: Iterable) -> dict[UUID, str]:
    return {project.id: project.name for project in projects}
