"""Spec 0026, task 8: retries, local copies, the space limit, the daily check,
deleting runs, and bug evidence. Storage is a fake. No test reaches Supabase."""
import json
import logging
import os
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest

from backend.config.settings import get_settings
from backend.models.bug_report import BugReport
from backend.models.run_file import (
    KIND_SCREENSHOT, OWNER_ACCESSIBILITY_REPORT, OWNER_EXECUTION, OWNER_VISUAL_BASELINE, OWNER_VISUAL_REPORT,
    RunFileState, RunFileStatus,
)
from backend.services import artifact_manager, run_file_service, run_file_worker
from backend.services.bug_report_service import BugReportService, _read_attachment, _removed_evidence_note
from backend.services.file_storage import ListedObject, LocalFileStorage
from backend.services.project_service import ProjectService
from backend.services.run_file_service import MAX_UPLOAD_ATTEMPTS, UPLOAD_WAITS_SECONDS, RunFileService
from backend.tests.test_run_files import (  # noqa: F401  (fixtures)
    FakeStorage, _capture, _shot, clock, service, shot, storage, world,
)

KB = 1024


class ListingStorage(FakeStorage):
    """The fake, with the time each object was made, for the daily check."""

    def __init__(self, clock):
        super().__init__()
        self.clock = clock
        self.made: dict[str, datetime] = {}

    def upload(self, object_path, source, content_type):
        super().upload(object_path, source, content_type)
        self.made.setdefault(object_path, self.clock())

    def list(self):
        self._check()
        return [ListedObject(path, self.made.get(path, self.clock())) for path in self.objects]


@pytest.fixture(autouse=True)
def no_other_run_files():
    """The table is shared by every test, and space and retries count all of it."""
    from sqlalchemy import delete

    from backend.database.db_models import RunFileDB
    from backend.repository.run_file_repository import RunFileRepository

    RunFileRepository._update(delete(RunFileDB))


@pytest.fixture
def listing(tmp_path, clock):
    from backend.services.file_storage import set_file_storage

    fake = ListingStorage(clock)
    set_file_storage(fake)
    yield RunFileService(storage=fake, root=tmp_path / "run_files", clock=clock)
    set_file_storage(None)


@pytest.fixture
def small_quota(monkeypatch):
    """1 MB, so a few files fill it."""
    monkeypatch.setattr(get_settings().storage, "quota_mb", 1)


def _stored(service, size_kb, *, expires=True, owner_type=OWNER_EXECUTION):
    owner_id = uuid4()
    kind = "visual_baseline" if owner_type == OWNER_VISUAL_BASELINE else KIND_SCREENSHOT
    service.store(uuid4(), owner_type, owner_id, kind, "shot.png", b"x" * size_kb * KB, expires=expires)
    file = service.find(owner_type, owner_id, kind, "shot.png")
    service.upload(file.id)
    return service.repo.get(file.id)


# ---------------------------------------------------------------- retries (AC-11)

def test_a_failed_upload_waits_longer_each_time_then_fails(service, shot, storage):
    _, file = _capture(service, shot)
    storage.is_down = True
    waits = [service.upload(file.id) for _ in range(MAX_UPLOAD_ATTEMPTS)]
    assert waits == [*UPLOAD_WAITS_SECONDS, None]
    assert UPLOAD_WAITS_SECONDS == (60, 300, 900, 3600)
    after = service.repo.get(file.id)
    assert (after.status, after.attempts) == (RunFileStatus.FAILED, 5)
    assert service.local_copy(after), "served locally until it is stored"
    assert service.upload(file.id) is None, "a failed file waits for the hourly check"


def test_the_hourly_check_tries_a_failed_file_again(service, shot, storage):
    _, file = _capture(service, shot)
    storage.is_down = True
    for _ in range(MAX_UPLOAD_ATTEMPTS):
        service.upload(file.id)
    storage.is_down = False
    assert service.retry_uploads() == [file.id]
    service.upload(file.id)
    assert service.repo.get(file.id).status == RunFileStatus.STORED
    assert service.retry_uploads() == []


