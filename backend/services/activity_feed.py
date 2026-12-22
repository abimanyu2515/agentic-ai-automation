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
# pairs appear in the feed (AC-5). Action names are stored uppercased by
# log_audit, so `heal_applied` from the code is `HEAL_APPLIED` here.
# `test_activity_feed_events.py` checks that every pair has a writer.
FEED_EVENTS: dict[tuple[str, str], FeedEvent] = {
    # Authoring
    ("CREATE", "REQUIREMENT"): FeedEvent("authoring"),
    ("IMPORT", "REQUIREMENT"): FeedEvent("authoring"),
    ("GENERATE", "SCENARIO"): FeedEvent("authoring"),
    ("GENERATE", "TESTCASE"): FeedEvent("authoring"),
    ("UPDATE", "TESTCASE"): FeedEvent("authoring"),
    ("UPDATE", "PLAYWRIGHT"): FeedEvent("authoring"),
    ("GENERATE", "PLAYWRIGHT"): FeedEvent("authoring"),
    # Approvals (APPROVAL_RESET never appears)
    ("APPROVE", "SCENARIO"): FeedEvent("approvals"),
    ("REJECT", "SCENARIO"): FeedEvent("approvals"),
    ("APPROVE", "TESTCASE"): FeedEvent("approvals"),
    ("REJECT", "TESTCASE"): FeedEvent("approvals"),
    # Quality
    ("SCAN", "ACCESSIBILITY"): FeedEvent("quality"),
    ("SCAN", "VISUAL"): FeedEvent("quality"),
    ("SCAN", "OBJECT_REPOSITORY"): FeedEvent("quality"),
    ("APPROVE", "VISUAL"): FeedEvent("quality"),
    ("REJECT", "VISUAL"): FeedEvent("quality"),
    ("REVERT", "VISUAL"): FeedEvent("quality"),
    ("HEAL_APPLIED", "OBJECT_REPOSITORY"): FeedEvent("quality"),
    ("HEAL_REVERTED", "OBJECT_REPOSITORY"): FeedEvent("quality"),
    ("HEAL_ACCEPTED", "OBJECT_REPOSITORY"): FeedEvent("quality"),
    ("HEAL_REJECTED", "OBJECT_REPOSITORY"): FeedEvent("quality"),
    ("SCRIPT_HEAL_APPLIED", "TESTCASE"): FeedEvent("quality"),
    ("SCRIPT_HEAL_REVERTED", "TESTCASE"): FeedEvent("quality"),
    ("SCRIPT_HEAL_ACCEPTED", "TESTCASE"): FeedEvent("quality"),
    ("SCRIPT_HEAL_REJECTED", "TESTCASE"): FeedEvent("quality"),
    ("JIRA_CREATE", "SCENARIO"): FeedEvent("quality"),
    ("JIRA_UPDATE", "TESTCASE"): FeedEvent("quality"),
    ("SUBMIT", "BUG_REPORT"): FeedEvent("quality"),
    # Runs
    ("RUN_PASS", "EXECUTION"): FeedEvent("runs", _fixed("passed")),
    ("RUN_FAIL", "EXECUTION"): FeedEvent("runs", _fixed("failed")),
    ("RUN_ERROR", "EXECUTION"): FeedEvent("runs", _fixed("error")),
    ("RUN_START", "EXECUTION"): FeedEvent("runs"),
    ("BATCH_START", "BATCH"): FeedEvent("runs"),
    ("BATCH_FINISH", "BATCH"): FeedEvent(
        "runs", lambda changes: "failed" if int(changes.get("failed") or 0) > 0 else "passed"
    ),
    ("BATCH_ERROR", "BATCH"): FeedEvent("runs", _fixed("error")),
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
    "run_started": lambda case: f"Started a run of {case}",
    "batch_started": lambda n: f"Started a batch run of {n} test {'case' if n == 1 else 'cases'}",
    "batch_finished": lambda passed, failed, skipped: (
        f"Batch run finished: {passed} passed, {failed} failed, {skipped} skipped"
    ),
    # Never carries exception text (AC-10).
    "batch_error": lambda: "Batch run stopped with an error",
    # Authoring
    "requirement_added": lambda title: f"Added requirement {title}",
    "requirements_imported": lambda n, filename: (
        f"Imported {n} {'requirement' if n == 1 else 'requirements'} from {filename}"
    ),
    "requirement_imported_jira": lambda issue_key: f"Imported requirement {issue_key} from Jira",
    "scenarios_generated": lambda n, requirement: (
        f"Generated {n} {'scenario' if n == 1 else 'scenarios'} for {requirement}"
    ),
    "test_cases_generated": lambda n, requirement: (
        f"Generated {n} test {'case' if n == 1 else 'cases'} for {requirement}"
    ),
    "test_case_edited": lambda case, title: f"Edited test case {_with_title(case, title)}",
    "script_edited": lambda case: f"Edited the script of {case}",
    "script_generated": lambda framework, case: f"Generated a {framework} script for {case}",
    # Approvals
    "scenario_decided": lambda decision, title: f"{decision} scenario {title}",
    "test_case_decided": lambda decision, case, title: f"{decision} test case {_with_title(case, title)}",
    # Quality
    "accessibility_scan": lambda pages: f"Ran an accessibility scan of {_count(pages, 'page')}",
    "visual_scan": lambda pages: f"Ran a visual scan of {_count(pages, 'page')}",
    "object_repository_scan": lambda added, updated, missing, failed=False: (
        "Ran an object repository scan, which failed" if failed else
        f"Ran an object repository scan: {added} added, {updated} updated, {missing} marked missing"
    ),
    "visual_decided": lambda decision, page: f"{decision} the visual baseline of {page}",
    "visual_approved_all": lambda n: f"Approved {_count(n, 'visual baseline')}",
    "locator_healed": lambda page: f"Self healing updated a locator on {page}",
    "locator_heal_undone": lambda page: f"Self healing undid a locator change on {page}",
    "locator_heal_decided": lambda decision, page: f"{decision} a locator heal on {page}",
    "script_healed": lambda case: f"Self healing repaired the script of {case}",
    "script_heal_undone": lambda case: f"Self healing restored the old script of {case}",
    "script_heal_decided": lambda decision, case: f"{decision} a script heal of {case}",
    "jira_story_created": lambda issue_key, scenario: f"Jira created issue {issue_key} for scenario {scenario}",
    "jira_retest": lambda issue_key, case: f"Jira marked {issue_key} for retest on {case}",
    "bug_filed": lambda issue_key, case: f"Filed bug {issue_key} in Jira for {case}",
    "bug_linked": lambda issue_key, case: f"Linked bug for {case} to existing Jira issue {issue_key}",
}


