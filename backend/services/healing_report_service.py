"""
Self healing summary report, sent as a weekly digest (spec 0011 amendment).

When SelfHealingAgent finishes a run in which it recorded at least one locator
heal or script repair, this service builds a summary (each test case's first
and final result, every heal and script fix with its outcome) and queues it for
the user who started the run and the project owner (`queue`).

Once a week (Friday 18:00 server time by default, `notifications.heal_report_schedule`)
`send_weekly_digest` mails each recipient one email covering every run queued
for them, then drops what it delivered. A recipient whose mail failed keeps
their runs for the next week's digest.

`queue` and `send_weekly_digest` never raise: a mail problem must not change a
run's result or stop the worker. The report holds no credentials, no scripts,
and no target passwords.
"""

import asyncio
import html
import logging
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from backend.config.settings import HealReportScheduleConfig, NotificationConfig, get_settings
from backend.models.state import WorkflowState
from backend.repository.healing_digest_repository import HealingDigestStore, get_healing_digest_store
from backend.services.email_service import EmailSender, SmtpEmailSender

logger = logging.getLogger(__name__)

RecipientResolver = Callable[[list[UUID]], list[str]]

_HEAL_OUTCOMES = {
    "passed": "kept (rerun passed)",
    "failed": "put back as a suggestion",
    "pending_script_repair": "waiting for script repair",
    "error": "could not be checked",
}
_SCRIPT_OUTCOMES = {
    "passed": "kept (rerun passed)",
    "failed": "restored, saved as a suggestion",
    "error": "could not be checked",
}


@dataclass
class TestCaseOutcome:
    test_case_id: str
    title: str
    first_status: str
    final_status: str
    runs: int


@dataclass
class HealingReport:
    project_id: str
    project_name: str
    requirement_title: str | None
    batch_id: str | None
    test_cases: list[TestCaseOutcome] = field(default_factory=list)
    locator_heals: list[dict] = field(default_factory=list)
    script_repairs: list[dict] = field(default_factory=list)

    @property
    def passed(self) -> int:
        return sum(1 for tc in self.test_cases if tc.final_status == "passed")

    @property
    def failed(self) -> int:
        return len(self.test_cases) - self.passed

    @property
    def heals_kept(self) -> int:
        return sum(1 for heal in self.locator_heals if heal["verified"] == "passed")

    @property
    def fixes_kept(self) -> int:
        return sum(1 for fix in self.script_repairs if fix["verified"] == "passed")

    @property
    def fixes_restored(self) -> int:
        return sum(1 for fix in self.script_repairs if fix["verified"] == "failed")

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "HealingReport":
        data = dict(data)
        data["test_cases"] = [TestCaseOutcome(**tc) for tc in data.get("test_cases") or []]
        return cls(**data)


def latest_slot(now: datetime, schedule: HealReportScheduleConfig) -> datetime:
    """The most recent scheduled send time at or before `now`, as an aware datetime.

    With no `timezone` the server's local time is used (DST aware)."""
    hour, minute = (int(part) for part in schedule.time.split(":"))
    if schedule.timezone:
        from zoneinfo import ZoneInfo

        local_now = now.astimezone(ZoneInfo(schedule.timezone))
        tzinfo = local_now.tzinfo
    else:
        local_now = now.astimezone().replace(tzinfo=None)
        tzinfo = None
    days_back = (local_now.weekday() - schedule.weekday) % 7
    day = local_now.date() - timedelta(days=days_back)
    slot = datetime(day.year, day.month, day.day, hour, minute, tzinfo=tzinfo)
    if slot > local_now:
        slot -= timedelta(days=7)
    # A naive slot is server local time; astimezone() makes it aware.
    return slot if tzinfo is not None else slot.astimezone()


def _status(value) -> str:
    return str(getattr(value, "value", value) or "unknown")


def _heal_outcome(heal: dict) -> str:
    if heal.get("status") != "applied":
        return "suggested for review"
    return _HEAL_OUTCOMES.get(heal.get("verified") or "", "applied, not yet checked")


def _script_outcome(fix: dict) -> str:
    if fix.get("status") != "applied":
        return "suggested for review"
    return _SCRIPT_OUTCOMES.get(fix.get("verified") or "", "applied, not yet checked")