def test_a_restart_queues_every_file_not_yet_stored(service, shot, storage):
    """Storage was down during the run: the files are stored after a restart."""
    _, pending = _capture(service, shot)
    _, failed = _capture(service, shot, "step-02.png")
    storage.is_down = True
    for _ in range(MAX_UPLOAD_ATTEMPTS):
        service.upload(failed.id)
    storage.is_down = False

    worker = run_file_worker.RunFileWorker(service_factory=lambda: service)
    worker.start()
    for _ in range(100):
        if {service.repo.get(f.id).status for f in (pending, failed)} == {RunFileStatus.STORED}:
            break
        time.sleep(0.05)
    worker.shutdown()
    assert service.repo.get(pending.id).status == RunFileStatus.STORED
    assert service.repo.get(failed.id).status == RunFileStatus.STORED


def test_the_worker_tries_again_after_the_wait(service, shot, storage, monkeypatch):
    _, file = _capture(service, shot)
    storage.is_down = True
    waits = []
    worker = run_file_worker.RunFileWorker(service_factory=lambda: service)
    monkeypatch.setattr(worker, "_retry_later", lambda file_id, seconds: waits.append((file_id, seconds)))
    worker._upload(file.id)
    assert waits == [(file.id, 60)]
    worker.shutdown()


def test_an_upload_that_crashes_is_tried_again_by_the_hourly_check(service, shot, storage, monkeypatch):
    """Regression: an error upload() did not expect (a lost database, say) left
    the file `pending` with no wait set, and only a restart queued it again."""
    from sqlalchemy.exc import OperationalError

    _, file = _capture(service, shot)
    worker = run_file_worker.RunFileWorker(service_factory=lambda: service)
    run_file_worker.set_run_file_worker(worker)
    real_mark_stored = service.repo.mark_stored

    def database_lost(file_id):
        raise OperationalError("UPDATE run_files", {}, Exception("server closed the connection"))

    monkeypatch.setattr(service.repo, "mark_stored", database_lost)
    try:
        worker._upload(file.id)
    except OperationalError:
        pass
    assert service.repo.get(file.id).status == RunFileStatus.PENDING

    monkeypatch.setattr(service.repo, "mark_stored", real_mark_stored)
    run_file_worker.run_cleanup(service, daily=False)
    for _ in range(100):
        if service.repo.get(file.id).status == RunFileStatus.STORED:
            break
        time.sleep(0.05)
    worker.shutdown()
    run_file_worker.set_run_file_worker(None)
    assert service.repo.get(file.id).status == RunFileStatus.STORED


def test_the_hourly_check_leaves_a_file_that_waits_for_its_next_attempt(service, shot, storage, monkeypatch):
    """A file with a wait already set is not uploaded a second time in between."""
    _, file = _capture(service, shot)
    storage.is_down = True
    worker = run_file_worker.RunFileWorker(service_factory=lambda: service)
    run_file_worker.set_run_file_worker(worker)
    monkeypatch.setattr(run_file_worker.threading.Timer, "start", lambda self: None)  # the wait never ends
    worker.enqueue(file.id)
    for _ in range(100):
        if service.repo.get(file.id).attempts == 1 and worker._timers:
            break
        time.sleep(0.05)
    assert worker._timers, "the first attempt failed and set a wait"
    uploads = []
    monkeypatch.setattr(worker, "_submit", lambda job, *args: uploads.append(args))

    run_file_worker.run_cleanup(service, daily=False)
    worker.shutdown()
    run_file_worker.set_run_file_worker(None)
    assert uploads == []
    assert service.repo.get(file.id).attempts == 1


class _BlockingUploads:
    """A service whose uploads wait for `release`, and count each call."""

    def __init__(self):
        import threading

        self.calls: list = []
        self.release = threading.Event()

    def upload(self, file_id):
        self.calls.append(file_id)
        self.release.wait(5)
        return None


def _wait_for(condition):
    for _ in range(100):
        if condition():
            return True
        time.sleep(0.05)
    return False


def test_a_file_queued_twice_is_uploaded_once():
    """covers: AC-11. Capture and the hourly check can both queue a file."""
    uploads = _BlockingUploads()
    worker = run_file_worker.RunFileWorker(service_factory=lambda: uploads)
    file_id = uuid4()

    worker.enqueue(file_id)
    worker.enqueue(file_id)
    assert _wait_for(lambda: uploads.calls)
    uploads.release.set()
    time.sleep(0.2)
    worker.shutdown()
    assert uploads.calls == [file_id]


