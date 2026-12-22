"""Visual Regression Agent (spec 0013): baselines, diffs, review, gate, agent, routes, runner."""

import io
import json
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend.agents.visual_regression_agent import VisualRegressionAgent
from backend.models.accessibility import GateMode, GateStatus
from backend.models.execution_result import ExecutionResult, ExecutionStatus
from backend.models.scenario import Scenario
from backend.models.state import WorkflowState
from backend.models.test_case import TestCase
from backend.models.visual import (
    VisualPageStatus,
    VisualReport,
    VisualReportStatus,
    VisualReview,
    compute_gate,
    page_hash,
)
from backend.repository.project_repository import JSONProjectRepository
from backend.repository.visual_repository import InMemoryVisualRepository, JsonVisualRepository
from backend.services.run_file_service import RunFileService
from backend.services.visual_regression_service import VisualRegressionService, VisualReviewError

ON = {"target_url": "https://shop.example.test", "visual_enabled": "true", "visual_gate_mode": "warn",
      "visual_threshold_percent": "0.1", "visual_mask_selectors": "[]"}


def png(color=(255, 255, 255), box=None, size=(120, 80)):
    image = Image.new("RGB", size, color)
    if box:
        x, y, w, h, fill = box
        for i in range(x, x + w):
            for j in range(y, y + h):
                image.putpixel((i, j), fill)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


class Audit:
    def __init__(self):
        self.calls = []

    def __call__(self, project_id, user_id, action, changes, **feed):
        self.calls.append((action, changes))


@pytest.fixture
def repo(tmp_path):
    import backend.repository.project_repository as repo_module

    previous = repo_module._active_project_repo
    repo_module._active_project_repo = JSONProjectRepository(tmp_path / "store.json")
    yield repo_module._active_project_repo
    repo_module._active_project_repo = previous


@pytest.fixture
def world(repo):
    project = repo.create_project("Shop", "", framework="playwright", target_url="https://shop.example.test")
    requirement = repo.create_requirement(project.id, "Cart", "Shoppers use the cart", "high", "cart")
    scenario = Scenario(requirement_id=requirement.id, scenario_name="Cart", description="Open the cart",
                        path_type="happy_path")
    repo.save_scenarios([scenario])
    case = TestCase(scenario_id=scenario.id, title="Open cart", steps=["Open the cart"], expected_result="Cart shows")
    repo.save_test_cases([case])
    return SimpleNamespace(project=project, case=case)


@pytest.fixture
def visual(tmp_path, offline_visual_store):
    audit = Audit()
    service = VisualRegressionService(repo=offline_visual_store, storage_root=tmp_path / "store", audit=audit)
    service.audit_log = audit
    return service


def _result(case, snapshot=ON, **extra):
    return ExecutionResult(
        test_case_id=case.id, status=extra.pop("status", ExecutionStatus.PASSED),
        project_config_snapshot=dict(snapshot) if snapshot is not None else None, **extra,
    )


def _capture(run_dir, pages):
    """Writes visual.json plus shots the way visual-capture.ts does. `pages` maps path to PNG bytes or an error."""
    shots = run_dir / "visual-shots"
    shots.mkdir(parents=True, exist_ok=True)
    records = []
    for path, value in pages.items():
        record = {"url": f"https://shop.example.test{path}", "path_key": path, "file": None, "error": None}
        if isinstance(value, bytes):
            record["file"] = f"{page_hash(path)}.png"
            (shots / record["file"]).write_bytes(value)
        else:
            record["error"] = value
        records.append(record)
    raw = {"status": "succeeded", "error": None, "viewport": "1280x800", "pages": records, "elapsed_ms": 10, "truncated": False}
    (run_dir / "visual.json").write_text(json.dumps(raw), encoding="utf-8")
    return raw


def _run(visual, world, tmp_path, pages, snapshot=ON):
    run_dir = tmp_path / f"run-{uuid4()}"
    raw = _capture(run_dir, pages)
    return visual.process(world.project.id, _result(world.case, snapshot), raw, run_dir=run_dir)


# ---------------------------------------------------------------- baselines and diffs (AC-1 to AC-4)


def test_first_capture_becomes_the_baseline_and_a_repeat_is_unchanged(visual, world, tmp_path):
    first = _run(visual, world, tmp_path, {"/": png(), "/cart": png()})
    assert [p.status for p in first.pages] == [VisualPageStatus.NEW, VisualPageStatus.NEW]
    assert first.counts["new"] == 2 and compute_gate(first) == (GateStatus.PASS, None)
    baselines = visual.baselines(world.project.id)
    assert {b.path_key for b in baselines} == {"/", "/cart"} and all(b.version == 1 for b in baselines)
    assert all(b.approved_by is None for b in baselines)

    second = _run(visual, world, tmp_path, {"/": png(), "/cart": png()})
    assert [p.status for p in second.pages] == [VisualPageStatus.UNCHANGED] * 2


def test_a_changed_page_keeps_its_diff_and_warns_the_gate(visual, world, tmp_path):
    _run(visual, world, tmp_path, {"/": png()})
    report = _run(visual, world, tmp_path, {"/": png(box=(10, 10, 40, 40, (255, 0, 0)))})
    page = report.pages[0]
    assert page.status == VisualPageStatus.CHANGED and page.review == VisualReview.PENDING
    assert page.regions and page.changed_ratio > 0.1
    assert visual.image(world.project.id, report.id, "diff", page.page_id) is not None
    assert visual.image(world.project.id, report.id, "current", page.page_id) is not None
    assert visual.image(world.project.id, report.id, "baseline", page.page_id) is not None
    assert compute_gate(report) == (GateStatus.WARN, "unreviewed_changes")