def _with_title(case: str, title: object) -> str:
    title = _name(title)
    return f"{case} {title}" if title and title != case else case


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}" if n == 1 else f"{n} {noun}s"


def feed_summary(kind: str, **values) -> str:
    """Every summary template lives here, so wording stays in one place.
    Record names are cut to 80 characters by the caller helpers above."""
    return _TEMPLATES[kind](**values)


# ---------------------------------------------------------------- write path


def _never_raises(fn):
    """AC-11: building or writing a feed entry never fails the action it describes."""
    import functools

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception:
            logger.warning("Could not build the activity feed entry: %s", fn.__name__, exc_info=True)
            return None

    return wrapper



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


@_never_raises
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


@_never_raises
def record_run_started(project_id: UUID, execution_id: UUID, test_case, *, user_id: UUID | None) -> None:
    """The run start entry of a single run (no batch)."""
    record_feed_event(
        project_id, "RUN_START", "EXECUTION",
        summary=feed_summary("run_started", case=case_label(test_case)),
        user_id=user_id,
        record_type="execution",
        record_id=execution_id,
    )


@_never_raises
def record_batch_started(project_id: UUID, batch_id: UUID, count: int, *, user_id: UUID | None) -> None:
    record_feed_event(
        project_id, "BATCH_START", "BATCH",
        summary=feed_summary("batch_started", n=count),
        user_id=user_id,
        record_type="batch_run",
        record_id=batch_id,
    )