def test_a_file_can_be_queued_again_once_its_upload_ended():
    """covers: AC-11. The tracking ends with the job, so a later check can queue it."""
    uploads = _BlockingUploads()
    uploads.release.set()
    worker = run_file_worker.RunFileWorker(service_factory=lambda: uploads)
    file_id = uuid4()

    worker.enqueue(file_id)
    assert _wait_for(lambda: len(uploads.calls) == 1 and not worker._tracked)
    worker.enqueue(file_id)
    assert _wait_for(lambda: len(uploads.calls) == 2)
    worker.shutdown()


def test_after_a_shutdown_the_same_file_can_be_queued_again():
    """covers: AC-11. A job cut off by shutdown must not keep its file tracked."""
    uploads = _BlockingUploads()
    worker = run_file_worker.RunFileWorker(service_factory=lambda: uploads)
    file_id = uuid4()
    worker.enqueue(file_id)
    assert _wait_for(lambda: uploads.calls)

    worker.shutdown()
    uploads.release.set()
    worker.enqueue(file_id)
    assert _wait_for(lambda: len(uploads.calls) == 2)
    worker.shutdown()


def test_when_the_wait_ends_the_file_is_uploaded_again(service, shot, storage, monkeypatch):
    """covers: AC-11. The second attempt runs on its own, with no new enqueue."""
    from backend.services.file_storage import StorageUnavailable

    class NoWait:
        def __init__(self, seconds, fire):
            self.fire = fire
            self.daemon = True

        def start(self):
            self.fire()

        def cancel(self):
            pass

    monkeypatch.setattr(run_file_worker.threading, "Timer", NoWait)
    real_upload = storage.upload
    attempts = []

    def down_once(*args):
        attempts.append(1)
        if len(attempts) == 1:
            raise StorageUnavailable("HTTP 500")
        real_upload(*args)

    monkeypatch.setattr(storage, "upload", down_once)
    _, file = _capture(service, shot)
    worker = run_file_worker.RunFileWorker(service_factory=lambda: service)

    worker.enqueue(file.id)
    assert _wait_for(lambda: service.repo.get(file.id).status == RunFileStatus.STORED)
    worker.shutdown()
    assert len(attempts) == 2
    assert service.repo.get(file.id).attempts == 2, "one failed attempt, then the one that stored it"


# ---------------------------------------------------------------- local copies (AC-12)

def test_a_stored_files_local_copy_goes_after_a_day(service, shot, clock):
    _, stored = _capture(service, shot)
    _, waiting = _capture(service, shot, "step-02.png")
    service.upload(stored.id)
    clock.now += timedelta(hours=23)
    assert service.remove_local_copies() == 0
    clock.now += timedelta(hours=2)
    assert service.remove_local_copies() == 1
    assert service.local_copy(stored) is None
    assert service.local_copy(waiting), "a file not yet stored keeps its only copy"


def test_local_storage_keeps_its_copies(tmp_path, shot, clock):
    """With the local provider the local copy is the stored file."""
    root = tmp_path / "run_files"
    service = RunFileService(storage=LocalFileStorage(root), root=root, clock=clock)
    _, file = _capture(service, shot)
    service.upload(file.id)
    clock.now += timedelta(days=2)
    assert service.remove_local_copies() == 0
    assert service.local_copy(file).read_bytes() == b"first"


@pytest.fixture
def run_folders(tmp_path, monkeypatch):
    import backend.services.playwright_runner as runner

    artifacts, public = tmp_path / "artifacts", tmp_path / "public"
    monkeypatch.setattr(runner, "ARTIFACTS_ROOT", artifacts)
    monkeypatch.setattr(artifact_manager, "PUBLIC_ARTIFACTS_ROOT", public)
    old = time.time() - 2 * 24 * 3600

    def folder(root, name, *, age=old):
        path = root / name
        path.mkdir(parents=True)
        (path / "file.png").write_bytes(b"x")
        for item in (path / "file.png", path):
            os.utime(item, (age, age))
        return path

    return SimpleNamespace(artifacts=artifacts, public=public, folder=folder)


