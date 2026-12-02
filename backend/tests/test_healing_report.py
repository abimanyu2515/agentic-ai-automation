"""Self healing summary (spec 0011 amendment): build, render, recipients, queue, weekly digest, agent trigger."""

from datetime import datetime
from types import SimpleNamespace
from uuid import uuid4
from zoneinfo import ZoneInfo

from backend.agents.self_healing_agent import SelfHealingAgent
from backend.config.settings import HealReportScheduleConfig, NotificationConfig, SmtpConfig
from backend.models.execution_result import ExecutionResult, ExecutionStatus
from backend.models.state import WorkflowState
from backend.models.test_case import EvaluationStatus, TestCase
from backend.repository.healing_digest_repository import InMemoryHealingDigestStore, JsonHealingDigestStore
from backend.services.healing_report_service import HealingReport, HealingReportService, latest_slot


class FakeSender:
    def __init__(self, fail=False):
        self.sent = []
        self.fail = fail

    def send(self, to, subject, text, html=None):
        if self.fail:
            raise ConnectionRefusedError("smtp down")
        self.sent.append({"to": to, "subject": subject, "text": text, "html": html})


ENABLED = NotificationConfig(heal_report_enabled=True, smtp=SmtpConfig(host="smtp.test", from_address="qa@test"))


def _case(title="Login works"):
    return TestCase(
        scenario_id=uuid4(), title=title, steps=["Open"], expected_result="Opens",
        playwright_script="test()", evaluation_status=EvaluationStatus.APPROVED,
    )


def _state(heals=True, scripts=False, final_status=ExecutionStatus.PASSED):
    case, other = _case(), _case("Search works")
    first = ExecutionResult(test_case_id=case.id, status=ExecutionStatus.FAILED)
    rerun = ExecutionResult(test_case_id=case.id, status=final_status)
    other_result = ExecutionResult(test_case_id=other.id, status=ExecutionStatus.FAILED)
    state = WorkflowState(
        project_id=uuid4(),
        generated_test_cases=[case, other],
        execution_results=[first, other_result, rerun],
        healing_enabled=True,
        execution_batch_id="batch-1",
    )
    if heals:
        state.heal_results = [{
            "key": "login.login", "status": "applied", "method": "deterministic", "confidence": 0.91,
            "verified": "passed", "test_case_ids": [str(case.id)],
            "old_main_locator": "role=button[name=Login]", "new_main_locator": "role=button[name=Log in]",
        }, {
            "key": "search.box", "status": "suggested", "method": "llm", "confidence": 0.6,
            "verified": None, "test_case_ids": [str(other.id)],
        }]
    if scripts:
        state.script_heal_results = [{
            "script_heal_id": str(uuid4()), "test_case_id": str(other.id), "status": "applied",
            "rca_category": "Flaky Test / Automation Issue", "root_cause_summary": "Wait missing",
            "verified": "failed",
        }]
    return state, case, other


def _service(sender=None, emails=None, config=ENABLED, owner_id=None, asked=None, store=None):
    project = SimpleNamespace(name="Shop", owner_id=owner_id)
    repo = SimpleNamespace(get_project=lambda project_id: project)

    def resolver(ids):
        if asked is not None:
            asked.append(list(ids))
        return list(emails or [])

    return HealingReportService(
        project_repo=repo, sender=sender, recipient_resolver=resolver, config=config,
        digest_store=store if store is not None else InMemoryHealingDigestStore(),
    )


# ------------------------------------------------------------------ build and render


def test_nothing_healed_means_no_report():
    state, _, _ = _state(heals=False)
    assert _service().build_report(state) is None


def test_report_holds_first_and_final_results_heals_and_totals():
    state, case, other = _state(scripts=True)
    report = _service().build_report(state, SimpleNamespace(name="Shop"))

    rows = {tc.title: tc for tc in report.test_cases}
    assert rows["Login works"].first_status == "failed" and rows["Login works"].final_status == "passed"
    assert rows["Login works"].runs == 2
    assert rows["Search works"].final_status == "failed" and rows["Search works"].runs == 1
    assert (report.passed, report.failed) == (1, 1)
    assert [h["outcome"] for h in report.locator_heals] == ["kept (rerun passed)", "suggested for review"]
    assert report.heals_kept == 1
    assert report.script_repairs[0]["test_case"] == "Search works"
    assert report.script_repairs[0]["outcome"] == "restored, saved as a suggestion"
    assert (report.fixes_kept, report.fixes_restored) == (0, 1)