def lookup_user_emails(user_ids: list[UUID]) -> list[str]:
    """Active users' emails, in the order asked. Rolls back on any database error."""
    from backend.database.db_models import UserDB
    from backend.database.request_session import data_session

    if not user_ids:
        return []
    with data_session() as session:  # spec 0022: never a second session in a request
        try:
            rows = session.query(UserDB).filter(UserDB.id.in_(user_ids)).all()
        except Exception:
            session.rollback()
            raise
        by_id = {row.id: row for row in rows if row.is_active and row.email}
        return [by_id[uid].email for uid in user_ids if uid in by_id]


class HealingReportService:
    def __init__(
        self,
        project_repo=None,
        sender: EmailSender | None = None,
        recipient_resolver: RecipientResolver | None = None,
        config: NotificationConfig | None = None,
        digest_store: HealingDigestStore | None = None,
    ):
        self._project_repo = project_repo
        self._sender = sender
        self._resolve = recipient_resolver or lookup_user_emails
        self._config = config
        self._digest_store = digest_store

    @property
    def digest_store(self) -> HealingDigestStore:
        if self._digest_store is None:
            self._digest_store = get_healing_digest_store()
        return self._digest_store

    @property
    def config(self) -> NotificationConfig:
        if self._config is None:
            self._config = get_settings().notifications
        return self._config

    @property
    def project_repo(self):
        if self._project_repo is None:
            from backend.repository.project_repository import get_project_repository

            self._project_repo = get_project_repository()
        return self._project_repo

    @property
    def sender(self) -> EmailSender:
        if self._sender is None:
            self._sender = SmtpEmailSender(self.config.smtp)
        return self._sender

    # ------------------------------------------------------------ building

    def build_report(self, state: WorkflowState, project=None) -> HealingReport | None:
        if not state.heal_results and not state.script_heal_results:
            return None
        titles = {str(tc.id): tc.title for tc in state.generated_test_cases}

        first: dict[str, str] = {}
        runs: dict[str, int] = {}
        for result in state.execution_results:
            key = str(result.test_case_id)
            first.setdefault(key, _status(result.status))
            runs[key] = runs.get(key, 0) + 1
        test_cases = [
            TestCaseOutcome(
                test_case_id=str(result.test_case_id),
                title=titles.get(str(result.test_case_id), str(result.test_case_id)),
                first_status=first[str(result.test_case_id)],
                final_status=_status(result.status),
                runs=runs[str(result.test_case_id)],
            )
            for result in state.latest_results()
        ]

        locator_heals = [
            {
                "key": heal.get("key", ""),
                "method": heal.get("method", ""),
                "confidence": float(heal.get("confidence") or 0.0),
                "status": heal.get("status", ""),
                "verified": heal.get("verified"),
                "outcome": _heal_outcome(heal),
                "old_locator": heal.get("old_main_locator"),
                "new_locator": heal.get("new_main_locator"),
            }
            for heal in state.heal_results
        ]
        script_repairs = [
            {
                "test_case": titles.get(str(fix.get("test_case_id")), str(fix.get("test_case_id"))),
                "rca_category": fix.get("rca_category") or "",
                "root_cause_summary": fix.get("root_cause_summary") or "",
                "status": fix.get("status", ""),
                "verified": fix.get("verified"),
                "outcome": _script_outcome(fix),
            }
            for fix in state.latest_script_heals()
        ]

        requirement = state.requirement
        return HealingReport(
            project_id=str(state.project_id or ""),
            project_name=getattr(project, "name", None) or str(state.project_id or "Unknown project"),
            requirement_title=getattr(requirement, "title", None),
            batch_id=state.execution_batch_id,
            test_cases=test_cases,
            locator_heals=locator_heals,
            script_repairs=script_repairs,
        )

    def render(self, report: HealingReport) -> tuple[str, str, str]:
        subject = (
            f"[Self Healing] {report.project_name}: "
            f"{report.passed} passed, {report.failed} failed after healing"
        )

        lines = [
            "Self healing summary report",
            "",
            f"Project: {report.project_name}",
        ]
        if report.requirement_title:
            lines.append(f"Requirement: {report.requirement_title}")
        if report.batch_id:
            lines.append(f"Run: {report.batch_id}")
        lines += [
            "",
            f"Test cases: {report.passed} passed, {report.failed} failed after healing",
            f"Locator heals: {len(report.locator_heals)} recorded, {report.heals_kept} kept",
            f"Script repairs: {len(report.script_repairs)} recorded, "
            f"{report.fixes_kept} kept, {report.fixes_restored} restored",
            "",
            "Test cases",
        ]
        for tc in report.test_cases:
            lines.append(f"  - {tc.title}: {tc.first_status} -> {tc.final_status} ({tc.runs} run(s))")
        if report.locator_heals:
            lines += ["", "Locator heals"]
            for heal in report.locator_heals:
                lines.append(
                    f"  - {heal['key']}: {heal['outcome']} "
                    f"({heal['method']}, confidence {heal['confidence']:.2f})"
                )
                if heal["old_locator"] or heal["new_locator"]:
                    lines.append(f"      {heal['old_locator'] or '-'} -> {heal['new_locator'] or '-'}")
        if report.script_repairs:
            lines += ["", "Script repairs"]
            for fix in report.script_repairs:
                lines.append(f"  - {fix['test_case']}: {fix['outcome']} (RCA: {fix['rca_category']})")
                if fix["root_cause_summary"]:
                    lines.append(f"      {fix['root_cause_summary']}")
        lines += ["", "Review suggested heals and script fixes in the application."]
        text = "\n".join(lines)

        return subject, text, self._render_html(report)

    def _render_html(self, report: HealingReport, standalone: bool = True) -> str:
        """The run's HTML. With standalone off (one run inside the weekly digest)
        the outer wrapper, title, and footer are left out."""
        e = html.escape
        cell = 'style="padding:6px 10px;border-bottom:1px solid #e5e7eb;text-align:left"'
        head = 'style="padding:6px 10px;border-bottom:2px solid #d1d5db;text-align:left;background:#f9fafb"'

        def table(headers: list[str], rows: list[list[str]]) -> str:
            header_html = "".join(f"<th {head}>{e(h)}</th>" for h in headers)
            body_html = "".join(
                "<tr>" + "".join(f"<td {cell}>{e(str(v))}</td>" for v in row) + "</tr>" for row in rows
            )
            return (
                '<table style="border-collapse:collapse;font-size:14px;margin:8px 0 20px">'
                f"<thead><tr>{header_html}</tr></thead><tbody>{body_html}</tbody></table>"
            )

        def status_badge(status: str) -> str:
            return status.upper()

        meta = f"<p><strong>Project:</strong> {e(report.project_name)}"
        if report.requirement_title:
            meta += f"<br><strong>Requirement:</strong> {e(report.requirement_title)}"
        if report.batch_id:
            meta += f"<br><strong>Run:</strong> {e(report.batch_id)}"
        meta += "</p>"

        parts = [
            '<div style="font-family:Segoe UI,Arial,sans-serif;color:#111827">',
            "<h2 style=\"margin:0 0 8px\">Self healing summary report</h2>",
        ] if standalone else []
        parts += [
            meta,
            "<p>"
            f"<strong>{report.passed}</strong> passed, <strong>{report.failed}</strong> failed after healing. "
            f"Locator heals kept: {report.heals_kept} of {len(report.locator_heals)}. "
            f"Script fixes kept: {report.fixes_kept}, restored: {report.fixes_restored}."
            "</p>",
            "<h3>Test cases</h3>",
            table(
                ["Test case", "First run", "Final result", "Runs"],
                [[tc.title, status_badge(tc.first_status), status_badge(tc.final_status), tc.runs]
                 for tc in report.test_cases],
            ),
        ]
        if report.locator_heals:
            parts += [
                "<h3>Locator heals</h3>",
                table(
                    ["Element", "Outcome", "Method", "Confidence", "Old locator", "New locator"],
                    [[h["key"], h["outcome"], h["method"], f"{h['confidence']:.2f}",
                      h["old_locator"] or "-", h["new_locator"] or "-"] for h in report.locator_heals],
                ),
            ]
        if report.script_repairs:
            parts += [
                "<h3>Script repairs</h3>",
                table(
                    ["Test case", "Outcome", "RCA", "Root cause"],
                    [[f["test_case"], f["outcome"], f["rca_category"], f["root_cause_summary"] or "-"]
                     for f in report.script_repairs],
                ),
            ]
        if standalone:
            parts += [
                '<p style="color:#6b7280;font-size:12px">Review suggested heals and script fixes in the application.</p>',
                "</div>",
            ]
        return "".join(parts)

    # ------------------------------------------------------------ recipients

    def resolve_recipients(self, project, requested_by_user_id: UUID | None) -> list[str]:
        ids: list[UUID] = []
        for candidate in (requested_by_user_id, getattr(project, "owner_id", None)):
            if candidate is None:
                continue
            uid = candidate if isinstance(candidate, UUID) else UUID(str(candidate))
            if uid not in ids:
                ids.append(uid)
        emails: list[str] = []
        seen: set[str] = set()
        for email in self._resolve(ids):
            normalized = email.strip().lower()
            if normalized and normalized not in seen:
                seen.add(normalized)
                emails.append(email.strip())
        return emails

    # ------------------------------------------------------------ queueing

    def _mail_ready(self) -> str | None:
        """None when mail can go out, otherwise the reason it cannot."""
        if not self.config.heal_report_enabled:
            return "disabled"
        smtp = self.config.smtp
        if self._sender is None and not (smtp.host and smtp.from_address):
            return "disabled (SMTP is not configured)"
        return None

    def queue(self, state: WorkflowState, now: datetime | None = None) -> str:
        """Queue the run's summary for the weekly digest. Returns a short outcome
        for the run log; never raises."""
        try:
            blocked = self._mail_ready()
            if blocked:
                return blocked
            project = self.project_repo.get_project(state.project_id) if state.project_id else None
            report = self.build_report(state, project)
            if report is None:
                return "skipped (nothing was healed)"
            recipients = self.resolve_recipients(project, state.requested_by_user_id)
            if not recipients:
                return "skipped (no recipients)"
            self.digest_store.add({
                "id": str(uuid4()),
                "queued_at": (now or datetime.now(timezone.utc)).isoformat(),
                "project_id": report.project_id,
                "recipients": recipients,
                "report": report.to_dict(),
            })
            return f"queued for the weekly summary ({len(recipients)} recipient(s))"
        except Exception as exc:
            logger.exception("Queueing the self healing summary failed: project_id=%s", state.project_id)
            return f"failed ({type(exc).__name__})"

    # ------------------------------------------------------------ weekly digest

    def render_weekly(self, runs: list[tuple[datetime, HealingReport]], week_ending: datetime) -> tuple[str, str, str]:
        """One digest email for a recipient: totals, then each queued run in order."""
        reports = [report for _, report in runs]
        heals = sum(len(r.locator_heals) for r in reports)
        heals_kept = sum(r.heals_kept for r in reports)
        fixes = sum(len(r.script_repairs) for r in reports)
        fixes_kept = sum(r.fixes_kept for r in reports)
        fixes_restored = sum(r.fixes_restored for r in reports)
        projects = sorted({r.project_name for r in reports})
        week = week_ending.strftime("%d %b %Y")

        subject = (
            f"[Self Healing] Weekly summary, week ending {week}: "
            f"{len(reports)} healed run(s), {heals_kept} heal(s) and {fixes_kept} script fix(es) kept"
        )
        totals = [
            f"Healed runs: {len(reports)} across {len(projects)} project(s) ({', '.join(projects)})",
            f"Locator heals: {heals} recorded, {heals_kept} kept",
            f"Script repairs: {fixes} recorded, {fixes_kept} kept, {fixes_restored} restored",
        ]
        lines = [f"Self healing weekly summary, week ending {week}", "", *totals]
        for number, (queued_at, report) in enumerate(runs, 1):
            lines += ["", "=" * 60, f"Run {number} of {len(runs)}, healed {queued_at.strftime('%a %d %b %Y %H:%M')}"]
            _, run_text, _ = self.render(report)
            lines += run_text.split("\n")[1:-2]  # drop the single run title and footer
        lines += ["", "Review suggested heals and script fixes in the application."]

        e = html.escape
        parts = [
            '<div style="font-family:Segoe UI,Arial,sans-serif;color:#111827">',
            f'<h2 style="margin:0 0 8px">Self healing weekly summary</h2><p>Week ending {e(week)}</p>',
            "<ul>" + "".join(f"<li>{e(t)}</li>" for t in totals) + "</ul>",
        ]
        for number, (queued_at, report) in enumerate(runs, 1):
            parts.append(
                '<hr style="border:none;border-top:1px solid #d1d5db;margin:24px 0">'
                f'<h3 style="margin:0">Run {number} of {len(runs)}: {e(report.project_name)}</h3>'
                f'<p style="color:#6b7280;margin:4px 0">Healed {e(queued_at.strftime("%a %d %b %Y %H:%M"))}</p>'
            )
            parts.append(self._render_html(report, standalone=False))
        parts += [
            '<p style="color:#6b7280;font-size:12px">Review suggested heals and script fixes in the application.</p>',
            "</div>",
        ]
        return subject, "\n".join(lines), "".join(parts)

    def send_weekly_digest(self, now: datetime | None = None) -> str:
        """Send the digest when a scheduled slot has passed since the last one.

        Returns a short outcome for the log; never raises. The first call on a
        new store only records the current slot, so a fresh install never mails
        straight away."""
        try:
            now = now or datetime.now(timezone.utc)
            slot = latest_slot(now, self.config.heal_report_schedule)
            last = self.digest_store.get_last_sent_slot()
            if last is None:
                self.digest_store.set_last_sent_slot(slot)
                return "started (next digest at the next scheduled time)"
            if last >= slot:
                return "not due"
            blocked = self._mail_ready()
            if blocked:
                # Nothing is sent; queued runs wait until mail is set up.
                return blocked

            by_recipient: dict[str, tuple[str, list[tuple[str, datetime, HealingReport]]]] = {}
            for entry in self.digest_store.list_entries():
                queued_at = datetime.fromisoformat(entry["queued_at"])
                if queued_at > slot:
                    continue  # queued after the slot: next week's digest
                report = HealingReport.from_dict(entry["report"])
                for email in entry["recipients"]:
                    key = email.strip().lower()
                    by_recipient.setdefault(key, (email.strip(), []))[1].append((entry["id"], queued_at, report))

            delivered: dict[str, set[str]] = {}
            failed = 0
            for key, (email, runs) in by_recipient.items():
                runs.sort(key=lambda run: run[1])
                local = [(queued_at.astimezone(slot.tzinfo), report) for _, queued_at, report in runs]
                subject, text, html_body = self.render_weekly(local, slot)
                try:
                    self.sender.send([email], subject, text, html_body)
                except Exception:
                    failed += 1
                    logger.exception("Weekly self healing digest failed for one recipient")
                    continue
                for entry_id, _, _ in runs:
                    delivered.setdefault(entry_id, set()).add(key)

            self.digest_store.mark_delivered(delivered)
            self.digest_store.set_last_sent_slot(slot)
            outcome = f"sent to {len(by_recipient) - failed} recipient(s)"
            if failed:
                outcome += f", {failed} failed (kept for next week)"
            return outcome
        except Exception as exc:
            logger.exception("Weekly self healing digest failed")
            return f"failed ({type(exc).__name__})"


async def healing_digest_worker(service_factory: Callable[[], HealingReportService] = HealingReportService):
    """Background loop started with the app. Checks every few minutes whether the
    weekly slot has passed and sends the digest. A missed slot (server down on
    Friday evening) is sent on the first check after the server is back."""
    logger.info("Self healing weekly digest worker starting")
    await asyncio.sleep(15)
    while True:
        interval = 300
        try:
            service = service_factory()
            interval = service.config.heal_report_schedule.check_interval_seconds
            outcome = await asyncio.to_thread(service.send_weekly_digest)
            if outcome not in ("not due", "disabled"):
                logger.info("Self healing weekly digest: %s", outcome)
        except Exception:
            logger.exception("Self healing weekly digest worker tick failed")
        await asyncio.sleep(interval)
