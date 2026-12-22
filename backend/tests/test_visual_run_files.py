"""Spec 0026, task 7: visual images, baselines, and accessibility shots as run
files. Storage is a fake. No test reaches Supabase."""
from datetime import timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.models.run_file import (
    KIND_VISUAL_BASELINE, KIND_VISUAL_CURRENT, KIND_VISUAL_DIFF, OWNER_ACCESSIBILITY_REPORT, OWNER_VISUAL_BASELINE,
    OWNER_VISUAL_REPORT, RunFileState, RunFileStatus,
)
from backend.models.visual import VisualPageStatus, VisualReview, VisualVerdict
from backend.services import run_file_worker
from backend.services.run_file_service import RunFileService
from backend.services.visual_regression_service import VisualRegressionService, VisualReviewError
from backend.services.visual_report_section import visual_html_section, visual_template_context
from backend.tests.test_accessibility_bugs import (  # noqa: F401  (fixtures)
    _raw, _scanned, _with_shot, artifacts, bugs,
)
from backend.tests.test_run_files import Clock, clock, service, storage  # noqa: F401  (fixtures)
from backend.tests.test_visual_regression import _run, png, repo, world  # noqa: F401  (fixtures)

WHITE, BLACK = png(), png(color=(0, 0, 0))


@pytest.fixture
def queued(monkeypatch):
    ids = []
    monkeypatch.setattr(run_file_worker.get_run_file_worker(), "enqueue", ids.append)
    return ids


@pytest.fixture
def visual(tmp_path, offline_visual_store, service, queued):  # noqa: F811
    return VisualRegressionService(
        repo=offline_visual_store, storage_root=tmp_path / "old", audit=lambda *a, **_feed: None, run_files=service,
    )


@pytest.fixture
def changed(visual, world, tmp_path):  # noqa: F811
    """A page with an approved white baseline and a black capture waiting for review."""
    _run(visual, world, tmp_path, {"/": WHITE})
    report = _run(visual, world, tmp_path, {"/": BLACK})
    project_id, page = world.project.id, report.pages[0]
    return SimpleNamespace(
        project_id=project_id, report=report, page=page, baseline=visual.baselines(project_id)[0],
        approve=lambda: visual.approve(project_id, report.id, page.page_id, None),
        address=f"/api/v1/projects/{project_id}/visual/reports/{report.id}",
        run=lambda content: _run(visual, world, tmp_path, {"/": content}),
    )


def _file(visual, baseline):
    return visual.run_files.find(OWNER_VISUAL_BASELINE, baseline.id, KIND_VISUAL_BASELINE, baseline.image_file)


def _only_in_storage(service, file):  # noqa: F811
    service.upload(file.id)
    service.local_copy(file).unlink()


# ---------------------------------------------------------------- capture (AC-7, AC-14)

def test_images_are_run_files_and_only_the_baseline_never_expires(visual, changed, clock, queued):  # noqa: F811
    files = visual.run_files.list_for(OWNER_VISUAL_REPORT, changed.report.id)
    assert {f.kind for f in files} == {KIND_VISUAL_CURRENT, KIND_VISUAL_DIFF}
    assert all(f.project_id == changed.project_id and f.expires_at == clock.now + timedelta(days=7) for f in files)
    baseline = _file(visual, changed.baseline)
    assert baseline.expires_at is None
    assert {baseline.id, *(f.id for f in files)} <= set(queued)


def test_uploads_are_queued_once_the_report_or_baseline_is_saved(visual, world, tmp_path, monkeypatch):  # noqa: F811
    """AC-8."""
    saved = []

    def enqueue(file_id):
        file = visual.run_files.repo.get(file_id)
        find = visual.repo.get if file.owner_type == OWNER_VISUAL_REPORT else visual.repo.get_baseline
        saved.append(find(file.owner_id) is not None)

    monkeypatch.setattr(run_file_worker.get_run_file_worker(), "enqueue", enqueue)
    report = _run(visual, world, tmp_path, {"/": WHITE})
    changed = _run(visual, world, tmp_path, {"/": BLACK})
    visual.approve(world.project.id, changed.id, changed.pages[0].page_id, None)
    assert report.pages[0].status == VisualPageStatus.NEW
    assert saved == [True] * 5  # two captures, a diff, two baselines