def test_render_has_subject_text_and_escaped_html():
    state, _, _ = _state(scripts=True)
    state.generated_test_cases[0].title = "Login <works>"
    service = _service()
    subject, text, html = service.render(service.build_report(state, SimpleNamespace(name="Shop")))

    assert subject == "[Self Healing] Shop: 1 passed, 1 failed after healing"
    assert "Login <works>: failed -> passed (2 run(s))" in text
    assert "login.login: kept (rerun passed) (deterministic, confidence 0.91)" in text
    assert "Search works: restored, saved as a suggestion (RCA: Flaky Test / Automation Issue)" in text
    assert "Login &lt;works&gt;" in html and "<table" in html
    assert "test()" not in text and "test()" not in html  # no scripts in the email


# ------------------------------------------------------------------ recipients


def test_runner_and_owner_are_both_mailed_once():
    asked = []
    runner_id, owner_id = uuid4(), uuid4()
    service = _service(emails=["Tester@Example.com", "tester@example.com", "owner@example.com"], asked=asked)
    emails = service.resolve_recipients(SimpleNamespace(owner_id=owner_id), runner_id)
    assert asked == [[runner_id, owner_id]]
    assert emails == ["Tester@Example.com", "owner@example.com"]


def test_same_user_as_runner_and_owner_is_looked_up_once():
    asked = []
    user = uuid4()
    _service(emails=["a@x.test"], asked=asked).resolve_recipients(SimpleNamespace(owner_id=user), user)
    assert asked == [[user]]


def test_owner_alone_when_no_runner_is_known():
    asked = []
    owner_id = uuid4()
    _service(emails=["owner@x.test"], asked=asked).resolve_recipients(SimpleNamespace(owner_id=owner_id), None)
    assert asked == [[owner_id]]


# ------------------------------------------------------------------ queue


def test_queue_stores_the_summary_and_sends_nothing():
    sender, store = FakeSender(), InMemoryHealingDigestStore()
    state, _, _ = _state()
    state.requested_by_user_id = uuid4()
    outcome = _service(sender, emails=["tester@x.test", "owner@x.test"], owner_id=uuid4(), store=store).queue(state)

    assert outcome == "queued for the weekly summary (2 recipient(s))"
    assert sender.sent == []
    [entry] = store.entries
    assert entry["recipients"] == ["tester@x.test", "owner@x.test"]
    assert entry["report"]["project_name"] == "Shop"
    assert HealingReport.from_dict(entry["report"]).heals_kept == 1


def test_queue_is_off_by_default():
    store = InMemoryHealingDigestStore()
    state, _, _ = _state()
    assert _service(FakeSender(), emails=["a@x.test"], config=NotificationConfig(), store=store).queue(state) == "disabled"
    assert store.entries == []


def test_queue_without_smtp_host_is_disabled():
    state, _, _ = _state()
    config = NotificationConfig(heal_report_enabled=True)
    assert _service(None, emails=["a@x.test"], config=config).queue(state).startswith("disabled")


def test_queue_with_no_recipients_is_skipped():
    store = InMemoryHealingDigestStore()
    state, _, _ = _state()
    assert _service(FakeSender(), emails=[], store=store).queue(state) == "skipped (no recipients)"
    assert store.entries == []


def test_a_store_error_never_raises():
    class BrokenStore(InMemoryHealingDigestStore):
        def add(self, entry):
            raise OSError("disk full")

    state, _, _ = _state()
    assert _service(FakeSender(), emails=["a@x.test"], store=BrokenStore()).queue(state) == "failed (OSError)"


# ------------------------------------------------------------------ weekly schedule

IST = "Asia/Kolkata"
FRIDAY_6PM = NotificationConfig(
    heal_report_enabled=True,
    smtp=SmtpConfig(host="smtp.test", from_address="qa@test"),
    heal_report_schedule=HealReportScheduleConfig(day="friday", time="18:00", timezone=IST),
)