def test_page_errors_and_missing_files_never_fail_the_report(visual, world, tmp_path):
    run_dir = tmp_path / "run"
    raw = _capture(run_dir, {"/a": "budget", "/b": "navigation_failed", "/c": png()})
    raw["pages"].append({"url": "https://shop.example.test/d", "path_key": "/d", "file": "../../evil.png"})
    report = visual.process(world.project.id, _result(world.case), raw, run_dir=run_dir)
    statuses = {p.path_key: (p.status, p.error) for p in report.pages}
    assert statuses["/a"] == (VisualPageStatus.SKIPPED, "budget")
    assert statuses["/b"] == (VisualPageStatus.ERROR, "navigation_failed")
    assert statuses["/c"][0] == VisualPageStatus.NEW
    assert statuses["/d"] == (VisualPageStatus.ERROR, "missing_file")
    assert report.status == VisualReportStatus.SUCCEEDED


def test_a_missing_or_failed_capture_is_not_scanned(visual, world, tmp_path):
    missing = visual.process(world.project.id, _result(world.case), None, run_dir=tmp_path)
    assert missing.status == VisualReportStatus.FAILED and compute_gate(missing)[0] == GateStatus.NOT_SCANNED
    failed = visual.process(world.project.id, _result(world.case), {"status": "failed", "error": "capture_error", "pages": []},
                            run_dir=tmp_path)
    assert compute_gate(failed) == (GateStatus.NOT_SCANNED, "capture_error")


def test_capture_off_saves_nothing(visual, world, tmp_path):
    off = {**ON, "visual_enabled": "false"}
    assert visual.process(world.project.id, _result(world.case, off), {"pages": []}) is None
    assert visual.process(world.project.id, _result(world.case, {"target_url": "x"}), {"pages": []}) is None
    assert visual.repo.list_reports(world.project.id)[1] == 0


def test_a_retried_run_replaces_its_report(visual, world, tmp_path):
    result = _result(world.case)
    run_dir = tmp_path / "run"
    raw = _capture(run_dir, {"/": png()})
    first = visual.process(world.project.id, result, raw, run_dir=run_dir)
    again = visual.process(world.project.id, result, raw, run_dir=run_dir)
    assert first.id == again.id and visual.repo.list_reports(world.project.id)[1] == 1


# ---------------------------------------------------------------- review (AC-3, AC-6, AC-7)


def test_approve_makes_the_capture_the_next_baseline_and_passes_the_gate(visual, world, tmp_path):
    _run(visual, world, tmp_path, {"/": png()})
    changed = png(box=(0, 0, 60, 60, (0, 0, 0)))
    report = _run(visual, world, tmp_path, {"/": changed})
    user = uuid4()
    approved = visual.approve(world.project.id, report.id, report.pages[0].page_id, user)
    assert approved.pages[0].review == VisualReview.APPROVED and approved.pages[0].reviewed_by == user
    assert compute_gate(approved) == (GateStatus.PASS, None)
    active = visual.baselines(world.project.id)
    assert [b.version for b in active] == [2] and active[0].approved_by == user
    assert visual.audit_log.calls[-1][0] == "APPROVE"

    next_run = _run(visual, world, tmp_path, {"/": changed})
    assert next_run.pages[0].status == VisualPageStatus.UNCHANGED


def test_reject_keeps_the_baseline_and_blocks_in_block_mode(visual, world, tmp_path):
    block = {**ON, "visual_gate_mode": "block"}
    _run(visual, world, tmp_path, {"/": png()}, block)
    report = _run(visual, world, tmp_path, {"/": png(box=(0, 0, 60, 60, (0, 0, 0)))}, block)
    rejected = visual.reject(world.project.id, report.id, report.pages[0].page_id, uuid4())
    assert rejected.pages[0].review == VisualReview.REJECTED
    assert compute_gate(rejected) == (GateStatus.BLOCKED, "unreviewed_changes")
    assert [b.version for b in visual.baselines(world.project.id)] == [1]


def test_approve_all_and_review_errors(visual, world, tmp_path):
    _run(visual, world, tmp_path, {"/a": png(), "/b": png()})
    report = _run(visual, world, tmp_path, {"/a": png(color=(0, 0, 0)), "/b": png(color=(0, 0, 0))})
    done = visual.approve_all(world.project.id, report.id, uuid4())
    assert all(p.review == VisualReview.APPROVED for p in done.pages)
    with pytest.raises(VisualReviewError) as missing:
        visual.approve(world.project.id, report.id, "nope", None)
    assert missing.value.status_code == 404
    with pytest.raises(VisualReviewError):
        visual.approve(uuid4(), report.id, report.pages[0].page_id, None)
    unchanged = _run(visual, world, tmp_path, {"/a": png(color=(0, 0, 0))})
    with pytest.raises(VisualReviewError) as conflict:
        visual.reject(world.project.id, unchanged.id, unchanged.pages[0].page_id, None)
    assert conflict.value.status_code == 409