def test_old_run_folders_go_and_the_kept_ones_stay(run_folders):
    gone = [run_folders.folder(run_folders.artifacts, "case-1"), run_folders.folder(run_folders.public, "run-1")]
    kept = [run_folders.folder(run_folders.artifacts, name) for name in ("visual", "sessions", ".validation")]
    kept.append(run_folders.folder(run_folders.public, "default"))
    kept.append(run_folders.folder(run_folders.public, "run-in-progress"))
    kept.append(run_folders.folder(run_folders.artifacts, "case-running-now", age=time.time()))
    (run_folders.public / "active_executions.json").write_text('["run-in-progress"]', encoding="utf-8")

    cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
    assert artifact_manager.remove_old_run_folders(cutoff) == 2
    assert [path.exists() for path in gone] == [False, False]
    assert all(path.exists() for path in kept)


def test_finished_workspace_runs_in_the_active_list_still_go(run_folders):
    """The workspace keeps its last 50 runs in active_executions.json, finished
    ones too. Only a run that has not finished keeps its folder."""
    statuses = {
        "run-done": "completed", "run-failed": "failed", "run-stopped": "stopped",
        "run-queued": "queued", "run-running": "running", "run-paused": "paused",
    }
    folders = {name: run_folders.folder(run_folders.public, name) for name in statuses}
    active = {name: {"id": name, "metadata": {"status": status}} for name, status in statuses.items()}
    (run_folders.public / "active_executions.json").write_text(json.dumps(active), encoding="utf-8")

    cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
    assert artifact_manager.remove_old_run_folders(cutoff) == 3
    assert {name for name, path in folders.items() if path.exists()} == {"run-queued", "run-running", "run-paused"}


@pytest.mark.parametrize("entry", [{}, {"metadata": {}}, {"metadata": "broken"}, "broken", None])
def test_a_workspace_run_with_no_readable_status_keeps_its_folder(run_folders, entry):
    """covers: AC-12. When the status can't be read, the run counts as in progress."""
    folder = run_folders.folder(run_folders.public, "run-unknown")
    (run_folders.public / "active_executions.json").write_text(json.dumps({"run-unknown": entry}), encoding="utf-8")

    assert artifact_manager.remove_old_run_folders(datetime.now(timezone.utc)) == 0
    assert folder.exists()


def test_a_finished_workspace_run_younger_than_the_cutoff_stays(run_folders):
    """covers: AC-12. A finished run loses only its protection, not its 24 hours."""
    folder = run_folders.folder(run_folders.public, "run-just-done", age=time.time())
    active = {"run-just-done": {"metadata": {"status": "completed"}}}
    (run_folders.public / "active_executions.json").write_text(json.dumps(active), encoding="utf-8")

    assert artifact_manager.remove_old_run_folders(datetime.now(timezone.utc) - timedelta(hours=24)) == 0
    assert folder.exists()


def test_the_orphan_sweep_still_keeps_every_listed_workspace_run(run_folders):
    """The orphan sweep has no age. A finished workspace run may not have its
    execution record yet, so it stays until the 24 hour cleanup takes it."""
    folder = run_folders.folder(run_folders.public, "run-done")
    active = {"run-done": {"metadata": {"status": "completed"}}}
    (run_folders.public / "active_executions.json").write_text(json.dumps(active), encoding="utf-8")

    artifact_manager.remove_orphaned_run_folders(set(), set())
    assert folder.exists()


def test_no_run_folder_goes_when_the_active_list_cant_be_read(run_folders):
    old = run_folders.folder(run_folders.artifacts, "case-1")
    run_folders.public.mkdir(exist_ok=True)
    (run_folders.public / "active_executions.json").write_text("not json", encoding="utf-8")
    assert artifact_manager.remove_old_run_folders(datetime.now(timezone.utc)) == 0
    assert old.exists()


# ---------------------------------------------------------------- space limit (AC-15)

def test_files_go_oldest_first_when_use_passes_the_limit(service, storage, clock, small_quota, caplog):
    first = _stored(service, 300)
    clock.now += timedelta(minutes=1)
    second = _stored(service, 300)
    clock.now += timedelta(minutes=1)
    third = _stored(service, 300)
    with caplog.at_level(logging.WARNING):
        assert service.free_space() == 0, "88 percent warns only"
    assert "88% of the storage quota" in caplog.text

    clock.now += timedelta(minutes=1)
    fourth = _stored(service, 300)  # would reach 117 percent: room is made first
    assert service.repo.get(fourth.id).status == RunFileStatus.STORED
    removed = service.repo.get(first.id)
    assert service.state(removed) == RunFileState.REMOVED_SPACE
    assert first.object_path not in storage.objects
    assert service.local_copy(removed) is None
    assert {service.state(service.repo.get(f.id)) for f in (second, third)} == {RunFileState.AVAILABLE}
    # Room was made down to 80 percent before the upload, so use stays under 90 percent.
    assert service.repo.stored_bytes() == 900 * KB <= 1024 * KB * 90 // 100