def test_a_page_whose_baseline_image_is_not_kept_gets_no_baseline(visual, world, tmp_path, monkeypatch):  # noqa: F811
    def broken(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(visual.run_files, "store", broken)
    page = _run(visual, world, tmp_path, {"/": WHITE}).pages[0]
    assert (page.status, page.error) == (VisualPageStatus.ERROR, "baseline_not_saved")
    assert visual.baselines(world.project.id) == []


# ---------------------------------------------------------------- baseline comparison (AC-14)

def test_an_active_baseline_outlives_its_reports_and_still_compares(visual, changed, clock, service):  # noqa: F811
    clock.now += timedelta(days=400)
    service.expire_due()
    assert _file(visual, changed.baseline).status != RunFileStatus.EXPIRED
    assert changed.run(WHITE).pages[0].status == VisualPageStatus.UNCHANGED


def test_a_baseline_only_in_storage_is_downloaded(visual, changed, service):  # noqa: F811
    _only_in_storage(service, _file(visual, changed.baseline))
    assert changed.run(WHITE).pages[0].status == VisualPageStatus.UNCHANGED


@pytest.mark.parametrize("is_down, error", [(True, "baseline_unavailable"), (False, "baseline_missing")])
def test_a_baseline_that_cannot_be_downloaded_is_an_error_and_is_kept(
    visual, changed, service, storage, is_down, error,  # noqa: F811
):
    _only_in_storage(service, _file(visual, changed.baseline))
    if is_down:
        storage.is_down = True
    else:
        storage.objects.clear()
    page = changed.run(BLACK).pages[0]
    assert (page.status, page.error) == (VisualPageStatus.ERROR, error)
    assert [b.id for b in visual.baselines(changed.project_id, active_only=False)] == [changed.baseline.id]


def test_a_baseline_from_before_run_files_still_compares(visual, changed, service):  # noqa: F811
    file = _file(visual, changed.baseline)
    old = visual.baseline_path(changed.baseline)
    old.parent.mkdir(parents=True)
    old.write_bytes(WHITE)
    service.repo.change_owner(OWNER_VISUAL_BASELINE, changed.baseline.id, changed.project_id)  # as if it had no row
    assert file and _file(visual, changed.baseline) is None
    assert changed.run(WHITE).pages[0].status == VisualPageStatus.UNCHANGED
    assert changed.run(BLACK).pages[0].status == VisualPageStatus.CHANGED


# ---------------------------------------------------------------- approve and revert (AC-14)

def test_a_replaced_baseline_expires_after_the_retention_days(visual, changed, clock, service):  # noqa: F811
    clock.now += timedelta(days=3)
    changed.approve()
    new = visual.baselines(changed.project_id)[0]
    assert _file(visual, new).expires_at is None
    assert visual.read_image(visual.baseline_image(changed.project_id, new.id)) == BLACK
    assert _file(visual, changed.baseline).expires_at == clock.now + timedelta(days=7)

    clock.now += timedelta(days=7)
    service.expire_due()
    assert _file(visual, changed.baseline).status == RunFileStatus.EXPIRED
    assert _file(visual, new).status != RunFileStatus.EXPIRED


def test_revert_keeps_the_older_version_and_expires_the_one_it_replaces(visual, changed, clock, service):  # noqa: F811
    changed.approve()
    replaced = visual.baselines(changed.project_id)[0]
    clock.now += timedelta(days=6)
    assert visual.revert_baseline(changed.project_id, replaced.id).id == changed.baseline.id
    assert _file(visual, changed.baseline).expires_at is None
    assert _file(visual, replaced).expires_at == clock.now + timedelta(days=7)

    clock.now += timedelta(days=30)
    service.expire_due()
    assert changed.run(WHITE).pages[0].status == VisualPageStatus.UNCHANGED


def test_revert_to_an_expired_image_changes_nothing(visual, changed, clock):  # noqa: F811
    """The hourly check has not run, and the image is refused all the same."""
    changed.approve()
    active = visual.baselines(changed.project_id)[0]
    clock.now += timedelta(days=7)
    with pytest.raises(VisualReviewError) as refused:
        visual.revert_baseline(changed.project_id, active.id)
    assert (refused.value.status_code, refused.value.code) == (409, "IMAGE_EXPIRED")
    assert visual.baselines(changed.project_id)[0].id == active.id
    assert _file(visual, active).expires_at is None


def test_a_baseline_reactivated_during_the_hourly_check_is_not_deleted(visual, changed, clock, service, monkeypatch):  # noqa: F811
    changed.approve()
    file = _file(visual, changed.baseline)
    clock.now += timedelta(days=7)
    list_due, calls = service.repo.list_due, []

    def revert_after_the_first_look(now, limit):
        due = list_due(now, limit)
        calls.append(len(due))
        if len(calls) == 1:
            # `keep_forever` a moment earlier, while the file was still available.
            assert service.repo.set_expiry(file.id, None, now - timedelta(seconds=1))
        return due

    monkeypatch.setattr(service.repo, "list_due", revert_after_the_first_look)
    service.expire_due()
    assert service.repo.get(file.id).state(clock.now) == RunFileState.AVAILABLE
    assert service.local_copy(file)


def test_approve_all_approves_nothing_when_one_capture_cannot_be_read(visual, world, tmp_path, service, storage):  # noqa: F811
    _run(visual, world, tmp_path, {"/a": WHITE, "/b": WHITE})
    report = _run(visual, world, tmp_path, {"/a": BLACK, "/b": BLACK})
    _only_in_storage(service, visual.image(world.project.id, report.id, "current", report.pages[1].page_id))
    storage.is_down = True
    with pytest.raises(VisualReviewError) as failed:
        visual.approve_all(world.project.id, report.id, None)
    assert (failed.value.status_code, failed.value.code) == (503, "STORAGE_UNAVAILABLE")
    assert [p.review for p in visual.repo.get(report.id).pages] == [VisualReview.PENDING] * 2
    assert {b.version for b in visual.baselines(world.project.id)} == {1}

    storage.is_down = False
    done = visual.approve_all(world.project.id, report.id, None)
    assert [p.review for p in done.pages] == [VisualReview.APPROVED] * 2


def test_triage_reads_images_from_storage(visual, changed, service):  # noqa: F811
    seen = []
    visual._triage = SimpleNamespace(triage=lambda page, images: seen.append(len(images)) or SimpleNamespace(
        verdict=VisualVerdict.NOISE, summary="same"))
    for file in (_file(visual, changed.baseline), *service.list_for(OWNER_VISUAL_REPORT, changed.report.id)):
        _only_in_storage(service, file)
    assert visual._triage_page(changed.report, changed.page) == (VisualVerdict.NOISE, "same")
    assert seen == [3]


# ---------------------------------------------------------------- routes (AC-10, AC-14, AC-16)

@pytest.fixture
def client(visual):
    main.app.dependency_overrides[main.get_visual_service] = lambda: visual
    yield TestClient(main.app)
    main.app.dependency_overrides.pop(main.get_visual_service, None)


def test_image_routes_answer_like_every_run_file(client, changed, visual, storage, service, clock, monkeypatch):  # noqa: F811
    # The routes build their own service: give it the same storage, folder, and clock.
    monkeypatch.setattr(main, "RunFileService", lambda: service)
    image = f"{changed.address}/images/current/{changed.page.page_id}"
    baseline = f"/api/v1/projects/{changed.project_id}/visual/baselines/{changed.baseline.id}/image"
    assert client.get(image).content == BLACK and client.get(image).headers["content-type"] == "image/png"
    assert client.get(baseline).content == WHITE

    _only_in_storage(service, visual.image(changed.project_id, changed.report.id, "current", changed.page.page_id))
    assert client.get(image).content == BLACK
    storage.is_down = True
    assert (client.get(image).status_code, client.get(image).json()) == (503, {"code": "STORAGE_UNAVAILABLE"})
    approve = f"{changed.address}/pages/{changed.page.page_id}/approve"
    assert client.post(approve).status_code == 503

    clock.now += timedelta(days=7)
    gone = client.get(image)
    assert gone.status_code == 410
    assert (gone.json()["code"], gone.json()["reason"], gone.json()["retention_days"]) == ("FILE_EXPIRED", "age", 7)
    assert client.get(baseline).status_code == 200
    refused = client.post(approve)
    assert (refused.status_code, refused.json()["detail"]["code"]) == (409, "IMAGE_EXPIRED")
    assert client.post(f"{changed.address}/approve-all").json()["detail"]["code"] == "IMAGE_EXPIRED"
    # A rejection needs no image.
    assert client.post(f"{changed.address}/pages/{changed.page.page_id}/reject").status_code == 200


def test_a_report_says_that_its_images_were_removed(visual, changed, clock, monkeypatch):  # noqa: F811
    monkeypatch.setattr("backend.services.visual_regression_service.VisualRegressionService", lambda: visual)
    before = visual_template_context(changed.report)
    assert before["images_note"] is None and before["pages"][0]["diff_data_uri"]
    clock.now += timedelta(days=7)
    after = visual_template_context(changed.report)
    assert after["images_note"] == "Visual images were removed after 7 days."
    assert after["pages"][0]["diff_data_uri"] is None
    assert "Visual images were removed after 7 days." in visual_html_section(changed.report)


# ---------------------------------------------------------------- accessibility shots (AC-7, AC-9)

def test_accessibility_shots_survive_the_next_run(bugs, repo, queued):  # noqa: F811
    shots = bugs.artifacts / str(bugs.case.id) / "a11y-shots"
    shots.mkdir(parents=True)
    (shots / "label-1.png").write_bytes(b"first run")
    (shots / "other.png").write_bytes(b"no finding names it")
    result, report = _scanned(bugs, repo, _with_shot(_raw(), 1, "label-1.png"))

    (shots / "label-1.png").write_bytes(b"second run")
    bugs.a11y.enrich_saved(report, result)  # runs later, and must not capture again
    files = RunFileService().list_for(OWNER_ACCESSIBILITY_REPORT, report.id)
    assert [(f.kind, f.file_name, f.project_id) for f in files] == [("a11y_shot", "label-1.png", bugs.project.id)]
    assert files[0].expires_at == files[0].created_at + timedelta(days=7) and files[0].id in queued
    kept = bugs.a11y.screenshot(bugs.project.id, report.id, "label-1.png")
    assert RunFileService().read(kept) == b"first run"


# ---------------------------------------------------------------- project deletion

def test_deleting_a_project_expires_its_images_and_baselines(visual, changed, clock, service, storage):  # noqa: F811
    file = _file(visual, changed.baseline)
    service.upload(file.id)
    service.expire_project(changed.project_id)
    assert service.state(service.repo.get(file.id)) == RunFileState.REMOVED_AGE
    service.expire_due()
    assert storage.objects == {} and service.local_copy(file) is None
