"""Spec 0026, task 5: run screenshots from capture to removal. Storage is a fake
or a mock HTTP transport. No test reaches Supabase."""
import json
import logging
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.models.run_file import RunFileState, RunFileStatus
from backend.repository.run_file_repository import RunFileRepository
from backend.services import file_storage
from backend.services.file_storage import (
    LocalFileStorage, StorageObjectMissing, StorageUnavailable, StoredObject, SupabaseFileStorage, get_file_storage,
    set_file_storage,
)
from backend.services.run_file_service import RunFileService, run_screenshot_sources

SECRET = "sb_secret_never_show_this"


class FakeStorage:
    def __init__(self):
        self.objects: dict[str, bytes] = {}
        self.is_down = False
        self.on_upload = None

    def _check(self):
        if self.is_down:
            raise StorageUnavailable("HTTP 500")

    def prepare(self):
        self._check()

    def upload(self, object_path, source, content_type):
        self._check()
        self.objects[object_path] = source.read_bytes()

    def open(self, object_path, byte_range=None):
        self._check()
        if object_path not in self.objects:
            raise StorageObjectMissing(object_path)
        content = self.objects[object_path]
        if byte_range == "bytes=1-2":
            return StoredObject(206, {"content-range": f"bytes 1-2/{len(content)}"}, iter([content[1:3]]))
        return StoredObject(200, {}, iter([content]))

    def delete(self, object_paths):
        self._check()
        for object_path in object_paths:
            self.objects.pop(object_path, None)


class Clock:
    def __init__(self):
        self.now = datetime.now(timezone.utc)

    def __call__(self):
        return self.now


@pytest.fixture
def storage():
    fake = FakeStorage()
    set_file_storage(fake)
    yield fake
    set_file_storage(None)


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def service(tmp_path, storage, clock):
    return RunFileService(storage=storage, root=tmp_path / "run_files", clock=clock)


@pytest.fixture
def shot(tmp_path):
    path = tmp_path / "step-01.png"
    path.write_bytes(b"first")
    return path


def _capture(service, shot, name="step-01.png"):
    """One screenshot of a new run, and its row."""
    execution_id = uuid4()
    assert service.capture_screenshots(uuid4(), execution_id, [(shot, name)]) == [name]
    return execution_id, service.find_screenshot(execution_id, name)


# ---------------------------------------------------------------- capture

def test_two_runs_of_one_test_case_keep_their_own_files(service, shot):
    """AC-9: the runner writes both runs to the same folder."""
    _, first = _capture(service, shot)
    shot.write_bytes(b"second run")
    _, second = _capture(service, shot)
    assert service.local_copy(first).read_bytes() == b"first"
    assert service.local_copy(second).read_bytes() == b"second run"


def test_a_captured_file_expires_after_the_retention_days(service, shot, clock):
    _, file = _capture(service, shot)
    assert file.status == RunFileStatus.PENDING
    assert file.expires_at - file.created_at == timedelta(days=7)
    assert file.content_type == "image/png"
    assert file.object_path == f"{file.project_id}/{file.id}.png"


def test_capture_never_raises_and_skips_what_is_missing(service, shot, tmp_path, monkeypatch):
    """AC-8: a copy problem must not change the run's result."""
    sources = [(tmp_path / "gone.png", "gone.png"), (shot, "step-01.png"), (shot, "odd.exe")]
    assert service.capture_screenshots(uuid4(), uuid4(), sources) == ["step-01.png"]

    def broken(*args, **kwargs):
        raise RuntimeError("database is down")

    monkeypatch.setattr(service.repo, "find", broken)
    assert service.capture_screenshots(uuid4(), uuid4(), sources) == []


def test_capturing_again_replaces_the_content_and_keeps_the_dates(service, shot, clock):
    execution_id, file = _capture(service, shot)
    service.upload(file.id)
    clock.now += timedelta(days=1)
    shot.write_bytes(b"newer content")
    service.capture_screenshots(file.project_id, execution_id, [(shot, "step-01.png")])

    again = service.find_screenshot(execution_id, "step-01.png")
    assert (again.id, again.created_at, again.expires_at) == (file.id, file.created_at, file.expires_at)
    assert (again.status, again.size_bytes) == (RunFileStatus.PENDING, len(b"newer content"))
    assert service.local_copy(again).read_bytes() == b"newer content"