def test_revert_restores_the_previous_version(visual, world, tmp_path):
    _run(visual, world, tmp_path, {"/": png()})
    report = _run(visual, world, tmp_path, {"/": png(color=(0, 0, 0))})
    visual.approve(world.project.id, report.id, report.pages[0].page_id, None)
    active = visual.baselines(world.project.id)[0]
    reverted = visual.revert_baseline(world.project.id, active.id)
    assert reverted.version == 1 and visual.baselines(world.project.id)[0].version == 1
    with pytest.raises(VisualReviewError):
        visual.revert_baseline(world.project.id, reverted.id)
    assert len(visual.baselines(world.project.id, active_only=False)) == 2


def test_gate_modes_and_batches(visual, world, tmp_path):
    off = {**ON, "visual_gate_mode": "off"}
    _run(visual, world, tmp_path, {"/": png()})
    changed = _run(visual, world, tmp_path, {"/": png(color=(0, 0, 0))}, off)
    assert compute_gate(changed) == (GateStatus.PASS, None)

    batch = str(uuid4())
    report = VisualReport(project_id=world.project.id, execution_id=uuid4(), batch_id=batch, gate_mode=GateMode.BLOCK)
    report.pages = changed.pages
    visual.repo.save(report)
    missing_run = uuid4()
    gate = visual.gate_for_batch(world.project.id, batch, [report.execution_id, missing_run])
    assert gate["gate_status"] == "BLOCKED" and gate["gate_mode"] == "block"
    assert {r["gate_status"] for r in gate["runs"]} == {"BLOCKED", "NOT_SCANNED"}
    assert visual.gate_for_batch(world.project.id, "none", []) is None
    assert visual.gate_for_execution(world.project.id, uuid4())["gate_reason"] == "no_report"


def test_image_reads_stay_inside_the_report(visual, world, tmp_path):
    report = _run(visual, world, tmp_path, {"/": png()})
    page_id = report.pages[0].page_id
    assert visual.image(world.project.id, report.id, "current", page_id) is not None
    assert visual.image(world.project.id, report.id, "diff", page_id) is None
    assert visual.image(world.project.id, report.id, "other", page_id) is None
    assert visual.image(world.project.id, report.id, "current", "../x") is None
    assert visual.image(uuid4(), report.id, "current", page_id) is None


# ---------------------------------------------------------------- finer rules (AC-2, AC-3, AC-6, AC-7, AC-8, AC-12, AC-13)


class RacingVisualRepository(InMemoryVisualRepository):
    """Never sees an active baseline on read, like a run that read just before
    another run adopted the page. `adopt_baseline` still sees the truth."""

    def get_active_baseline(self, project_id, path_key, viewport):
        return None


def test_a_run_that_loses_the_adopt_race_compares_with_the_winner(world, tmp_path):
    # covers: AC-3 (at most one active baseline per key; the first save wins)
    store = tmp_path / "store"
    visual = VisualRegressionService(repo=RacingVisualRepository(), storage_root=store, audit=Audit())
    _run(visual, world, tmp_path, {"/": png()})

    loser = _run(visual, world, tmp_path, {"/": png(color=(0, 0, 0))})

    page = loser.pages[0]
    assert page.status == VisualPageStatus.CHANGED and page.baseline_version == 1
    assert len(visual.baselines(world.project.id, active_only=False)) == 1
    # The loser's candidate image expires at once, so only the winner's is left.
    RunFileService().expire_due()
    assert len(list((RunFileService().root / str(world.project.id)).iterdir())) == 4  # two captures, a diff, a baseline


def test_a_missing_baseline_file_marks_only_that_page(visual, world, tmp_path):
    # covers: AC-2 (a one page failure only sets that page's error)
    _run(visual, world, tmp_path, {"/a": png(), "/b": png()})
    lost = next(b for b in visual.baselines(world.project.id) if b.path_key == "/a")
    visual.run_files.local_copy(visual.baseline_image(world.project.id, lost.id)).unlink()

    report = _run(visual, world, tmp_path, {"/a": png(), "/b": png()})

    statuses = {p.path_key: (p.status, p.error) for p in report.pages}
    assert statuses["/a"] == (VisualPageStatus.ERROR, "baseline_missing")
    assert statuses["/b"] == (VisualPageStatus.UNCHANGED, None)
    assert report.status == VisualReportStatus.SUCCEEDED


def test_duplicate_paths_are_captured_once_and_login_pages_are_skipped(visual, world, tmp_path):
    # covers: AC-1 (each unique path once), AC-2 (skipped pages never fail the report)
    run_dir = tmp_path / "run"
    raw = _capture(run_dir, {"/": png(), "/account": "requires_login"})
    raw["pages"].append(dict(raw["pages"][0]))
    raw["truncated"] = True

    report = visual.process(world.project.id, _result(world.case), raw, run_dir=run_dir)

    assert [p.path_key for p in report.pages] == ["/", "/account"]
    assert report.pages[1].status == VisualPageStatus.SKIPPED and report.truncated
    assert report.counts == {"new": 1, "unchanged": 0, "changed": 0, "error": 0, "skipped": 1}


def test_the_threshold_frozen_in_the_snapshot_decides_changed(visual, world, tmp_path):
    # covers: AC-4, AC-12 (the run's snapshot threshold is used)
    _run(visual, world, tmp_path, {"/": png()})
    small_change = png(box=(0, 0, 20, 20, (0, 0, 0)))  # 400 of 9600 pixels, about 4%

    lenient = _run(visual, world, tmp_path, {"/": small_change}, {**ON, "visual_threshold_percent": "10"})
    strict = _run(visual, world, tmp_path, {"/": small_change})

    assert lenient.threshold_percent == 10.0 and lenient.pages[0].status == VisualPageStatus.UNCHANGED
    assert strict.pages[0].status == VisualPageStatus.CHANGED