@_never_raises
def record_batch_finished(
    project_id: UUID, batch_id: UUID, passed: int, failed: int, skipped: int, *, user_id: UUID | None,
) -> None:
    """`field_changes["failed"]` drives the entry's outcome on read."""
    record_feed_event(
        project_id, "BATCH_FINISH", "BATCH",
        summary=feed_summary("batch_finished", passed=passed, failed=failed, skipped=skipped),
        user_id=user_id,
        record_type="batch_run",
        record_id=batch_id,
        field_changes={"passed": passed, "failed": failed, "skipped": skipped},
    )


@_never_raises
def record_batch_error(project_id: UUID, batch_id: UUID, *, user_id: UUID | None) -> None:
    record_feed_event(
        project_id, "BATCH_ERROR", "BATCH",
        summary=feed_summary("batch_error"),
        user_id=user_id,
        record_type="batch_run",
        record_id=batch_id,
    )


def requirement_of_test_case(test_case) -> str | None:
    """The requirement id a test case link filters by, from its scenario. Never raises."""
    try:
        from backend.repository.project_repository import get_project_repository

        scenario = get_project_repository().get_scenario(test_case.scenario_id)
        return str(scenario.requirement_id) if scenario is not None and scenario.requirement_id else None
    except Exception:
        return None


def test_case_feed(test_case, **changes) -> dict:
    """`field_changes` for an entry about a test case: its id and requirement id."""
    requirement_id = requirement_of_test_case(test_case)
    extra = {"requirement_id": requirement_id} if requirement_id else {}
    return {"test_case_id": str(test_case.id), **extra, **changes}


def page_of(key: object) -> str:
    """The page name of an object repository key (`Login.username` -> `Login`)."""
    return _name(str(key or "").split(".", 1)[0] or "a page")


# Test case fields whose change is a review decision or a run result, not an edit.
STATUS_FIELDS = frozenset({"status", "evaluation_status", "evaluation_reason"})


def changed_fields(before, after, sent: Iterable[str]) -> list[str]:
    """The sent, non status fields whose saved value differs from before the save."""
    return [
        field for field in sent
        if field not in STATUS_FIELDS and getattr(before, field, None) != getattr(after, field, None)
    ]


@_never_raises
def record_requirement_added(project_id: UUID, requirement, *, user_id: UUID | None) -> None:
    record_feed_event(
        project_id, "CREATE", "REQUIREMENT",
        summary=feed_summary("requirement_added", title=_name(requirement.title)),
        user_id=user_id, record_type="requirement", record_id=requirement.id,
    )


@_never_raises
def record_requirements_imported(project_id: UUID, count: int, filename: str | None, *, user_id: UUID | None) -> None:
    """One entry after the loop; `count` is the number actually created."""
    if count <= 0:
        return
    record_feed_event(
        project_id, "IMPORT", "REQUIREMENT",
        summary=feed_summary("requirements_imported", n=count, filename=_name(filename or "a file")),
        user_id=user_id, record_type="requirement",
    )


@_never_raises
def record_requirement_imported_from_jira(project_id: UUID, requirement, issue_key: str, *, user_id: UUID | None) -> None:
    record_feed_event(
        project_id, "IMPORT", "REQUIREMENT",
        summary=feed_summary("requirement_imported_jira", issue_key=_name(issue_key)),
        user_id=user_id, record_type="requirement", record_id=requirement.id,
    )


def _requirement_title(requirement_id: UUID) -> str:
    try:
        from backend.repository.project_repository import get_project_repository

        requirement = get_project_repository().get_requirement(requirement_id)
        return _name(getattr(requirement, "title", None) or "a requirement")
    except Exception:
        return "a requirement"


@_never_raises
def record_generated(
    project_id: UUID, requirement_id: UUID, kind: str, count: int, *, user_id: UUID | None,
) -> None:
    """Scenario (`kind="scenario"`) or test case (`kind="test_case"`) generation."""
    module, template = {
        "scenario": ("SCENARIO", "scenarios_generated"),
        "test_case": ("TESTCASE", "test_cases_generated"),
    }[kind]
    record_feed_event(
        project_id, "GENERATE", module,
        summary=feed_summary(template, n=count, requirement=_requirement_title(requirement_id)),
        user_id=user_id, record_type=kind,
        field_changes={"requirement_id": str(requirement_id), "count": count},
    )