def test_an_expired_file_is_never_captured_again(service, shot, clock):
    execution_id, file = _capture(service, shot)
    clock.now += timedelta(days=8)
    assert service.capture_screenshots(file.project_id, execution_id, [(shot, "step-01.png")]) == []


def test_a_file_over_the_size_limit_is_kept_locally_and_never_uploaded(service, shot, storage, monkeypatch):
    from backend.config.settings import get_settings

    monkeypatch.setattr(get_settings().storage, "max_file_mb", 0)
    _, file = _capture(service, shot)
    service.upload(file.id)
    assert service.repo.get(file.id).status == RunFileStatus.SKIPPED
    assert storage.objects == {}
    assert service.local_copy(file)


def test_relink_moves_the_files_to_the_callers_execution(service, shot):
    old_id, file = _capture(service, shot)
    new_id = uuid4()
    service.relink(old_id, new_id)
    assert service.find_screenshot(new_id, "step-01.png").id == file.id
    assert service.list_for_run(old_id) == []


def test_a_saved_path_finds_its_file(service, shot):
    """Backend runs save the runner's own path. Workspace runs save their own name."""
    execution_id = uuid4()
    service.capture_screenshots(uuid4(), execution_id, run_screenshot_sources([str(shot)], str(shot)))
    find = service.find_saved_screenshot
    assert find(execution_id, r"C:\runs\case\test-failed-1.png").file_name == "failure-screenshot.png"
    assert find(execution_id, "/runs/case/step-01.png").file_name == "step-01.png"
    assert find(execution_id, None) is None


# ---------------------------------------------------------------- upload

def test_upload_stores_the_file(service, shot, storage):
    _, file = _capture(service, shot)
    service.upload(file.id)
    assert service.repo.get(file.id).status == RunFileStatus.STORED
    assert storage.objects == {file.object_path: b"first"}


def test_a_failed_upload_keeps_the_local_copy(service, shot, storage):
    _, file = _capture(service, shot)
    storage.is_down = True
    service.upload(file.id)
    after = service.repo.get(file.id)
    assert (after.status, after.attempts, after.last_error) == (RunFileStatus.PENDING, 1, "HTTP 500")
    assert service.local_copy(after)


def test_the_result_is_saved_before_its_files_are_queued(tmp_path, monkeypatch, offline_public_artifacts):
    """AC-8, on the workspace path. Live preview frames are never kept (AC-7)."""
    import backend.repository.project_repository as repo_module
    from backend.services import run_file_worker
    from backend.services.execution_service import ExecutionService

    repo = repo_module.JSONProjectRepository(tmp_path / "store.json")
    monkeypatch.setattr(repo_module, "_active_project_repo", repo)
    project_id = repo.create_project(name="P", description="d", target_url="https://p.example.com").id
    execution_id = uuid4()
    folder = offline_public_artifacts / str(execution_id) / "screenshots"
    folder.mkdir(parents=True)
    for name in ("step.png", "live-00001.png"):
        (folder / name).write_bytes(b"png")
    queued = []

    def enqueue(file_id):
        assert repo.get_execution_result(project_id, execution_id) is not None
        queued.append(RunFileRepository().get(file_id).file_name)

    monkeypatch.setattr(run_file_worker.get_run_file_worker(), "enqueue", enqueue)
    ExecutionService().finalize_execution(project_id, {
        "execution_id": str(execution_id), "status": "passed",
        "screenshots": ["step.png", "live-00001.png", "../../secret.png"],
    })
    assert queued == ["step.png"]


@pytest.fixture
def saved_before_queued(tmp_path, monkeypatch):
    """A project whose upload queue fails the test when a run is not saved yet."""
    import backend.repository.project_repository as repo_module
    from backend.services import run_file_worker
    from backend.services.report_service import ReportService

    repo = repo_module.JSONProjectRepository(tmp_path / "store.json")
    monkeypatch.setattr(repo_module, "_active_project_repo", repo)
    monkeypatch.setattr(ReportService, "compile_reports_with_engine_selection", lambda *args: None)
    project = repo.create_project(name="P", description="d", target_url="https://p.example.com")
    queued = []

    def enqueue(file_id):
        file = RunFileRepository().get(file_id)
        # A caller may swallow an error raised here, so the tests check the flag.
        queued.append((file.owner_id, repo.get_execution_result(project.id, file.owner_id) is not None))

    monkeypatch.setattr(run_file_worker.get_run_file_worker(), "enqueue", enqueue)
    return SimpleNamespace(repo=repo, project=project, queued=queued)