def test_approving_a_superseded_report_creates_a_newer_version_from_its_image(visual, world, tmp_path):
    # covers: AC-6 (superseded reports), AC-3 (older versions are kept)
    _run(visual, world, tmp_path, {"/": png()})
    older_image, newer_image = png(color=(0, 0, 0)), png(color=(0, 0, 255))
    older = _run(visual, world, tmp_path, {"/": older_image})
    newer = _run(visual, world, tmp_path, {"/": newer_image})
    visual.approve(world.project.id, newer.id, newer.pages[0].page_id, None)

    visual.approve(world.project.id, older.id, older.pages[0].page_id, None)

    active = visual.baselines(world.project.id)
    assert [b.version for b in active] == [3] and active[0].source_report_id == older.id
    assert len(visual.baselines(world.project.id, active_only=False)) == 3
    assert _run(visual, world, tmp_path, {"/": older_image}).pages[0].status == VisualPageStatus.UNCHANGED


def test_approving_a_new_page_keeps_version_one_and_rejecting_it_is_refused(visual, world, tmp_path):
    # covers: AC-6 (review of NEW pages; only a CHANGED page can be rejected)
    report = _run(visual, world, tmp_path, {"/": png()})
    page_id = report.pages[0].page_id

    with pytest.raises(VisualReviewError) as refused:
        visual.reject(world.project.id, report.id, page_id, None)
    approved = visual.approve(world.project.id, report.id, page_id, uuid4())

    assert refused.value.status_code == 409
    assert approved.pages[0].review == VisualReview.APPROVED
    assert [b.version for b in visual.baselines(world.project.id, active_only=False)] == [1]


def test_a_failed_report_cannot_be_reviewed(visual, world, tmp_path):
    # covers: AC-6 (only a succeeded report can be reviewed)
    failed = visual.process(world.project.id, _result(world.case), None, run_dir=tmp_path)
    with pytest.raises(VisualReviewError) as conflict:
        visual.approve_all(world.project.id, failed.id, None)
    assert conflict.value.status_code == 409


def test_approve_all_skips_pages_already_reviewed_and_audits_only_what_it_approved(visual, world, tmp_path):
    # covers: AC-6 (approve all, audit)
    _run(visual, world, tmp_path, {"/a": png(), "/b": png()})
    report = _run(visual, world, tmp_path, {"/a": png(color=(0, 0, 0)), "/b": png(color=(0, 0, 0))})
    first = report.pages[0]
    visual.reject(world.project.id, report.id, first.page_id, None)

    visual.approve_all(world.project.id, report.id, None)
    visual.approve_all(world.project.id, report.id, None)

    saved = visual.repo.get(report.id)
    assert [p.review for p in saved.pages] == [VisualReview.REJECTED, VisualReview.APPROVED]
    assert [c[0] for c in visual.audit_log.calls] == ["REJECT", "APPROVE"]
    assert visual.audit_log.calls[1][1]["pages"] == ["/b"]


def test_an_audit_failure_never_undoes_a_review(world, tmp_path, offline_visual_store):
    # covers: AC-6 (audit logging is best effort)
    def broken_audit(*args, **_feed):
        raise RuntimeError("audit database down")

    visual = VisualRegressionService(repo=offline_visual_store, storage_root=tmp_path / "s", audit=broken_audit)
    _run(visual, world, tmp_path, {"/": png()})
    report = _run(visual, world, tmp_path, {"/": png(color=(0, 0, 0))})

    visual.approve(world.project.id, report.id, report.pages[0].page_id, None)

    assert visual.repo.get(report.id).pages[0].review == VisualReview.APPROVED


@pytest.mark.parametrize("mode", [GateMode.WARN, GateMode.BLOCK, GateMode.OFF])
def test_unscanned_reports_never_pass_in_any_mode(world, mode):
    # covers: AC-7 (not scanned is never a pass)
    failed = VisualReport(project_id=world.project.id, gate_mode=mode, status=VisualReportStatus.FAILED,
                          error="login_failed")
    disabled = VisualReport(project_id=world.project.id, gate_mode=mode, scanned=False)
    running = VisualReport(project_id=world.project.id, gate_mode=mode, status=VisualReportStatus.RUNNING)

    assert compute_gate(failed) == (GateStatus.NOT_SCANNED, "login_failed")
    assert compute_gate(disabled) == (GateStatus.NOT_SCANNED, "disabled")
    assert compute_gate(running) == (GateStatus.NOT_SCANNED, "in_progress")
    assert compute_gate(None) == (GateStatus.NOT_SCANNED, "no_report")


def test_new_pages_never_block_the_gate(visual, world, tmp_path):
    # covers: AC-3, AC-7 (NEW never fails the gate)
    report = _run(visual, world, tmp_path, {"/": png()}, {**ON, "visual_gate_mode": "block"})
    assert report.gate_mode == GateMode.BLOCK and compute_gate(report) == (GateStatus.PASS, None)