def _at(text):
    """An IST wall clock time, e.g. "2026-12-04 18:05"."""
    return datetime.fromisoformat(text).replace(tzinfo=ZoneInfo(IST))


def test_latest_slot_is_the_last_friday_evening():
    schedule = FRIDAY_6PM.heal_report_schedule
    assert latest_slot(_at("2026-12-04 18:00"), schedule) == _at("2026-12-04 18:00")
    assert latest_slot(_at("2026-12-04 17:59"), schedule) == _at("2026-11-27 18:00")
    assert latest_slot(_at("2026-12-01 09:00"), schedule) == _at("2026-11-27 18:00")
    assert latest_slot(_at("2026-12-06 09:00"), schedule) == _at("2026-12-04 18:00")


def test_schedule_rejects_a_bad_day_or_time():
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        HealReportScheduleConfig(day="funday")
    with pytest.raises(ValidationError):
        HealReportScheduleConfig(time="25:00")
    assert HealReportScheduleConfig(day=" Friday ", time="6:5").time == "06:05"


def _queued_week(store, sender=None, emails=("tester@x.test", "owner@x.test")):
    service = _service(sender or FakeSender(), emails=list(emails), config=FRIDAY_6PM, store=store)
    for when in ("2026-11-30 10:00", "2026-12-02 15:30"):
        state, _, _ = _state(scripts=True)
        assert service.queue(state, now=_at(when)).startswith("queued")
    return service


def test_first_check_only_records_the_slot():
    store = InMemoryHealingDigestStore()
    sender = FakeSender()
    service = _queued_week(store, sender)
    assert service.send_weekly_digest(_at("2026-12-03 12:00")).startswith("started")
    assert store.last_sent_slot == _at("2026-11-27 18:00")
    assert sender.sent == []


def test_nothing_is_sent_before_friday_evening():
    store = InMemoryHealingDigestStore()
    store.last_sent_slot = _at("2026-11-27 18:00")
    sender = FakeSender()
    service = _queued_week(store, sender)
    assert service.send_weekly_digest(_at("2026-12-04 17:59")) == "not due"
    assert sender.sent == [] and len(store.entries) == 2


def test_friday_evening_sends_one_digest_per_recipient_once():
    store = InMemoryHealingDigestStore()
    store.last_sent_slot = _at("2026-11-27 18:00")
    sender = FakeSender()
    service = _queued_week(store, sender)

    assert service.send_weekly_digest(_at("2026-12-04 18:03")) == "sent to 2 recipient(s)"
    assert [mail["to"] for mail in sender.sent] == [["tester@x.test"], ["owner@x.test"]]
    mail = sender.sent[0]
    assert mail["subject"] == (
        "[Self Healing] Weekly summary, week ending 04 Dec 2026: 2 healed run(s), 2 heal(s) and 0 script fix(es) kept"
    )
    assert "Run 1 of 2, healed Mon 30 Nov 2026 10:00" in mail["text"]
    assert "Run 2 of 2, healed Wed 02 Dec 2026 15:30" in mail["text"]
    assert "login.login: kept (rerun passed)" in mail["text"]
    assert "Search works: restored, saved as a suggestion" in mail["text"]
    assert "Week ending 04 Dec 2026" in mail["html"] and "<table" in mail["html"]
    assert "test()" not in mail["text"] and "test()" not in mail["html"]
    assert store.entries == [] and store.last_sent_slot == _at("2026-12-04 18:00")

    # The next check the same evening sends nothing again.
    assert service.send_weekly_digest(_at("2026-12-04 18:10")) == "not due"
    assert len(sender.sent) == 2


def test_a_run_queued_after_the_slot_waits_for_next_week():
    store = InMemoryHealingDigestStore()
    store.last_sent_slot = _at("2026-11-27 18:00")
    sender = FakeSender()
    service = _service(sender, emails=["a@x.test"], config=FRIDAY_6PM, store=store)
    state, _, _ = _state()
    service.queue(state, now=_at("2026-12-04 19:00"))

    # The server was down at 18:00 and catches up at 19:30: the 19:00 run is next week's.
    assert service.send_weekly_digest(_at("2026-12-04 19:30")) == "sent to 0 recipient(s)"
    assert sender.sent == [] and len(store.entries) == 1
    assert service.send_weekly_digest(_at("2026-12-11 18:00")) == "sent to 1 recipient(s)"
    assert store.entries == []