def _approved_case(world):
    from backend.models.scenario import Scenario
    from backend.models.test_case import EvaluationStatus, TestCase
    from backend.services.project_service import ProjectService

    requirement = ProjectService().add_requirement(world.project.id, "R", "d", "medium", "general")
    scenario = Scenario(requirement_id=requirement.id, scenario_name="S", description="d")
    case = TestCase(
        scenario_id=scenario.id, title="Open", steps=["s"], expected_result="e",
        playwright_script="await page.goto('/');", evaluation_status=EvaluationStatus.APPROVED,
    )
    world.repo.save_scenarios([scenario])
    world.repo.save_test_cases([case])
    return case


def test_a_batch_keeps_the_files_of_each_run_and_queues_them_once_saved(saved_before_queued, shot, monkeypatch):
    """AC-8, AC-9: one test case twice in a batch, and the runner reuses its folder."""
    from backend.services import playwright_runner
    from backend.services.execution_service import ExecutionService
    from backend.services.playwright_runner import PlaywrightRunResult

    world, contents = saved_before_queued, [b"run one", b"run two"]
    case = _approved_case(world)
    left = list(contents)

    class Runner:
        def __init__(self, **kwargs):
            pass

        def run(self, *args, **kwargs):
            shot.write_bytes(left.pop(0))
            return PlaywrightRunResult(status="passed", duration_seconds=1.0, step_screenshots=[str(shot)])

    monkeypatch.setattr(playwright_runner, "PlaywrightRunner", Runner)
    tasks = []
    background = SimpleNamespace(add_task=lambda callback, *args: tasks.append(callback))
    batch_id = ExecutionService().start_batch_run(world.project.id, [case.id, case.id], background)
    tasks[0]()  # the batch itself; the Jira tasks it adds stay unrun

    runs = world.repo.get_execution_results_for_batch(world.project.id, batch_id)
    assert len(runs) == 2
    service = RunFileService()
    kept = [service.local_copy(file).read_bytes() for run in runs for file in service.list_for_run(run.id)]
    assert sorted(kept) == contents
    assert all(run.screenshots == ["step-01.png"] for run in runs)
    assert sorted(world.queued) == sorted((run.id, True) for run in runs)


def test_a_graph_run_is_saved_before_its_files_are_queued(saved_before_queued, shot):
    """AC-8: every attempt of the run, also the one before a heal."""
    from backend.models.execution_result import ExecutionResult, ExecutionStatus
    from backend.services.workflow_service import persist_graph_execution

    world = saved_before_queued
    case = _approved_case(world)
    attempts = [ExecutionResult(test_case_id=case.id, status=ExecutionStatus.PASSED) for _ in range(2)]
    for attempt in attempts:
        RunFileService().capture_screenshots(world.project.id, attempt.id, [(shot, "step-01.png")])
    state = SimpleNamespace(
        generated_test_cases=[case], execution_results=attempts, markers_applied_result_ids=[], run_marker_lines={},
    )
    persist_graph_execution(
        world.repo, world.project.id, case, case.scenario_id, state, attempts[-1], attempts[-1].id,
        background_tasks=SimpleNamespace(add_task=lambda *args, **kwargs: None),
    )
    assert world.queued == [(attempt.id, True) for attempt in attempts]


def test_a_problem_with_the_files_of_one_run_does_not_stop_the_batch(caplog):
    """AC-8"""
    from backend.models.batch_context import BatchContext, QueueItem
    from backend.services.batch_queue_manager import BatchQueueManager
    from backend.services.playwright_runner import PlaywrightRunResult

    items = [
        QueueItem(task_id=f"T{i}", testcase_id=uuid4(), required_state="LOGIN", playwright_script="x") for i in range(2)
    ]
    runner = SimpleNamespace(run=lambda *args, **kwargs: PlaywrightRunResult(status="passed"))
    manager = BatchQueueManager(repo=SimpleNamespace(), runner=runner)
    manager.on_item_done = lambda item, artifacts: artifacts[SECRET]
    context = manager.run_batch(BatchContext(batch_id="B", project_id=uuid4(), queue=items))
    assert (context.passed, [item.status for item in items]) == (2, ["passed", "passed"])
    assert "KeyError" in caplog.text and SECRET not in caplog.text


