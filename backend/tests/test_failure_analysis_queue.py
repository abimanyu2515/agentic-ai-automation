"""Spec 0024: the failure analysis queue for UI and batch runs.

The queue runs with fakes for the LLM analysis, retrieval, reports, knowledge,
and Jira, on a real JSON store (and the PostgreSQL repository on SQLite for
the conditional write), so no test needs a live LLM, RAGFlow, or Jira.
"""
from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend.models.execution_result import AnalysisStatus, ExecutionResult, ExecutionStatus
from backend.repository.project_repository import JSONProjectRepository
from backend.services.failure_analysis_queue import INTERRUPTED_ROOT_CAUSE, FailureAnalysisQueue
from backend.services.log_analysis_service import LogAnalysisService

PRODUCT_BUG = "Product Bug"
ROOT_CAUSE = "Login API returned 500."


# ---------------------------------------------------------------- fakes


def _settings(retrieval: bool = False, workers: int = 2, max_age_hours: float = 24):
    return SimpleNamespace(
        rag=SimpleNamespace(workflow_retrieval_enabled=retrieval),
        failure_analysis=SimpleNamespace(workers=workers, sweep_max_age_hours=max_age_hours),
    )


class FakeAnalysis:
    """Stands in for LogAnalysisService.analyze. Sets the status as the real one does."""

    def __init__(self, category=PRODUCT_BUG, error=None, gate=None):
        self.category = category
        self.error = error
        self.gate = gate
        self.calls = []
        self.active = 0
        self.peak = 0
        self._lock = threading.Lock()

    def analyze(self, project_id, result, test_case=None, retrieved_context=None):
        with self._lock:
            self.calls.append((result.id, retrieved_context))
            self.active += 1
            self.peak = max(self.peak, self.active)
        try:
            if self.gate is not None:
                self.gate.wait(5)
            if self.error is not None:
                raise self.error
            result.failure_category = self.category
            result.root_cause_summary = ROOT_CAUSE
            result.confidence = 0.9
            LogAnalysisService._set_status(result, AnalysisStatus.DONE)
            return result
        finally:
            with self._lock:
                self.active -= 1


class FakeBugReports:
    def __init__(self):
        self.drafted = []

    def draft_from_execution(self, project_id, result, case, context=None):
        self.drafted.append((result.id, context))
        result.bug_report_id = uuid4()
        return result


class Recorder:
    def __init__(self):
        self.calls = []

    def __call__(self, *args):
        self.calls.append(args)


class Harness:
    """A queue wired to fakes, on one shared JSON store."""

    def __init__(self, repo, analysis=None, retrieval=False, workers=2, retrieval_agent=None, clock=None):
        self.repo = repo
        self.analysis = analysis or FakeAnalysis()
        self.bugs = FakeBugReports()
        self.knowledge = Recorder()
        self.reports = Recorder()
        self.comments = Recorder()
        self.released = Recorder()
        self.queue = FailureAnalysisQueue(
            workers=workers,
            service_factory=lambda: SimpleNamespace(
                repo=repo, analysis_service=self.analysis, bug_report_service=self.bugs,
            ),
            settings=_settings(retrieval=retrieval),
            retrieval_agent_factory=(lambda: retrieval_agent) if retrieval_agent else None,
            report_compiler=lambda repo_, project_id, saved: self.reports(project_id, saved.id, saved),
            knowledge_queue=self.knowledge,
            jira_comment=self.comments,
            session_release=self.released,
            clock=clock,
        )

    def run(self, project_id, execution_id):
        """Run one job on this thread (the queue's own job body)."""
        self.queue._run_job(project_id, execution_id)


@pytest.fixture
def repo(tmp_path):
    return JSONProjectRepository(tmp_path / "store.json")


def _pending(repo, project_id, **extra):
    result = ExecutionResult(
        test_case_id=uuid4(), status=ExecutionStatus.FAILED, error_message="boom",
        analysis_status=AnalysisStatus.PENDING, **extra,
    )
    repo.save_execution_result(project_id, result)
    return result