def test_a_missed_friday_is_sent_when_the_server_is_back():
    store = InMemoryHealingDigestStore()
    store.last_sent_slot = _at("2026-11-27 18:00")
    sender = FakeSender()
    service = _queued_week(store, sender)
    assert service.send_weekly_digest(_at("2026-12-07 08:00")) == "sent to 2 recipient(s)"


def test_a_failed_recipient_keeps_their_runs_for_next_week():
    class OneFails(FakeSender):
        def send(self, to, subject, text, html=None):
            if to == ["owner@x.test"]:
                raise ConnectionRefusedError("mailbox down")
            super().send(to, subject, text, html)

    store = InMemoryHealingDigestStore()
    store.last_sent_slot = _at("2026-11-27 18:00")
    sender = OneFails()
    service = _queued_week(store, sender)

    assert service.send_weekly_digest(_at("2026-12-04 18:00")) == "sent to 1 recipient(s), 1 failed (kept for next week)"
    assert [entry["recipients"] for entry in store.entries] == [["owner@x.test"], ["owner@x.test"]]


def test_digest_is_not_sent_while_mail_is_off_and_runs_stay_queued():
    store = InMemoryHealingDigestStore()
    store.last_sent_slot = _at("2026-11-27 18:00")
    _queued_week(store)
    off = _service(FakeSender(), emails=["a@x.test"], config=NotificationConfig(), store=store)
    assert off.send_weekly_digest(_at("2026-12-04 18:00")) == "disabled"
    assert len(store.entries) == 2 and store.last_sent_slot == _at("2026-11-27 18:00")


def test_json_store_round_trip(tmp_path):
    store = JsonHealingDigestStore(tmp_path / "digest.json")
    store.add({"id": "1", "queued_at": "x", "project_id": "p", "recipients": ["A@x.test", "b@x.test"], "report": {}})
    store.set_last_sent_slot(_at("2026-12-04 18:00"))
    store.mark_delivered({"1": {"a@x.test"}})

    reopened = JsonHealingDigestStore(tmp_path / "digest.json")
    assert [entry["recipients"] for entry in reopened.list_entries()] == [["b@x.test"]]
    assert reopened.get_last_sent_slot() == _at("2026-12-04 18:00")
    reopened.mark_delivered({"1": {"b@x.test"}})
    assert reopened.list_entries() == []


# ------------------------------------------------------------------ agent trigger


class FakeReportService:
    def __init__(self, outcome="queued for the weekly summary (1 recipient(s))", fail=False):
        self.calls = 0
        self.outcome = outcome
        self.fail = fail

    def queue(self, state):
        self.calls += 1
        if self.fail:
            raise RuntimeError("boom")
        return self.outcome


def _agent(report, rerun_ids=None):
    """An agent whose healing phase is a no-op that optionally schedules a rerun."""
    agent = SelfHealingAgent(project_id=uuid4(), report_service=report)
    agent._run = lambda state: (setattr(state, "heal_rerun_test_case_ids", list(rerun_ids or [])) or state)
    return agent


def test_nothing_queued_on_a_visit_that_schedules_a_rerun():
    report = FakeReportService()
    state, case, _ = _state()
    _agent(report, rerun_ids=[case.id]).run(state)
    assert report.calls == 0 and state.heal_report_status is None


def test_queued_once_on_the_finishing_visit_and_never_again():
    report = FakeReportService()
    state, _, _ = _state()
    agent = _agent(report)
    agent.run(state)
    agent.run(state)
    assert report.calls == 1
    assert state.heal_report_status == "queued for the weekly summary (1 recipient(s))"
    assert any("summary report queued for the weekly summary" in line for line in state.logs)


def test_nothing_queued_when_healing_is_off_or_nothing_was_healed():
    report = FakeReportService()
    off, _, _ = _state()
    off.healing_enabled = False
    _agent(report).run(off)
    nothing, _, _ = _state(heals=False)
    _agent(report).run(nothing)
    assert report.calls == 0


def test_a_report_error_never_breaks_the_agent():
    state, _, _ = _state()
    returned = _agent(FakeReportService(fail=True)).run(state)
    assert returned is state and state.heal_report_status == "failed (RuntimeError)"