# ---------------------------------------------------------------- expiry

def test_files_are_deleted_everywhere_when_their_time_passes(service, shot, storage, clock):
    _, old = _capture(service, shot)
    service.upload(old.id)
    clock.now += timedelta(days=7)
    _, new = _capture(service, shot)
    service.upload(new.id)

    service.expire_due()

    after = service.repo.get(old.id)
    assert (after.status, after.deleted_at) == (RunFileStatus.EXPIRED, clock.now)
    assert service.local_copy(old) is None
    assert list(storage.objects) == [new.object_path]
    assert service.repo.get(new.id).status == RunFileStatus.STORED


def test_a_failed_delete_is_finished_by_the_next_check(service, shot, storage, clock):
    _, file = _capture(service, shot)
    service.upload(file.id)
    clock.now += timedelta(days=8)
    storage.is_down = True
    with pytest.raises(StorageUnavailable):
        service.expire_due()
    assert service.repo.get(file.id).status == RunFileStatus.STORED

    storage.is_down = False
    service.expire_due()
    assert service.repo.get(file.id).status == RunFileStatus.EXPIRED


def test_a_file_without_an_expiry_is_never_deleted(service, shot, clock):
    from sqlalchemy import update

    from backend.database.db_models import RunFileDB

    _, file = _capture(service, shot)
    service.repo._update(update(RunFileDB).where(RunFileDB.id == file.id).values(expires_at=None))
    clock.now += timedelta(days=400)
    service.expire_due()
    assert service.repo.get(file.id).status == RunFileStatus.PENDING


def test_the_reason_for_a_removed_file(service, shot):
    _, file = _capture(service, shot)
    later = file.expires_at + timedelta(hours=1)
    expired = {"status": RunFileStatus.EXPIRED}
    assert file.state(file.created_at) == RunFileState.AVAILABLE
    assert file.state(later) == RunFileState.REMOVED_AGE  # before the hourly check ran
    assert file.model_copy(update={**expired, "deleted_at": later}).state(later) == RunFileState.REMOVED_AGE
    early = {**expired, "deleted_at": file.expires_at - timedelta(days=2)}
    assert file.model_copy(update=early).state(later) == RunFileState.REMOVED_SPACE


# ---------------------------------------------------------------- routes

@pytest.fixture
def world(tmp_path, monkeypatch, storage, shot, offline_public_artifacts):
    """A saved run with one captured screenshot, read through the routes."""
    import backend.repository.project_repository as repo_module
    from backend.models.execution_result import ExecutionResult, ExecutionStatus

    repo = repo_module.JSONProjectRepository(tmp_path / "store.json")
    monkeypatch.setattr(repo_module, "_active_project_repo", repo)
    project_id = repo.create_project(name="Files", description="d", target_url="https://files.example.com").id
    run = ExecutionResult(test_case_id=uuid4(), status=ExecutionStatus.FAILED, screenshot_path="x/test-failed-1.png")
    repo.save_execution_result(project_id, run)
    service = RunFileService()
    service.capture_screenshots(project_id, run.id, [(shot, "failure-screenshot.png")])
    base = f"/api/v1/projects/{project_id}/executions/{run.id}"
    return SimpleNamespace(
        client=TestClient(main.app), service=service, run=run, base=base,
        file=service.find_screenshot(run.id, "failure-screenshot.png"),
        addresses=[f"{base}/screenshot", f"{base}/screenshots/failure-screenshot.png",
                   f"/api/artifacts/{run.id}/screenshot/failure-screenshot.png"],
    )


def _expire(world, **values):
    from sqlalchemy import update

    from backend.database.db_models import RunFileDB

    world.service.repo._update(update(RunFileDB).where(RunFileDB.id == world.file.id).values(**values))


def test_the_local_copy_is_served(world):
    for address in world.addresses:
        response = world.client.get(address)
        assert (response.status_code, response.content) == (200, b"first"), address
        assert response.headers["x-frame-options"] == "DENY"
        assert response.headers["content-type"] == "image/png"