@_never_raises
def record_test_case_edited(project_id: UUID, before, after, sent: Iterable[str], *, user_id: UUID | None) -> None:
    """Only when a sent, non status field really changed (no op saves write nothing)."""
    fields = changed_fields(before, after, sent)
    if not fields:
        return
    record_feed_event(
        project_id, "UPDATE", "TESTCASE",
        summary=feed_summary("test_case_edited", case=case_label(after), title=after.title),
        user_id=user_id, record_type="test_case", record_id=after.id,
        field_changes=test_case_feed(after, fields=fields),
    )


@_never_raises
def record_script_edited(project_id: UUID, before_script: str | None, after, *, user_id: UUID | None) -> None:
    from backend.services.approval_service import normalized_script

    if normalized_script(before_script) == normalized_script(after.playwright_script):
        return
    record_feed_event(
        project_id, "UPDATE", "PLAYWRIGHT",
        summary=feed_summary("script_edited", case=case_label(after)),
        user_id=user_id, record_type="test_case", record_id=after.id,
        field_changes=test_case_feed(after, fields=["playwright_script"]),
    )


@_never_raises
def record_script_generated(project_id: UUID, test_case, framework: str | None, *, user_id: UUID | None) -> None:
    record_feed_event(
        project_id, "GENERATE", "PLAYWRIGHT",
        summary=feed_summary("script_generated", framework=_name(framework or "Playwright"), case=case_label(test_case)),
        user_id=user_id, record_type="test_case", record_id=test_case.id,
        field_changes=test_case_feed(test_case),
    )


_DECISION_WORD = {"APPROVE": "Approved", "REJECT": "Rejected", "REVERT": "Reverted"}


@_never_raises
def scenario_decision_feed(action: str, scenario) -> dict:
    """The `**feed` values of a scenario approve or reject audit entry; empty otherwise."""
    if action not in ("APPROVE", "REJECT"):
        return {}
    return {
        "summary": feed_summary("scenario_decided", decision=_DECISION_WORD[action], title=_name(scenario.scenario_name)),
        "record_type": "scenario",
        "record_id": str(scenario.id),
        "requirement_id": str(scenario.requirement_id) if scenario.requirement_id else None,
    }


@_never_raises
def test_case_decision_feed(action: str, test_case) -> dict:
    """The `**feed` values of a test case approve or reject audit entry; empty otherwise."""
    if action not in ("APPROVE", "REJECT"):
        return {}
    return {
        "summary": feed_summary(
            "test_case_decided", decision=_DECISION_WORD[action], case=case_label(test_case), title=test_case.title,
        ),
        "record_type": "test_case",
        "record_id": str(test_case.id),
        "requirement_id": requirement_of_test_case(test_case),
    }


def _feed_or_empty(fn):
    """A `**feed` builder that answers {} (an audit entry with no feed values) on error."""
    import functools

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception:
            logger.warning("Could not build the activity feed values: %s", fn.__name__, exc_info=True)
            return {}

    return wrapper


def _label_unless_user(user_id: UUID | None, label: str) -> dict:
    return {} if user_id else {"actor_label": label}


@_feed_or_empty
def scan_feed(kind: str, user_id: UUID | None, changes: dict) -> dict:
    """`**feed` of a scan audit entry; `kind` is accessibility, visual or object_repository."""
    if kind == "object_repository":
        summary = feed_summary(
            "object_repository_scan",
            added=int(changes.get("added") or 0), updated=int(changes.get("updated") or 0),
            missing=int(changes.get("marked_missing") or 0), failed=changes.get("status") == "failed",
        )
        record = {"record_type": "object_repository"}
    else:
        summary = feed_summary(f"{kind}_scan", pages=int(changes.get("pages") or 0))
        record = {}
    return {"summary": summary, **record, **_label_unless_user(user_id, ACTOR_EXECUTION_AGENT)}


@_feed_or_empty
def visual_feed(action: str, pages: list[str], *, approve_all: bool = False) -> dict:
    """`**feed` of a visual baseline approve, approve all, reject or revert entry."""
    if approve_all:
        summary = feed_summary("visual_approved_all", n=len(pages))
    else:
        summary = feed_summary("visual_decided", decision=_DECISION_WORD[action], page=_name(pages[0] if pages else "a page"))
    return {"summary": summary}