def test_worst_gate_orders_blocked_warn_not_scanned_pass():
    # covers: AC-8 (a batch returns its worst run)
    from backend.models.visual import worst_gate

    assert worst_gate([GateStatus.PASS, GateStatus.NOT_SCANNED]) == GateStatus.NOT_SCANNED
    assert worst_gate([GateStatus.NOT_SCANNED, GateStatus.WARN, GateStatus.PASS]) == GateStatus.WARN
    assert worst_gate([GateStatus.WARN, GateStatus.BLOCKED]) == GateStatus.BLOCKED
    assert worst_gate([]) == GateStatus.NOT_SCANNED


def test_batch_gate_with_no_runs_reports_why_and_mixed_modes(visual, world):
    # covers: AC-8 (batch gate)
    assert visual.gate_for_batch(world.project.id, "b1", [], log_state="running")["gate_reason"] == "batch_running"
    ended = visual.gate_for_batch(world.project.id, "b1", [], log_state="ended")
    assert ended == {"gate_status": "NOT_SCANNED", "gate_reason": "batch_no_runs", "gate_mode": None, "runs": []}

    for mode in (GateMode.WARN, GateMode.BLOCK):
        visual.repo.save(VisualReport(project_id=world.project.id, execution_id=uuid4(), batch_id="b2", gate_mode=mode))
    mixed = visual.gate_for_batch(world.project.id, "b2", [])
    assert mixed["gate_status"] == "PASS" and mixed["gate_mode"] == "mixed" and len(mixed["runs"]) == 2


@pytest.mark.parametrize("raw, expected", [
    ("2.5", 2.5), ("0", 0.0), ("100", 100.0), ("150", 0.1), ("-1", 0.1), ("abc", 0.1), (None, 0.1),
])
def test_threshold_falls_back_to_the_default_when_invalid(raw, expected):
    # covers: AC-12 (threshold 0 to 100, default 0.1)
    assert VisualRegressionService.threshold({"visual_threshold_percent": raw}) == expected


def test_gate_mode_defaults_to_warn_for_missing_or_unknown_values():
    # covers: AC-12 (gate mode off, warn, or block; default warn)
    assert VisualRegressionService.gate_mode(None) == GateMode.WARN
    assert VisualRegressionService.gate_mode({"visual_gate_mode": "strict"}) == GateMode.WARN
    assert VisualRegressionService.gate_mode({"visual_gate_mode": "block"}) == GateMode.BLOCK


def test_mask_selectors_are_read_from_the_snapshot_and_cleaned():
    # covers: AC-12 (up to 20 selectors)
    snapshot = {"visual_mask_selectors": json.dumps([" .clock ", ".clock", "", "#ad"])}
    assert VisualRegressionService.mask_selectors(snapshot) == [".clock", "#ad"]
    assert VisualRegressionService.mask_selectors({"visual_mask_selectors": "not json"}) == []
    assert VisualRegressionService.mask_selectors({"visual_mask_selectors": {"a": 1}}) == []


def test_clean_mask_selectors_caps_count_and_length():
    # covers: AC-12
    from backend.models.visual import MAX_MASK_SELECTOR_LENGTH, MAX_MASK_SELECTORS, clean_mask_selectors

    many = [f".item-{i}" for i in range(30)]
    assert clean_mask_selectors(many) == many[:MAX_MASK_SELECTORS]
    assert clean_mask_selectors(["x" * (MAX_MASK_SELECTOR_LENGTH + 1), ".ok"]) == [".ok"]
    assert clean_mask_selectors(None) == []


def test_the_global_switch_turns_capture_off_for_every_project(world, tmp_path, offline_visual_store):
    # covers: AC-1, AC-12 (global switch AND project setting)
    from backend.config.settings import VisualConfig

    visual = VisualRegressionService(
        repo=offline_visual_store, storage_root=tmp_path / "s", audit=Audit(),
        settings=SimpleNamespace(visual=VisualConfig(enabled=False)),
    )
    assert not visual.capture_enabled(ON)
    assert visual.runner_settings(ON) is None
    assert visual.process(world.project.id, _result(world.case), {"pages": []}) is None


def test_runner_settings_carry_the_project_masks_and_server_limits(visual):
    # covers: AC-1 (capture settings)
    settings = visual.runner_settings({**ON, "visual_mask_selectors": '[".clock"]'})
    assert settings["enabled"] is True and settings["mask_selectors"] == [".clock"]
    assert (settings["viewport_width"], settings["viewport_height"]) == (1280, 800)
    assert visual.runner_settings({**ON, "visual_enabled": "off"}) is None


@pytest.mark.parametrize("name", [
    "../x.png", "a/b.png", "a\\b.png", ".hidden.png", "x.txt", "x..png", "", None, 42, "a" * 121 + ".png",
])
def test_safe_shot_name_refuses_anything_but_a_plain_png_name(name):
    # covers: AC-13 (image routes serve only recorded, contained file names)
    from backend.services.visual_regression_service import safe_shot_name

    assert safe_shot_name(name) is None


def test_safe_shot_name_accepts_a_recorded_name():
    from backend.services.visual_regression_service import safe_shot_name

    assert safe_shot_name("0a1b2c3d4e5f6789.png") == "0a1b2c3d4e5f6789.png"


def test_baseline_images_are_hidden_from_other_projects(visual, world, tmp_path):
    # covers: AC-13
    _run(visual, world, tmp_path, {"/": png()})
    baseline = visual.baselines(world.project.id)[0]
    assert visual.baseline_image(world.project.id, baseline.id) is not None
    assert visual.baseline_image(uuid4(), baseline.id) is None
    assert visual.baseline_image(world.project.id, uuid4()) is None