def test_the_hourly_check_frees_space_above_90_percent(service, clock, small_quota):
    files = []
    for _ in range(4):
        files.append(_stored(service, 240))
        clock.now += timedelta(minutes=1)
    # 960 KB is 94 percent: the oldest go until use is at or below 80 percent.
    assert service.free_space() == 1
    assert service.state(service.repo.get(files[0].id)) == RunFileState.REMOVED_SPACE


def test_active_baselines_are_never_deleted_for_space(service, clock, small_quota):
    baseline = _stored(service, 960, expires=False, owner_type=OWNER_VISUAL_BASELINE)
    clock.now += timedelta(minutes=1)
    service.store(uuid4(), OWNER_EXECUTION, owner := uuid4(), KIND_SCREENSHOT, "new.png", b"x" * 10 * KB)
    new = service.find(OWNER_EXECUTION, owner, KIND_SCREENSHOT, "new.png")
    service.upload(new.id)
    assert service.repo.get(baseline.id).status == RunFileStatus.STORED
    assert service.repo.get(new.id).status == RunFileStatus.SKIPPED, "baselines alone hold the quota"
    assert service.state(service.repo.get(new.id)) == RunFileState.AVAILABLE, "served locally until it expires"


def test_a_baseline_skipped_for_space_is_tried_again(service, clock, small_quota, monkeypatch):
    service.store(uuid4(), OWNER_VISUAL_BASELINE, owner := uuid4(), "visual_baseline", "b.png", b"x" * 10 * KB, expires=False)
    baseline = service.find(OWNER_VISUAL_BASELINE, owner, "visual_baseline", "b.png")
    service.repo.mark_skipped(baseline.id)
    assert service.retry_uploads() == [baseline.id]
    service.upload(baseline.id)
    assert service.repo.get(baseline.id).status == RunFileStatus.STORED


# ---------------------------------------------------------------- daily check

def test_the_daily_check_deletes_objects_without_a_row(listing, storage, shot, clock):
    _, file = _capture(listing, shot)
    listing.upload(file.id)
    listing.storage.objects["p/orphan.png"] = b"old"
    listing.storage.made["p/orphan.png"] = clock() - timedelta(hours=25)
    listing.storage.objects["p/just-made.png"] = b"new"
    listing.storage.made["p/just-made.png"] = clock()
    clock.now += timedelta(hours=26)
    listing.storage.made["p/just-made.png"] = clock() - timedelta(hours=1)

    listing.remove_orphans()
    assert set(listing.storage.objects) == {file.object_path, "p/just-made.png"}


def test_the_daily_check_deletes_rows_whose_run_is_gone(listing, shot, clock, monkeypatch):
    kept_run, kept = _capture(listing, shot)
    _, gone = _capture(listing, shot, "step-02.png")
    clock.now += timedelta(days=8)
    listing.expire_due()
    monkeypatch.setattr(run_file_service, "_owner_exists", lambda file: file.owner_id == kept_run)
    listing.remove_orphans()
    assert listing.repo.get(kept.id).status == RunFileStatus.EXPIRED, "kept as long as its run exists"
    assert listing.repo.get(gone.id) is None


def test_an_owner_that_cant_be_read_keeps_its_rows(monkeypatch, shot, service):
    import backend.repository.project_repository as repo_module

    def broken():
        raise RuntimeError("database down")

    monkeypatch.setattr(repo_module, "get_project_repository", broken)
    _, file = _capture(service, shot)
    assert run_file_service._owner_exists(file) is True