def test_a_stored_file_is_streamed_with_ranges(world, storage):
    world.service.upload(world.file.id)
    world.service.local_copy(world.file).unlink()
    for address in world.addresses:
        assert world.client.get(address).content == b"first"
        part = world.client.get(address, headers={"Range": "bytes=1-2"})
        assert (part.status_code, part.content) == (206, b"ir")
        assert part.headers["content-range"] == "bytes 1-2/5"

    storage.is_down = True
    response = world.client.get(world.addresses[0])
    assert (response.status_code, response.json()) == (503, {"code": "STORAGE_UNAVAILABLE"})


def test_a_removed_file_answers_410_before_the_hourly_check(world):
    """AC-13, AC-16: nothing else about the run changes."""
    past = datetime.now(timezone.utc) - timedelta(minutes=1)
    _expire(world, expires_at=past)
    for address in world.addresses:
        response = world.client.get(address)
        assert response.status_code == 410
        assert response.json() == {"code": "FILE_EXPIRED", "reason": "age", "removed_at": past.isoformat()}
    assert world.client.get(world.base).status_code == 200


def test_the_file_list_says_what_happened_to_each_file(world):
    url = f"{world.base}/screenshots/failure-screenshot.png"
    body = world.client.get(f"{world.base}/files").json()
    assert body["retention_days"] == 7
    assert body["items"] == [{
        "kind": "screenshot", "file_name": "failure-screenshot.png", "state": "available", "url": url,
        "size_bytes": 5, "expires_at": world.file.expires_at.isoformat(),
    }]

    _expire(world, status="expired", deleted_at=datetime.now(timezone.utc))
    item = world.client.get(f"{world.base}/files").json()["items"][0]
    assert (item["state"], item["url"]) == ("removed_space", None)


def test_a_run_from_before_run_files_lists_the_screenshots_on_disk(world, offline_public_artifacts):
    from backend.models.execution_result import ExecutionResult, ExecutionStatus
    from backend.repository.project_repository import get_project_repository

    run = ExecutionResult(test_case_id=uuid4(), status=ExecutionStatus.PASSED)
    get_project_repository().save_execution_result(world.file.project_id, run)
    folder = offline_public_artifacts / str(run.id) / "screenshots"
    folder.mkdir(parents=True)
    for name in ("step 1.png", "live-00001.png"):
        (folder / name).write_bytes(b"old")

    base = world.base.replace(str(world.run.id), str(run.id))
    items = world.client.get(f"{base}/files").json()["items"]
    assert items == [{
        "kind": "screenshot", "file_name": "step 1.png", "state": "available",
        "url": f"{base}/screenshots/step%201.png", "size_bytes": 3, "expires_at": None,
    }]
    assert world.client.get(items[0]["url"]).content == b"old"


def test_another_projects_address_does_not_open_the_file(world):
    other = f"/api/v1/projects/{uuid4()}/executions/{world.run.id}"
    for path in ("files", "screenshot", "screenshots/failure-screenshot.png"):
        assert world.client.get(f"{other}/{path}").status_code == 404


def test_a_removed_file_is_not_replaced_by_an_old_copy(world, offline_public_artifacts):
    """Only a run with no rows at all falls back to the folder used before."""
    folder = offline_public_artifacts / str(world.run.id) / "screenshots"
    folder.mkdir(parents=True)
    (folder / "other.png").write_bytes(b"old")
    assert world.client.get(f"{world.base}/screenshots/other.png").status_code == 404


# ---------------------------------------------------------------- Supabase Storage

def _supabase(handler):
    return SupabaseFileStorage("https://ref.supabase.co/", SECRET, "run-files", 50, httpx.MockTransport(handler))


def test_the_missing_bucket_is_made_private(shot):
    seen = []

    def handler(request):
        seen.append((request.method, request.url.path))
        assert request.headers["apikey"] == SECRET
        assert "authorization" not in request.headers  # a secret key is not a JWT
        if request.url.path.endswith("/bucket/run-files"):
            return httpx.Response(400, json={"statusCode": "404", "error": "Bucket not found"})
        if request.url.path.endswith("/bucket"):
            body = json.loads(request.content)
            assert body["public"] is False
            assert body["file_size_limit"] == 50 * 1024 * 1024
        else:
            assert request.headers["x-upsert"] == "true"
            assert request.headers["content-type"] == "image/png"
            assert request.read() == b"first"
        return httpx.Response(200, json={})

    storage = _supabase(handler)
    storage.upload("p/a.png", shot, "image/png")
    storage.upload("p/a.png", shot, "image/png")
    upload = ("POST", "/storage/v1/object/run-files/p/a.png")
    assert seen == [("GET", "/storage/v1/bucket/run-files"), ("POST", "/storage/v1/bucket"), upload, upload]