def test_deleting_project_files_removes_only_that_project(visual, world, tmp_path):
    _run(visual, world, tmp_path, {"/": png()})
    other = visual.project_dir(uuid4())
    other.mkdir(parents=True)

    visual.delete_project_files(world.project.id)

    assert not visual.project_dir(world.project.id).exists() and other.exists()


def test_relink_moves_a_report_to_the_final_execution_id_without_overwriting(visual, world, tmp_path):
    report = _run(visual, world, tmp_path, {"/": png()})
    taken = _run(visual, world, tmp_path, {"/": png()})
    final_id = uuid4()

    visual.relink_execution(report.execution_id, final_id)
    visual.relink_execution(final_id, taken.execution_id)

    assert visual.repo.get(report.id).execution_id == final_id
    assert visual.repo.get(taken.id).execution_id == taken.execution_id


def test_agent_saves_a_failed_report_when_the_capture_cannot_be_read(visual, world):
    # covers: AC-2 (a capture failure is recorded, never raised)
    def unreadable(result):
        raise OSError("disk gone")

    triaged = []
    agent = VisualRegressionAgent(visual_service=visual, raw_reader=unreadable, triage_runner=triaged.append)
    state = WorkflowState(project_id=world.project.id, execution_results=[_result(world.case)])

    out = agent.run(state)

    report = out.visual_results[0]
    assert report.status == VisualReportStatus.FAILED and compute_gate(report)[0] == GateStatus.NOT_SCANNED
    assert out.execution_results[0].status == ExecutionStatus.PASSED and triaged == []


def test_agent_schedules_triage_only_for_reports_with_changes(visual, world, tmp_path):
    # covers: AC-5 (triage runs after the report is saved, for changed pages)
    _run(visual, world, tmp_path, {"/": png()})
    run_dir = tmp_path / "changed-run"
    raw = _capture(run_dir, {"/": png(color=(0, 0, 0))})
    triaged = []
    agent = VisualRegressionAgent(visual_service=visual, raw_reader=lambda result: raw, triage_runner=triaged.append)

    import backend.services.visual_regression_service as module

    original = module.run_dir_for
    module.run_dir_for = lambda result=None, report=None: run_dir
    try:
        out = agent.run(WorkflowState(project_id=world.project.id, execution_results=[_result(world.case)]))
    finally:
        module.run_dir_for = original

    assert triaged == [out.visual_results[0].id]
    assert any("1 changed" in line for line in out.logs)


def test_json_store_round_trips_and_keeps_one_active_baseline(tmp_path):
    store = JsonVisualRepository(tmp_path / "visual.json")
    project = uuid4()
    from backend.models.visual import VisualBaseline

    first, created = store.adopt_baseline(VisualBaseline(project_id=project, path_key="/", viewport="1280x800", image_file="a.png"))
    again, created_again = store.adopt_baseline(VisualBaseline(project_id=project, path_key="/", viewport="1280x800", image_file="b.png"))
    assert created and not created_again and again.id == first.id
    second = store.promote_baseline(VisualBaseline(project_id=project, path_key="/", viewport="1280x800", image_file="c.png"))
    assert second.version == 2
    assert [b.version for b in JsonVisualRepository(tmp_path / "visual.json").list_baselines(project)] == [2]
    assert store.delete_for_project(project) == 2