def test_the_hourly_check_runs_every_step_even_after_one_fails(service, monkeypatch):
    calls = []
    for name in ("expire_due", "free_space", "remove_local_copies", "remove_old_run_folders", "remove_orphans"):
        def step(name=name):
            calls.append(name)
            if name == "free_space":
                raise RuntimeError("boom")
            return 0
        monkeypatch.setattr(service, name, step)
    monkeypatch.setattr(service, "retry_uploads", lambda **kwargs: calls.append("retry") or [])

    failed = run_file_worker.run_cleanup(service, daily=True)
    assert calls == ["expire_due", "free_space", "retry", "remove_local_copies", "remove_old_run_folders", "remove_orphans"]
    assert failed == ["free space"]
    assert run_file_worker.last_cleanup()[1] == "Failed: free space"

    calls.clear()
    monkeypatch.setattr(service, "free_space", lambda: 0)
    run_file_worker.run_cleanup(service, daily=False)
    assert "remove_orphans" not in calls, "the daily step runs once a day"
    assert run_file_worker.last_cleanup()[1] is None


def test_supabase_lists_each_project_folder():
    import json

    from backend.tests.test_run_files import _supabase

    asked = []

    def handler(request):
        body = json.loads(request.content)
        asked.append((request.url.path, body["prefix"]))
        if body["prefix"] == "":
            return httpx.Response(200, json=[{"name": "p1", "id": None}])
        return httpx.Response(200, json=[{"name": "a.png", "id": "x", "created_at": "2026-12-01T10:00:00Z"}])

    listed = _supabase(handler).list()
    assert listed == [ListedObject("p1/a.png", datetime(2026, 12, 1, 10, tzinfo=timezone.utc))]
    assert asked == [("/storage/v1/object/list/run-files", ""), ("/storage/v1/object/list/run-files", "p1/")]


# ---------------------------------------------------------------- deleting runs (AC-18)

def test_a_deleted_run_is_refused_at_once(world):
    """Before any hourly check, its screenshot address answers 410."""
    assert world.client.get(world.addresses[0]).status_code == 200
    assert ProjectService().delete_execution(world.run.id)
    for address in world.addresses:
        assert world.client.get(address).status_code == 410, address


def test_deleting_a_run_expires_its_visual_and_accessibility_files(service, shot, monkeypatch):
    import backend.repository.accessibility_repository as a11y_module
    import backend.repository.visual_repository as visual_module

    run_id, visual_id, a11y_id = uuid4(), uuid4(), uuid4()
    for owner_type, owner_id in ((OWNER_EXECUTION, run_id), (OWNER_VISUAL_REPORT, visual_id), (OWNER_ACCESSIBILITY_REPORT, a11y_id)):
        service.capture(uuid4(), owner_id, [_shot(shot)], owner_type)
    monkeypatch.setattr(visual_module, "get_visual_repository", lambda: SimpleNamespace(
        get_by_execution=lambda execution_id: SimpleNamespace(id=visual_id) if execution_id == run_id else None))
    monkeypatch.setattr(a11y_module, "get_accessibility_repository", lambda: SimpleNamespace(
        get_by_execution=lambda execution_id: SimpleNamespace(id=a11y_id) if execution_id == run_id else None))

    service.expire_run(run_id)
    for owner_type, owner_id in ((OWNER_EXECUTION, run_id), (OWNER_VISUAL_REPORT, visual_id), (OWNER_ACCESSIBILITY_REPORT, a11y_id)):
        file = service.find(owner_type, owner_id, KIND_SCREENSHOT, "step-01.png")
        assert service.state(file) != RunFileState.AVAILABLE, owner_type


def test_deleting_failed_runs_expires_only_their_files(monkeypatch):
    from backend.models.execution_result import ExecutionResult, ExecutionStatus

    failed = ExecutionResult(test_case_id=uuid4(), status=ExecutionStatus.FAILED)
    passed = ExecutionResult(test_case_id=uuid4(), status=ExecutionStatus.PASSED)
    expired = []
    monkeypatch.setattr(RunFileService, "expire_run", lambda self, execution_id: expired.append(execution_id))
    repo = SimpleNamespace(get_execution_results=lambda project_id: [failed, passed],
                           delete_failed_executions=lambda project_id, deleted_by: 1)
    monkeypatch.setattr(ProjectService, "repo", property(lambda self: repo))
    assert ProjectService().delete_failed_executions(uuid4()) == 1
    assert expired == [failed.id]