def _wait_until(check, seconds=5.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if check():
            return True
        time.sleep(0.02)
    return check()


# ---------------------------------------------------------------- the job


def test_job_saves_done_and_refreshes_knowledge_report_and_jira(repo):
    # AC-4, AC-5, AC-7: pending → done, then every refresh runs once.
    project_id = uuid4()
    run = _pending(repo, project_id, timeline=[{"type": "error"}], screenshots=["a.png"])
    harness = Harness(repo)

    harness.run(project_id, run.id)

    saved = repo.get_execution_result(project_id, run.id)
    assert saved.analysis_status == AnalysisStatus.DONE
    assert saved.analyzed_at is not None
    assert (saved.failure_category, saved.root_cause_summary) == (PRODUCT_BUG, ROOT_CAUSE)
    assert harness.knowledge.calls == [(project_id, "execution_failure", run.id)]
    [(report_project, report_id, compiled)] = harness.reports.calls
    assert (report_project, report_id) == (project_id, run.id)
    assert compiled.root_cause_summary == ROOT_CAUSE
    assert compiled._raw_payload == {"timeline": [{"type": "error"}], "screenshots": ["a.png"]}
    assert len(harness.comments.calls) == 1
    assert harness.released.calls  # the job releases its session when it ends


def test_product_bug_gets_a_draft_and_its_bug_id_is_saved(repo):
    # AC-6.
    project_id = uuid4()
    run = _pending(repo, project_id)
    harness = Harness(repo)

    harness.run(project_id, run.id)

    assert [drafted[0] for drafted in harness.bugs.drafted] == [run.id]
    assert repo.get_execution_result(project_id, run.id).bug_report_id is not None


def test_other_categories_get_no_bug_draft(repo):
    project_id = uuid4()
    run = _pending(repo, project_id)
    harness = Harness(repo, analysis=FakeAnalysis(category="Test Script Error"))

    harness.run(project_id, run.id)

    assert harness.bugs.drafted == []
    assert repo.get_execution_result(project_id, run.id).bug_report_id is None


def test_late_duplicate_skips_every_refresh(repo):
    # AC-5, AC-7: the conditional write changed nothing, so nothing else runs.
    project_id = uuid4()
    run = _pending(repo, project_id)
    harness = Harness(repo)
    original = repo.save_execution_analysis

    def finished_meanwhile(project_id_, execution_id, fields):
        stored = repo.get_execution_result(project_id_, execution_id)
        stored.analysis_status = AnalysisStatus.DONE
        stored.failure_category = "Test Script Error"
        repo.save_execution_result(project_id_, stored)
        return original(project_id_, execution_id, fields)

    repo.save_execution_analysis = finished_meanwhile
    harness.run(project_id, run.id)

    assert repo.get_execution_result(project_id, run.id).failure_category == "Test Script Error"
    assert harness.knowledge.calls == harness.reports.calls == harness.comments.calls == []
    assert harness.bugs.drafted == []


def test_run_that_is_no_longer_pending_is_not_analysed(repo):
    project_id = uuid4()
    run = _pending(repo, project_id)
    harness = Harness(repo)
    harness.run(project_id, run.id)

    harness.run(project_id, run.id)

    assert len(harness.analysis.calls) == 1
    assert len(harness.comments.calls) == 1


def test_llm_failure_ends_as_fallback_without_a_jira_comment(repo):
    # AC-8, AC-7: one call, fallback fields, refreshes still run, no comment.
    project_id = uuid4()
    run = _pending(repo, project_id)
    service = LogAnalysisService(
        llm_service=SimpleNamespace(structured_generate=_raise_provider_down),
        repo=SimpleNamespace(
            get_execution_results=lambda project_id: [],
            is_execution_deleted=lambda project_id, execution_id: False,
        ),
        vault=SimpleNamespace(get_credentials=lambda project_id: None),
    )
    calls = []
    original = service.llm_service.structured_generate
    service.llm_service.structured_generate = lambda **kwargs: (calls.append(1), original(**kwargs))[1]
    harness = Harness(repo, analysis=service)

    harness.run(project_id, run.id)

    saved = repo.get_execution_result(project_id, run.id)
    assert saved.analysis_status == AnalysisStatus.FALLBACK
    assert saved.analyzed_at is not None
    assert saved.failure_category == "Test Environment Issue"
    assert saved.suggest_retry is True
    assert len(calls) == 1
    assert harness.comments.calls == []
    assert len(harness.knowledge.calls) == len(harness.reports.calls) == 1


def _raise_provider_down(**kwargs):
    raise RuntimeError("provider down")


def test_analyser_that_raises_still_ends_as_fallback(repo):
    # AC-8: even an unexpected exception from `analyze` ends the run.
    project_id = uuid4()
    run = _pending(repo, project_id)
    harness = Harness(repo, analysis=FakeAnalysis(error=RuntimeError("exploded")))

    harness.run(project_id, run.id)

    saved = repo.get_execution_result(project_id, run.id)
    assert saved.analysis_status == AnalysisStatus.FALLBACK
    assert harness.comments.calls == []


def test_a_failing_refresh_step_never_stops_the_others(repo):
    project_id = uuid4()
    run = _pending(repo, project_id)
    harness = Harness(repo)

    def broken(*args):
        raise RuntimeError("RAGFlow down")

    harness.queue._knowledge_queue = broken
    harness.run(project_id, run.id)

    assert len(harness.reports.calls) == 1
    assert len(harness.comments.calls) == 1


# ---------------------------------------------------------------- retrieval (AC-3)


class FakeRetrieval:
    def __init__(self, context=None, error=None):
        self.context = context or [{"source_type": "defect", "source_ref": "SHOP-1", "text": "known 500"}]
        self.error = error
        self.states = []

    def run(self, state):
        self.states.append(state)
        if self.error is not None:
            raise self.error
        state.retrieved_context = self.context
        return state


def test_retrieval_on_passes_its_context_to_the_analysis_and_the_draft(repo):
    project_id = uuid4()
    run = _pending(repo, project_id)
    retrieval = FakeRetrieval()
    harness = Harness(repo, retrieval=True, retrieval_agent=retrieval)

    harness.run(project_id, run.id)

    assert len(retrieval.states) == 1
    assert retrieval.states[0].project_id == project_id
    assert [r.id for r in retrieval.states[0].execution_results] == [run.id]
    assert harness.analysis.calls == [(run.id, retrieval.context)]
    assert harness.bugs.drafted[0][1] == retrieval.context


def test_retrieval_off_makes_no_retrieval_call(repo):
    project_id = uuid4()
    run = _pending(repo, project_id)
    retrieval = FakeRetrieval()
    harness = Harness(repo, retrieval=False, retrieval_agent=retrieval)

    harness.run(project_id, run.id)

    assert retrieval.states == []
    assert harness.analysis.calls == [(run.id, None)]
    assert repo.get_execution_result(project_id, run.id).analysis_status == AnalysisStatus.DONE


def test_retrieval_error_never_stops_the_analysis(repo):
    project_id = uuid4()
    run = _pending(repo, project_id)
    harness = Harness(repo, retrieval=True, retrieval_agent=FakeRetrieval(error=RuntimeError("search down")))

    harness.run(project_id, run.id)

    assert harness.analysis.calls == [(run.id, None)]
    assert repo.get_execution_result(project_id, run.id).analysis_status == AnalysisStatus.DONE


# ---------------------------------------------------------------- lost update guards (AC-4)


def test_another_writers_fields_survive_the_job(repo):
    project_id = uuid4()
    run = _pending(repo, project_id)
    harness = Harness(repo)
    analyse = harness.analysis.analyze

    def with_concurrent_writer(project_id_, result, test_case=None, retrieved_context=None):
        stored = repo.get_execution_result(project_id_, result.id)
        stored.screenshots = ["visual-diff.png"]
        repo.save_execution_result(project_id_, stored)
        return analyse(project_id_, result, test_case, retrieved_context)

    harness.analysis.analyze = with_concurrent_writer
    harness.run(project_id, run.id)

    saved = repo.get_execution_result(project_id, run.id)
    assert saved.screenshots == ["visual-diff.png"]
    assert saved.analysis_status == AnalysisStatus.DONE


def test_stale_whole_object_save_never_undoes_a_final_analysis(repo):
    project_id = uuid4()
    run = _pending(repo, project_id)
    stale = repo.get_execution_result(project_id, run.id)
    Harness(repo).run(project_id, run.id)

    stale.screenshots = ["later.png"]
    repo.save_execution_result(project_id, stale)

    saved = repo.get_execution_result(project_id, run.id)
    assert saved.analysis_status == AnalysisStatus.DONE
    assert saved.failure_category == PRODUCT_BUG
    assert saved.bug_report_id is not None
    assert saved.screenshots == ["later.png"]


@pytest.fixture
def sqlite_repo(tmp_path, monkeypatch):
    """The PostgreSQL repository on a SQLite file, with only the tables it needs."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import scoped_session, sessionmaker

    import backend.repository.postgres_project_repository as postgres_repository
    from backend.database.db import Base
    from backend.database.db_models import ProjectDB

    engine = create_engine(f"sqlite:///{tmp_path / 'repo.db'}")
    tables = [Base.metadata.tables[name] for name in ("users", "projects", "releases", "executions")]
    saved_indexes = {table.name: set(table.indexes) for table in tables}
    for table in tables:
        table.indexes.clear()
    try:
        Base.metadata.create_all(engine, tables=tables)
    finally:
        for table in tables:
            table.indexes.update(saved_indexes[table.name])
    monkeypatch.setattr(postgres_repository, "db_session", scoped_session(sessionmaker(bind=engine)))
    project_id = uuid4()
    with sessionmaker(bind=engine)() as session:
        session.add(ProjectDB(id=project_id, name="p", description="d"))
        session.commit()
    yield postgres_repository.PostgresProjectRepository(), project_id
    engine.dispose()


def test_postgres_conditional_write_and_final_status_guard(sqlite_repo):
    repo, project_id = sqlite_repo
    run = _pending(repo, project_id)
    stale = repo.get_execution_result(project_id, run.id)
    fields = {
        "failure_category": PRODUCT_BUG, "root_cause_summary": ROOT_CAUSE,
        "analysis_status": AnalysisStatus.DONE, "analyzed_at": datetime.now(timezone.utc),
        "error_message": "not an analysis field",
    }

    assert repo.save_execution_analysis(project_id, run.id, fields) is True
    assert repo.save_execution_analysis(project_id, run.id, fields) is False
    assert repo.save_execution_analysis(uuid4(), run.id, fields) is False

    saved = repo.get_execution_result(project_id, run.id)
    assert (saved.analysis_status, saved.failure_category) == (AnalysisStatus.DONE, PRODUCT_BUG)
    assert saved.error_message == "boom"

    repo.save_execution_result(project_id, stale)
    again = repo.get_execution_result(project_id, run.id)
    assert (again.analysis_status, again.root_cause_summary) == (AnalysisStatus.DONE, ROOT_CAUSE)


# ---------------------------------------------------------------- concurrency and shutdown (AC-11)


def test_never_more_than_the_worker_count_at_once(repo):
    project_id = uuid4()
    runs = [_pending(repo, project_id) for _ in range(6)]
    gate = threading.Event()
    harness = Harness(repo, analysis=FakeAnalysis(gate=gate), workers=2)
    try:
        assert all(harness.queue.enqueue(project_id, run.id) for run in runs)
        assert harness.queue.enqueue(project_id, runs[0].id) is False  # already in flight
        assert _wait_until(lambda: harness.analysis.active == 2)
        time.sleep(0.1)
        assert harness.analysis.active == 2
        gate.set()
        assert _wait_until(lambda: harness.queue.count_in_flight(r.id for r in runs) == 0)
    finally:
        gate.set()
        harness.queue.shutdown()

    assert harness.analysis.peak == 2
    assert sorted(call[0] for call in harness.analysis.calls) == sorted(run.id for run in runs)
    assert len(harness.released.calls) >= len(runs)
    assert all(
        repo.get_execution_result(project_id, run.id).analysis_status == AnalysisStatus.DONE for run in runs
    )


def test_shutdown_returns_at_once_and_cancels_queued_jobs(repo):
    project_id = uuid4()
    runs = [_pending(repo, project_id) for _ in range(3)]
    gate = threading.Event()
    harness = Harness(repo, analysis=FakeAnalysis(gate=gate), workers=1)
    try:
        for run in runs:
            harness.queue.enqueue(project_id, run.id)
        assert _wait_until(lambda: harness.analysis.active == 1)

        started = time.monotonic()
        harness.queue.shutdown()
        assert time.monotonic() - started < 1.0
    finally:
        gate.set()

    time.sleep(0.2)
    assert len(harness.analysis.calls) == 1
    assert harness.queue.count_in_flight(run.id for run in runs) == 0


# ---------------------------------------------------------------- startup sweep (AC-12)


def test_sweep_requeues_young_runs_and_expires_old_ones(repo):
    project_id = uuid4()
    now = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)
    young = _pending(repo, project_id, executed_at=now - timedelta(hours=1))
    old = _pending(repo, project_id, executed_at=now - timedelta(hours=30))
    harness = Harness(repo, clock=lambda: now)
    enqueued = []
    harness.queue.enqueue = lambda project_id_, execution_id: (enqueued.append(execution_id), True)[1]

    assert harness.queue.sweep_pending(repo) == (1, 1)

    assert enqueued == [young.id]
    expired = repo.get_execution_result(project_id, old.id)
    assert expired.analysis_status == AnalysisStatus.FALLBACK
    assert expired.root_cause_summary == INTERRUPTED_ROOT_CAUSE
    assert expired.analyzed_at is not None
    assert harness.comments.calls == []


def test_running_the_sweep_twice_analyses_each_run_once(repo):
    project_id = uuid4()
    run = _pending(repo, project_id)
    harness = Harness(repo)
    try:
        harness.queue.sweep_pending(repo)
        harness.queue.sweep_pending(repo)
        assert _wait_until(
            lambda: repo.get_execution_result(project_id, run.id).analysis_status == AnalysisStatus.DONE
        )
        harness.queue.sweep_pending(repo)
        time.sleep(0.1)
    finally:
        harness.queue.shutdown()

    assert len(harness.analysis.calls) == 1
    assert len(harness.comments.calls) == 1


def test_sweep_on_an_unmigrated_database_logs_once_and_stops(caplog):
    class Unmigrated:
        def get_pending_analysis_executions(self):
            raise RuntimeError("column executions.analysis_status does not exist")

        def rollback(self):
            pass

    harness = Harness(repo=None)
    with caplog.at_level("WARNING"):
        assert harness.queue.sweep_pending(Unmigrated()) == (0, 0)

    assert len([r for r in caplog.records if "sweep skipped" in r.getMessage()]) == 1


def test_start_sweep_runs_on_a_background_thread(repo):
    harness = Harness(repo)
    seen = []
    harness.queue.sweep_pending = lambda repo_=None: seen.append(threading.current_thread().name)

    harness.queue.start_sweep().join(2)

    assert seen == ["failure-analysis-sweep"]


# ---------------------------------------------------------------- Jira comment (AC-7)


def test_comment_text_carries_category_and_confidence_only():
    from backend.services.jira_sync_service import analysis_comment_text

    assert analysis_comment_text(PRODUCT_BUG, 0.873) == (
        "AI failure analysis: Product Bug (confidence 87%). Full analysis in the QA platform."
    )
    assert "confidence n/a" in analysis_comment_text("Flaky Test", None)


class FakeJira:
    def __init__(self, error=None):
        self.error = error
        self.comments = []

    def add_comment(self, issue_key, text):
        if self.error is not None:
            raise self.error
        self.comments.append((issue_key, text))


def _jira_repo(issue_key, result):
    return SimpleNamespace(
        get_scenario=lambda scenario_id: SimpleNamespace(jira_issue_key=issue_key),
        get_execution_result=lambda project_id, execution_id: result,
    )


def test_sync_execution_analysis_posts_one_comment_without_the_root_cause(monkeypatch):
    import backend.services.jira_sync_service as jira_sync

    result = ExecutionResult(
        test_case_id=uuid4(), status=ExecutionStatus.FAILED, failure_category=PRODUCT_BUG,
        root_cause_summary=ROOT_CAUSE, evidence=["POST /api/login -> 500"], confidence=0.9,
        analysis_status=AnalysisStatus.DONE,
    )
    jira = FakeJira()
    monkeypatch.setattr(jira_sync, "get_project_repository", lambda: _jira_repo("SHOP-7", result))
    monkeypatch.setattr(jira_sync, "get_jira_client", lambda: jira)
    monkeypatch.setattr(jira_sync, "log_sync_event", lambda *args, **kwargs: None)

    assert jira_sync.sync_execution_analysis(uuid4(), uuid4(), result.id) is True

    [(issue_key, text)] = jira.comments
    assert issue_key == "SHOP-7"
    assert "Product Bug" in text and "90%" in text
    assert ROOT_CAUSE not in text and "/api/login" not in text


def test_sync_execution_analysis_skips_unlinked_and_survives_jira_errors(monkeypatch):
    import backend.services.jira_sync_service as jira_sync

    result = ExecutionResult(test_case_id=uuid4(), status=ExecutionStatus.FAILED, failure_category=PRODUCT_BUG)
    monkeypatch.setattr(jira_sync, "log_sync_event", lambda *args, **kwargs: None)

    assert jira_sync.sync_execution_analysis(uuid4(), None, result.id) is False

    monkeypatch.setattr(jira_sync, "get_project_repository", lambda: _jira_repo(None, result))
    assert jira_sync.sync_execution_analysis(uuid4(), uuid4(), result.id) is False

    monkeypatch.setattr(jira_sync, "get_project_repository", lambda: _jira_repo("SHOP-7", result))
    monkeypatch.setattr(jira_sync, "get_jira_client", lambda: FakeJira(error=RuntimeError("Jira down")))
    assert jira_sync.sync_execution_analysis(uuid4(), uuid4(), result.id) is False


# ---------------------------------------------------------------- graph run (AC-17)


def test_graph_run_sets_status_and_analyzed_at():
    from backend.agents.execution_analysis_agent import ExecutionAnalysisAgent
    from backend.models.state import WorkflowState
    from backend.tests.conftest import StubLLMService

    service = LogAnalysisService(
        llm_service=SimpleNamespace(structured_generate=_raise_provider_down),
        repo=SimpleNamespace(
            get_execution_results=lambda project_id: [],
            is_execution_deleted=lambda project_id, execution_id: False,
        ),
        vault=SimpleNamespace(get_credentials=lambda project_id: None),
    )
    failed = ExecutionResult(test_case_id=uuid4(), status=ExecutionStatus.FAILED, error_message="boom")
    passed = ExecutionResult(test_case_id=uuid4(), status=ExecutionStatus.PASSED)
    state = WorkflowState(project_id=uuid4(), execution_results=[failed, passed])

    ExecutionAnalysisAgent(llm_service=StubLLMService(), analysis_service=service).run(state)

    assert failed.analysis_status == AnalysisStatus.FALLBACK
    assert failed.analyzed_at is not None
    assert passed.analysis_status is None and passed.analyzed_at is None


# ---------------------------------------------------------------- list route filter (AC-16)


@pytest.fixture
def active_repo(tmp_path):
    import backend.repository.project_repository as repo_module

    previous = repo_module._active_project_repo
    repo_module._active_project_repo = JSONProjectRepository(tmp_path / "store.json")
    yield repo_module._active_project_repo
    repo_module._active_project_repo = previous


def test_list_route_filters_by_batch_inside_the_project(active_repo, sign_in, monkeypatch):
    import backend.dependencies.auth_dependencies as auth_module
    from backend.main import app

    project = active_repo.create_project("Shop", "", framework="playwright", target_url="https://shop.example.test")
    other = active_repo.create_project("Other", "", framework="playwright", target_url="https://other.example.test")
    batch, other_batch = uuid4(), uuid4()
    in_batch = _pending(active_repo, project.id, batch_id=batch)
    _pending(active_repo, project.id)
    _pending(active_repo, other.id, batch_id=other_batch)
    tester = sign_in("Tester", projects=[project.id])
    client = TestClient(app)
    url = f"/api/v1/projects/{project.id}/executions"

    filtered = client.get(url, params={"batch_id": str(batch)}, headers=tester.headers)
    assert filtered.status_code == 200
    assert [row["id"] for row in filtered.json()] == [str(in_batch.id)]
    assert filtered.json()[0]["analysis_status"] == "pending"
    assert "analyzed_at" in filtered.json()[0]

    foreign = client.get(url, params={"batch_id": str(other_batch)}, headers=tester.headers)
    assert foreign.status_code == 200 and foreign.json() == []

    assert client.get(url, params={"batch_id": "not-a-uuid"}, headers=tester.headers).status_code == 422
    # Under pytest a request with no token is let in as a test admin; turn that off.
    monkeypatch.setattr(auth_module, "is_running_tests", lambda: False)
    assert client.get(url, params={"batch_id": str(batch)}).status_code == 401


def test_detail_route_exposes_the_analysis_status(active_repo, sign_in):
    from backend.main import app

    project = active_repo.create_project("Shop", "", framework="playwright", target_url="https://shop.example.test")
    run = _pending(active_repo, project.id)
    tester = sign_in("Tester", projects=[project.id])

    response = TestClient(app).get(f"/api/v1/projects/{project.id}/executions/{run.id}", headers=tester.headers)

    assert response.status_code == 200
    assert response.json()["execution"]["analysis_status"] == "pending"
    assert response.json()["execution"]["analyzed_at"] is None