def test_a_public_bucket_is_refused(shot):
    storage = _supabase(lambda request: httpx.Response(200, json={"id": "run-files", "public": True}))
    with pytest.raises(StorageUnavailable, match="BucketIsNotPrivate"):
        storage.upload("p/a.png", shot, "image/png")


def test_reading_passes_the_range_on():
    def handler(request):
        assert request.headers["range"] == "bytes=0-1"
        return httpx.Response(
            206, stream=httpx.ByteStream(b"fi"), headers={"content-range": "bytes 0-1/5", "x-internal": "1"},
        )

    stored = _supabase(handler).open("p/a.png", "bytes=0-1")
    assert (stored.status_code, b"".join(stored.chunks)) == (206, b"fi")
    assert stored.headers["content-range"] == "bytes 0-1/5"
    assert "x-internal" not in stored.headers


@pytest.mark.parametrize("answer", [
    httpx.Response(404, json={}), httpx.Response(400, json={"statusCode": "404", "error": "not_found"}),
])
def test_a_missing_object_is_not_an_outage(answer):
    with pytest.raises(StorageObjectMissing):
        _supabase(lambda request: answer).open("p/a.png")


def test_errors_never_show_the_address_or_the_key(shot):
    """AC-4"""
    def refused(request):
        raise httpx.ConnectError(f"cannot reach {request.url} with {SECRET}")

    for handler, text in ((refused, "ConnectError"), (lambda request: httpx.Response(500, text=SECRET), "HTTP 500")):
        storage = _supabase(handler)
        for call in (storage.prepare, lambda: storage.open("p/a.png"), lambda: storage.delete(["p/a.png"])):
            with pytest.raises(StorageUnavailable) as error:
                call()
            assert str(error.value) == text


def test_delete_names_the_objects():
    def handler(request):
        assert (request.method, request.url.path) == ("DELETE", "/storage/v1/object/run-files")
        assert json.loads(request.content) == {"prefixes": ["p/a.png", "p/b.png"]}
        return httpx.Response(200, json=[])  # already gone counts as deleted

    _supabase(handler).delete(["p/a.png", "p/b.png"])


def test_supabase_without_its_settings_stops_startup(monkeypatch):
    from backend.config.settings import StorageConfig
    from backend.services.run_file_worker import RunFileWorker

    config = StorageConfig(provider="supabase", supabase_url="https://ref.supabase.co", supabase_secret_key="")
    monkeypatch.setattr("backend.config.settings.get_settings", lambda: SimpleNamespace(storage=config))
    set_file_storage(None)
    with pytest.raises(RuntimeError, match="SUPABASE_SECRET_KEY"):
        RunFileWorker().start()
    assert SECRET not in repr(StorageConfig(supabase_secret_key=SECRET))


def test_an_unreachable_bucket_does_not_stop_startup(storage, caplog):
    from backend.services.run_file_worker import RunFileWorker

    storage.is_down = True
    worker = RunFileWorker()
    with caplog.at_level(logging.WARNING):
        worker.start()
        worker._executor.shutdown(wait=True)
    assert "Run file job failed" in caplog.text


# ---------------------------------------------------------------- local storage (AC-22)

def test_local_storage_is_the_default_and_expires_files_too(tmp_path, shot, clock):
    assert isinstance(get_file_storage(), LocalFileStorage)
    root = tmp_path / "run_files"
    service = RunFileService(storage=LocalFileStorage(root), root=root, clock=clock)
    _, file = _capture(service, shot)
    service.upload(file.id)
    assert service.repo.get(file.id).status == RunFileStatus.STORED
    assert service.local_copy(file).read_bytes() == b"first"
    clock.now += timedelta(days=7)
    service.expire_due()
    assert service.local_copy(file) is None


def test_file_storage_is_the_only_code_that_calls_supabase_storage():
    from backend.services.workspace_paths import REPO_ROOT

    users = [
        path.name for path in (REPO_ROOT / "backend").rglob("*.py")
        if "tests" not in path.parts and "playwrightt" not in path.parts
        and "/storage/v1" in path.read_text(encoding="utf-8", errors="ignore")
    ]
    assert users == [file_storage.__name__.split(".")[-1] + ".py"]