def test_runs_the_chat_assistant_deletes_lose_their_files(monkeypatch):
    """Regression: the chat delete cards called the repository directly and
    skipped the expiry, so the files stayed reachable for 7 days."""
    from backend.services.chat_actions import ChatActionExecutor

    one, two, three = uuid4(), uuid4(), uuid4()
    expired = []
    monkeypatch.setattr(RunFileService, "expire_run", lambda self, execution_id: expired.append(execution_id))
    repo = SimpleNamespace(delete_execution=lambda execution_id, deleted_by: execution_id != three)
    executor = ChatActionExecutor(project_repository=repo)

    executor._run_delete_execution(None, {"params": {"execution_id": str(one)}}, uuid4())
    executor._run_delete_failed_executions(None, {"params": {"execution_ids": [str(two), str(three)]}}, uuid4())
    assert expired == [one, two], "a run the repository did not delete keeps its files"


def test_projects_the_demo_reset_removes_lose_their_files(monkeypatch):
    """Regression: the reset deleted projects in the repository only, so their
    files, active baselines included, were never removed (AC-18)."""
    kept, removed = SimpleNamespace(id=uuid4()), SimpleNamespace(id=uuid4())
    projects = [kept, removed]
    expired = []
    monkeypatch.setattr(RunFileService, "expire_project", lambda self, project_id: expired.append(project_id))
    repo = SimpleNamespace(list_projects=lambda: list(projects), reset_demo_data=lambda: projects.remove(removed))
    monkeypatch.setattr(ProjectService, "repo", property(lambda self: repo))

    ProjectService().reset_demo_data()
    assert expired == [removed.id]


def test_a_chat_delete_of_a_run_already_gone_expires_nothing(monkeypatch):
    """covers: AC-18. The card fails, and no other run's files are touched."""
    from backend.services.chat_actions import ActionInvalid, ChatActionExecutor

    expired = []
    monkeypatch.setattr(RunFileService, "expire_run", lambda self, execution_id: expired.append(execution_id))
    executor = ChatActionExecutor(project_repository=SimpleNamespace(delete_execution=lambda execution_id, deleted_by: False))

    with pytest.raises(ActionInvalid):
        executor._run_delete_execution(None, {"params": {"execution_id": str(uuid4())}}, uuid4())
    assert expired == []


def test_a_chat_delete_still_succeeds_when_the_files_cant_be_expired(monkeypatch):
    """covers: AC-18. The runs are already deleted, so an expiry error is logged, never raised."""
    from backend.services.chat_actions import ChatActionExecutor

    def broken(self, execution_id):
        raise RuntimeError("database lost")

    monkeypatch.setattr(RunFileService, "expire_run", broken)
    executor = ChatActionExecutor(project_repository=SimpleNamespace(delete_execution=lambda execution_id, deleted_by: True))

    result = executor._run_delete_failed_executions(None, {"params": {"execution_ids": [str(uuid4()), str(uuid4())]}}, uuid4())
    assert result["summary"] == "Deleted 2 executions"


def test_the_demo_reset_expires_every_removed_project_even_after_one_fails(monkeypatch):
    """covers: AC-18. One expiry error must not keep the other projects' files."""
    projects = [SimpleNamespace(id=uuid4()) for _ in range(3)]
    gone = list(projects[:2])
    expired = []

    def expire(self, project_id):
        expired.append(project_id)
        if project_id == gone[0].id:
            raise RuntimeError("database lost")

    monkeypatch.setattr(RunFileService, "expire_project", expire)
    repo = SimpleNamespace(
        list_projects=lambda: list(projects),
        reset_demo_data=lambda: [projects.remove(project) for project in gone],
    )
    monkeypatch.setattr(ProjectService, "repo", property(lambda self: repo))

    ProjectService().reset_demo_data()
    assert set(expired) == {project.id for project in gone}


def test_a_demo_reset_that_removes_nothing_expires_nothing(monkeypatch):
    """covers: AC-18"""
    projects = [SimpleNamespace(id=uuid4())]
    expired = []
    monkeypatch.setattr(RunFileService, "expire_project", lambda self, project_id: expired.append(project_id))
    repo = SimpleNamespace(list_projects=lambda: list(projects), reset_demo_data=lambda: None)
    monkeypatch.setattr(ProjectService, "repo", property(lambda self: repo))

    ProjectService().reset_demo_data()
    assert expired == []


# ---------------------------------------------------------------- bug evidence (AC-16)