def test_postgres_store_round_trips(tmp_path, monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    import backend.repository.postgres_visual_repository as module
    from backend.database.db import Base
    from backend.database.db_models import ProjectDB
    from backend.models.visual import VisualBaseline

    engine = create_engine(f"sqlite:///{tmp_path / 'visual.db'}")
    ours = ("visual_reports", "visual_baselines")
    tables = [Base.metadata.tables[name] for name in ("users", "projects", "releases", *ours)]
    saved = {t.name: set(t.indexes) for t in tables if t.name not in ours}
    for table in tables:
        if table.name not in ours:
            table.indexes.clear()
    try:
        Base.metadata.create_all(engine, tables=tables)
    finally:
        for table in tables:
            if table.name in saved:
                table.indexes.update(saved[table.name])
    # Spec 0022: stores take their session from data_session(); point it at this engine.
    from backend.database import request_session

    monkeypatch.setattr(request_session, "_session_factory", sessionmaker(bind=engine))
    project_id = uuid4()
    with sessionmaker(bind=engine)() as session:
        session.add(ProjectDB(id=project_id, name="p", description="d"))
        session.commit()

    store = module.PostgresVisualRepository()
    report = VisualReport(project_id=project_id, execution_id=uuid4(), viewport="1280x800")
    store.save(report)
    assert store.get_by_execution(report.execution_id).id == report.id
    assert store.list_reports(project_id)[1] == 1

    base = dict(project_id=project_id, path_key="/", viewport="1280x800")
    first, created = store.adopt_baseline(VisualBaseline(image_file="a.png", **base))
    _, created_again = store.adopt_baseline(VisualBaseline(image_file="b.png", **base))
    assert created and not created_again
    second = store.promote_baseline(VisualBaseline(image_file="c.png", **base))
    assert second.version == 2 and store.get_active_baseline(project_id, "/", "1280x800").id == second.id
    assert store.revert_baseline(project_id, "/", "1280x800").id == first.id
    assert store.delete_for_project(project_id) == 3


# ---------------------------------------------------------------- agent and graph


def test_agent_builds_one_report_per_captured_result(visual, world, tmp_path):
    run_dir = tmp_path / "agent-run"
    raw = _capture(run_dir, {"/": png()})
    triaged = []
    agent = VisualRegressionAgent(
        visual_service=visual,
        raw_reader=lambda result: raw,
        triage_runner=triaged.append,
    )
    other_case = SimpleNamespace(id=uuid4())
    on, off = _result(world.case), _result(other_case, {**ON, "visual_enabled": "false"})
    state = WorkflowState(project_id=world.project.id, execution_results=[on, off])

    import backend.services.visual_regression_service as module

    original = module.run_dir_for
    module.run_dir_for = lambda result=None, report=None: run_dir
    try:
        out = agent.run(state)
        again = agent.run(out)
    finally:
        module.run_dir_for = original
    assert [r.execution_id for r in out.visual_results] == [on.id]
    assert len(again.visual_results) == 1 and triaged == []
    assert any("not captured" in line for line in out.logs)


def test_agent_reports_only_the_rerun_after_self_healing(visual, world, tmp_path, monkeypatch):
    """A heal rerun reuses the test case's run folder, so the replaced result's
    own capture is gone. Only the latest result per test case gets a report."""
    import backend.agents.visual_regression_agent as agent_module
    import backend.services.visual_regression_service as module

    run_dir = tmp_path / "agent-run"
    _capture(run_dir, {"/": png()})
    monkeypatch.setattr(module, "run_dir_for", lambda result=None, report=None: run_dir)
    monkeypatch.setattr(agent_module, "run_dir_for", lambda result=None, report=None: run_dir)

    failed = _result(world.case, status=ExecutionStatus.FAILED)
    rerun = _result(world.case, heal_rerun_of=failed.id)
    state = WorkflowState(project_id=world.project.id, execution_results=[failed, rerun])

    out = VisualRegressionAgent(visual_service=visual, triage_runner=lambda report_id: None).run(state)

    assert [r.execution_id for r in out.visual_results] == [rerun.id]
    assert out.visual_results[0].counts["new"] == 1
    assert visual.report_for_execution(world.project.id, failed.id) is None


def test_agent_skips_without_results_or_project(visual, world):
    agent = VisualRegressionAgent(visual_service=visual, raw_reader=lambda r: None)
    assert agent.run(WorkflowState()).visual_results == []
    assert "skipped" in agent.run(WorkflowState(execution_results=[_result(world.case)])).logs[-1]


def test_graph_runs_visual_regression_after_accessibility():
    from backend.graph.workflow import build_graph

    edges = {(e.source, e.target) for e in build_graph().get_graph().edges}
    assert ("accessibility_agent", "visual_regression_agent") in edges
    assert ("visual_regression_agent", "bug_reporting_agent") in edges


# ---------------------------------------------------------------- settings, snapshot, runner (AC-1, AC-12)


def test_snapshot_freezes_the_visual_settings(world, repo):
    from backend.services.project_configuration import capture_project_snapshot

    project = world.project
    project.visual_enabled = True
    project.visual_gate_mode = "block"
    project.visual_threshold_percent = 2.5
    project.visual_mask_selectors = [".clock"]
    snapshot = capture_project_snapshot(project)
    assert snapshot["visual_enabled"] == "true" and snapshot["visual_gate_mode"] == "block"
    assert snapshot["visual_threshold_percent"] == "2.5" and json.loads(snapshot["visual_mask_selectors"]) == [".clock"]
    assert all(isinstance(v, str) for v in snapshot.values())

    service = VisualRegressionService()
    assert service.threshold(snapshot) == 2.5 and service.mask_selectors(snapshot) == [".clock"]
    assert service.runner_settings(snapshot)["mask_selectors"] == [".clock"]
    assert service.runner_settings({**snapshot, "visual_enabled": "false"}) is None


def test_runner_env_turns_capture_on_and_extends_the_timeout():
    from backend.services.playwright_runner import PlaywrightRunner

    assert PlaywrightRunner._visual_env(None) == {"VISUAL_CAPTURE": "0"}
    env = PlaywrightRunner._visual_env({
        "enabled": True, "viewport_width": 1280, "viewport_height": 800, "max_pages": 5,
        "page_budget_ms": 12000, "mask_selectors": [".ad"],
    })
    assert env["VISUAL_CAPTURE"] == "1" and env["VISUAL_BUDGET_MS"] == "12000"
    assert json.loads(env["VISUAL_MASKS"]) == [".ad"]
    assert PlaywrightRunner._visual_env({"enabled": True}) == {"VISUAL_CAPTURE": "0"}


def test_project_update_validates_and_cleans_the_visual_settings(world):
    from backend.main import app

    client = TestClient(app)
    base = f"/api/v1/projects/{world.project.id}"
    ok = client.put(base, json={
        "name": "Shop", "framework": "playwright", "target_url": "https://shop.example.test",
        "visual_enabled": True, "visual_gate_mode": "block", "visual_threshold_percent": 1.5,
        "visual_mask_selectors": [" .clock ", ".clock", ""],
    })
    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert body["visual_enabled"] is True and body["visual_gate_mode"] == "block"
    assert body["visual_threshold_percent"] == 1.5 and body["visual_mask_selectors"] == [".clock"]
    assert client.put(base, json={"name": "Shop", "visual_gate_mode": "strict"}).status_code == 422
    assert client.put(base, json={"name": "Shop", "visual_threshold_percent": 101}).status_code == 422


# ---------------------------------------------------------------- batch and workspace paths


def test_apply_visual_triages_only_changed_reports(visual, world, tmp_path):
    from backend.services.execution_service import ExecutionService

    service = ExecutionService(visual_service=visual)
    tasks = []
    background = SimpleNamespace(add_task=lambda fn, *args: tasks.append((fn, args)))
    run_dir = tmp_path / "ws"
    raw = _capture(run_dir, {"/": png()})

    import backend.services.visual_regression_service as module

    original = module.run_dir_for
    module.run_dir_for = lambda result=None, report=None: run_dir
    try:
        first = service.apply_visual(world.project.id, _result(world.case), raw, background_tasks=background)
        assert first.counts["new"] == 1 and tasks == []
        _capture(run_dir, {"/": png(color=(0, 0, 0))})
        changed = service.apply_visual(world.project.id, _result(world.case), json.loads((run_dir / "visual.json").read_text()),
                                       background_tasks=background)
    finally:
        module.run_dir_for = original
    assert changed.counts["changed"] == 1 and tasks[0][1] == (changed.id,)
    assert ExecutionService._echoed_visual_decision({"visual_settings": {"enabled": False}}) is False
    assert ExecutionService._echoed_visual_decision({}) is None


# ---------------------------------------------------------------- routes (AC-6, AC-8, AC-13)


@pytest.fixture
def api(world, visual):
    from backend.main import app, get_visual_service

    app.dependency_overrides[get_visual_service] = lambda: visual
    yield SimpleNamespace(client=TestClient(app), service=visual, **vars(world))
    app.dependency_overrides.pop(get_visual_service, None)


def test_execution_route_review_routes_and_gate(api, repo, tmp_path):
    base = f"/api/v1/projects/{api.project.id}"
    first, second = _result(api.case), _result(api.case)
    repo.save_execution_result(api.project.id, first)
    repo.save_execution_result(api.project.id, second)
    for result, image in ((first, png()), (second, png(color=(0, 0, 0)))):
        run_dir = tmp_path / str(result.id)
        api.service.process(api.project.id, result, _capture(run_dir, {"/": image}), run_dir=run_dir)

    body = api.client.get(f"{base}/executions/{second.id}/visual").json()
    assert body["gate_status"] == "WARN" and body["pages"][0]["status"] == "changed"
    report_id, page_id = body["id"], body["pages"][0]["page_id"]

    for kind in ("current", "diff", "baseline"):
        image = api.client.get(f"{base}/visual/reports/{report_id}/images/{kind}/{page_id}")
        assert image.status_code == 200 and image.headers["content-type"] == "image/png"
    assert api.client.get(f"{base}/visual/reports/{report_id}/images/current/..%2Fx").status_code == 404
    assert api.client.get(f"{base}/visual/reports/{report_id}/images/secret/{page_id}").status_code == 422

    gate = api.client.get(f"{base}/visual/gate", params={"execution_id": str(second.id)}).json()
    assert gate["gate_status"] == "WARN"
    assert api.client.get(f"{base}/visual/gate").status_code == 422
    assert api.client.get(f"{base}/visual/gate", params={"execution_id": str(second.id), "batch_id": "x"}).status_code == 422

    approved = api.client.post(f"{base}/visual/reports/{report_id}/pages/{page_id}/approve")
    assert approved.status_code == 200 and approved.json()["gate_status"] == "PASS"
    assert api.client.get(f"{base}/visual/gate", params={"execution_id": str(second.id)}).json()["gate_status"] == "PASS"
    assert api.client.post(f"{base}/visual/reports/{report_id}/pages/missing/approve").status_code == 404

    baselines = api.client.get(f"{base}/visual/baselines").json()["items"]
    assert [b["version"] for b in baselines] == [2]
    assert api.client.get(f"{base}/visual/baselines/{baselines[0]['id']}/image").status_code == 200
    assert api.client.post(f"{base}/visual/baselines/{baselines[0]['id']}/revert").json()["version"] == 1

    listing = api.client.get(f"{base}/visual/reports").json()
    assert listing["total"] == 2 and "pages" not in listing["items"][0]


def test_routes_hide_other_projects(api, repo, tmp_path):
    other = repo.create_project("Other", "", framework="playwright", target_url="https://other.example.test")
    result = _result(api.case)
    repo.save_execution_result(api.project.id, result)
    report = api.service.process(api.project.id, result, _capture(tmp_path / "r", {"/": png()}), run_dir=tmp_path / "r")
    assert api.client.get(f"/api/v1/projects/{other.id}/visual/reports/{report.id}").status_code == 404
    assert api.client.get(f"/api/v1/projects/{other.id}/executions/{result.id}/visual").status_code == 404


def test_capture_settings_route_needs_the_workspace_secret(api, webhook_headers):
    route = "/api/v1/visual/capture-settings"
    assert api.client.get(route, params={"project_id": str(api.project.id)}).status_code in (401, 403)
    body = api.client.get(route, params={"project_id": str(api.project.id)}, headers=webhook_headers()).json()
    assert body["enabled"] is False and body["viewport_width"] == 1280 and "webhook_payload_max_bytes" in body
    assert api.client.get(route, params={"project_id": str(uuid4())}, headers=webhook_headers()).status_code == 404