_HEAL_DECISION = {
    "heal_accepted": "Accepted", "heal_rejected": "Rejected", "heal_reverted": "Reverted",
    "script_heal_accepted": "Accepted", "script_heal_rejected": "Rejected", "script_heal_reverted": "Reverted",
}


@_feed_or_empty
def locator_heal_feed(action: str, key: object, *, automatic: bool) -> dict:
    """`**feed` of a locator heal entry: automatic apply or undo, or a tester decision."""
    page = page_of(key)
    if automatic:
        kind = "locator_healed" if action == "heal_applied" else "locator_heal_undone"
        return {"summary": feed_summary(kind, page=page), "record_type": "object_repository",
                "actor_label": ACTOR_SELF_HEALING}
    return {"summary": feed_summary("locator_heal_decided", decision=_HEAL_DECISION[action], page=page),
            "record_type": "object_repository"}


@_feed_or_empty
def script_heal_feed(action: str, test_case, *, automatic: bool) -> dict:
    """`**feed` of a script heal entry; `requirement_id` goes into `field_changes`
    through `audit_with_feed`."""
    case = case_label(test_case)
    if automatic:
        kind = "script_healed" if action == "script_heal_applied" else "script_heal_undone"
        feed = {"summary": feed_summary(kind, case=case), "actor_label": ACTOR_SELF_HEALING}
    else:
        feed = {"summary": feed_summary("script_heal_decided", decision=_HEAL_DECISION[action], case=case)}
    return {**feed, "record_type": "test_case", "record_id": str(test_case.id),
            "requirement_id": requirement_of_test_case(test_case)}


@_never_raises
def record_jira_story_created(project_id: UUID, scenario, issue_key: str, *, user_id: UUID | None) -> None:
    """Jira sync of an approved scenario. A person who started the sync is the
    actor; a background sync shows `Jira`."""
    record_feed_event(
        project_id, "JIRA_CREATE", "SCENARIO",
        summary=feed_summary("jira_story_created", issue_key=_name(issue_key), scenario=_name(scenario.scenario_name)),
        user_id=user_id, actor_label=ACTOR_JIRA, record_type="scenario", record_id=scenario.id,
        field_changes={
            "jira_issue_key": issue_key, "scenario_id": str(scenario.id),
            **({"requirement_id": str(scenario.requirement_id)} if scenario.requirement_id else {}),
        },
    )


@_never_raises
def record_jira_retest(project_id: UUID, test_case, issue_key: str) -> None:
    """The Jira webhook marked a test case for retest."""
    record_feed_event(
        project_id, "JIRA_UPDATE", "TESTCASE",
        summary=feed_summary("jira_retest", issue_key=_name(issue_key), case=case_label(test_case)),
        actor_label=ACTOR_JIRA, record_type="test_case", record_id=test_case.id,
        field_changes=test_case_feed(test_case, jira_issue_key=issue_key, status="retest_pending"),
    )


@_never_raises
def record_bug_submitted(
    project_id: UUID, report, test_case, *, user_id: UUID | None, actor_label: str | None,
) -> None:
    """A bug filed in Jira, or linked to an existing issue."""
    case = case_label(test_case) if test_case is not None else "a test case"
    if report.duplicate_of_jira_key and not report.jira_key:
        summary = feed_summary("bug_linked", issue_key=_name(report.duplicate_of_jira_key), case=case)
    else:
        summary = feed_summary("bug_filed", issue_key=_name(report.jira_key), case=case)
    record_feed_event(
        project_id, "SUBMIT", "BUG_REPORT",
        summary=summary, user_id=user_id, actor_label=actor_label or ACTOR_BUG_AGENT,
        record_type="bug_report", record_id=report.id,
        field_changes={"bug_report_id": str(report.id)},
    )


def audit_with_feed(write, action: str, changes: dict | None, feed: dict) -> None:
    """Call `write(action, changes, **log_audit keywords)`, moving a feed's
    `requirement_id` into `field_changes` where the read path finds it."""
    feed = dict(feed or {})
    requirement_id = feed.pop("requirement_id", None)
    if requirement_id:
        changes = {**(changes or {}), "requirement_id": str(requirement_id)}
    write(action, changes, **feed)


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