def test_a_bug_draft_names_its_evidence_by_run_file(world):
    from backend.services.bug_report_service import _execution_attachments

    world.run.screenshot_path = "C:/old/run/failure-screenshot.png"
    assert _execution_attachments(world.run) == [f"run_file:{world.file.id}"]
    assert _read_attachment(f"run_file:{world.file.id}") == ("failure-screenshot.png", b"first")


def test_a_bug_approved_after_its_evidence_expired_is_still_filed(world):
    report = BugReport(project_id=uuid4(), execution_id=world.run.id, title="t", attachments=[f"run_file:{world.file.id}"])
    assert _removed_evidence_note(report) is None
    world.service.expire_now(world.file)
    assert _read_attachment(report.attachments[0]) is None
    note = _removed_evidence_note(report)
    assert note == "Evidence was removed after 7 days."
    assert note in BugReportService._description(report, None, note)


def test_an_old_draft_with_a_plain_path_still_attaches(tmp_path):
    path = tmp_path / "trace.zip"
    path.write_bytes(b"zip")
    assert _read_attachment(str(path)) == ("trace.zip", b"zip")
    old_draft = BugReport(project_id=uuid4(), execution_id=uuid4(), title="t", attachments=[str(path)])
    assert _removed_evidence_note(old_draft) is None


# ---------------------------------------------------------------- the storage card (AC-19)

def test_storage_usage_counts_stored_waiting_and_failing_files(service, shot, storage):
    _stored(service, 3)
    _capture(service, shot)
    _, failing = _capture(service, shot, "step-02.png")
    storage.is_down = True
    for _ in range(MAX_UPLOAD_ATTEMPTS):
        service.upload(failing.id)
    usage = service.storage_usage()
    assert usage["used_bytes"] == 3 * KB, "only stored files use space"
    assert usage["quota_bytes"] == get_settings().storage.quota_mb * KB * KB
    assert (usage["pending"], usage["failed"]) == (1, 1)


def test_storage_usage_is_all_zero_with_no_files(service):
    """covers: AC-19. A fresh install shows an empty bar, not an error."""
    usage = service.storage_usage()
    assert (usage["used_bytes"], usage["pending"], usage["failed"]) == (0, 0, 0)
    assert usage["quota_bytes"] > 0


def test_count_by_status_adds_up_every_status_it_is_given(service, shot, storage):
    _stored(service, 1)
    _capture(service, shot)
    assert service.repo.count_by_status(RunFileStatus.PENDING, RunFileStatus.STORED) == 2
    assert service.repo.count_by_status(RunFileStatus.FAILED) == 0


def test_the_storage_route_shows_the_space_used_and_no_address_or_key(sign_in, service, monkeypatch):
    """covers: AC-19. The numbers come from the run files, and nothing secret goes out."""
    from fastapi.testclient import TestClient

    from backend.main import app

    _stored(service, 2)
    answer = TestClient(app).get("/api/v1/settings/storage", headers=sign_in("Admin").headers).json()
    assert answer["used_bytes"] == 2 * KB
    assert answer["quota_bytes"] == service.quota_bytes
    assert not any(isinstance(value, str) and "://" in value for value in answer.values()), "no address in the answer"
    assert not any("key" in name or "url" in name for name in answer), "no address or key field"


def test_the_storage_route_shows_the_last_cleanup(sign_in, service, monkeypatch):
    from fastapi.testclient import TestClient

    from backend.main import app

    client = TestClient(app)
    monkeypatch.setitem(run_file_worker._last_cleanup, "at", None)
    monkeypatch.setitem(run_file_worker._last_cleanup, "error", None)
    before = client.get("/api/v1/settings/storage", headers=sign_in("Admin").headers).json()
    assert (before["last_cleanup_at"], before["last_cleanup_error"]) == (None, None)

    monkeypatch.setattr(service, "expire_due", lambda: (_ for _ in ()).throw(RuntimeError("down")))
    for step in ("free_space", "remove_local_copies", "remove_old_run_folders"):
        monkeypatch.setattr(service, step, lambda: 0)
    monkeypatch.setattr(service, "retry_uploads", lambda **kwargs: [])
    run_file_worker.run_cleanup(service, daily=False)
    after = client.get("/api/v1/settings/storage", headers=sign_in("Superadmin").headers).json()
    assert after["last_cleanup_at"] and after["last_cleanup_error"] == "Failed: expire"
