"""
Visual regression processing, review, and gates (spec 0013).

`VisualRegressionService.process` turns the raw capture of one run
(`visual.json` plus `visual-shots/*.png` in the run folder) into a stored
`VisualReport`:
- A page with no active baseline is adopted as version 1 (`NEW`).
- Otherwise it is compared with its baseline (`UNCHANGED` or `CHANGED`).

Graph runs call it through `VisualRegressionAgent`. Batch runs, the workspace
webhook, and standalone checks call it directly.

A capture or processing error never changes a run's functional result:
`process` never raises, and the worst case is a saved report with
`status=failed`. Images are kept as run files (spec 0026), because the next run
of the same test case reuses the run folder. Images from before that are read
from their old folder under `visual.storage_dir`.
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import threading
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID, uuid4

from backend.models.accessibility import GateMode, GateStatus
from backend.models.visual import (
    GATE_REASON_DISABLED,
    GATE_REASON_NO_REPORT,
    VisualBaseline,
    VisualPageResult,
    VisualPageStatus,
    VisualRegion,
    VisualReport,
    VisualReportStatus,
    VisualReview,
    VisualSource,
    VisualVerdict,
    clean_mask_selectors,
    compute_gate,
    page_hash,
    worst_gate,
)
from backend.models.run_file import (
    KIND_VISUAL_BASELINE, KIND_VISUAL_CURRENT, KIND_VISUAL_DIFF, OWNER_VISUAL_BASELINE, OWNER_VISUAL_REPORT,
    RunFile, RunFileState,
)
from backend.services import visual_diff
from backend.services.file_storage import StorageObjectMissing, StorageUnavailable
from backend.services.run_file_service import RunFileService

logger = logging.getLogger(__name__)

VISUAL_FILE_NAME = "visual.json"
SHOT_DIR = "visual-shots"
DEFAULT_THRESHOLD = 0.1
REPO_ROOT = Path(__file__).resolve().parents[2]
# Tests point every service at a temporary folder through this.
DEFAULT_STORAGE_OVERRIDE: Path | None = None
GATE_REASON_BATCH_RUNNING = "batch_running"
GATE_REASON_BATCH_NO_RUNS = "batch_no_runs"
_SHOT_NAME = re.compile(r"^[A-Za-z0-9_-][A-Za-z0-9_.-]{0,119}\.png$")
_SKIP_ERRORS = {"budget", "requires_login"}
_REVIEWABLE = (VisualPageStatus.CHANGED, VisualPageStatus.NEW)
IMAGE_KINDS = ("current", "diff", "baseline")
_FILE_KINDS = {"current": KIND_VISUAL_CURRENT, "diff": KIND_VISUAL_DIFF}


class VisualReviewError(Exception):
    """A review action that does not apply (404 or 409 at the route), or whose
    image can't be read (`IMAGE_EXPIRED`, or a 503 `STORAGE_UNAVAILABLE`)."""

    def __init__(self, message: str, status_code: int = 409, code: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.code = code


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def safe_shot_name(name) -> str | None:
    if not isinstance(name, str) or ".." in name or not _SHOT_NAME.match(name):
        return None
    return name


def read_visual_file(run_dir: Path) -> dict | None:
    """The raw capture a runner wrote to its run folder; None when missing or unreadable."""
    path = Path(run_dir) / VISUAL_FILE_NAME
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def run_dir_for(execution_result=None, report: VisualReport | None = None) -> Path:
    """The runner's folder for a run (its test case id) or a standalone check."""
    from backend.services.playwright_runner import ARTIFACTS_ROOT

    if report is not None and report.source == VisualSource.SCAN:
        return ARTIFACTS_ROOT / f"visual_scan_{report.id}"
    test_case_id = getattr(execution_result, "test_case_id", None) or (report.test_case_id if report else None)
    return ARTIFACTS_ROOT / str(test_case_id)


def _default_audit(project_id: UUID, user_id: UUID | None, action: str, changes: dict, **feed) -> None:
    from backend.database.request_session import data_session
    from backend.services.audit_service import log_audit

    with data_session() as db:
        try:
            log_audit(db, user_id, project_id, action, "VISUAL", changes, **feed)
        except Exception:
            db.rollback()
            raise


def _snapshot_value(snapshot: dict | None, key: str):
    return (snapshot or {}).get(key)


def _truthy(value, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() not in ("false", "0", "no", "off", "")


class VisualRegressionService:
    _review_lock = threading.RLock()

    def __init__(self, repo=None, settings=None, triage=None, storage_root: Path | None = None, audit=None,
                 run_files: RunFileService | None = None):
        self._repo = repo
        self.audit = audit or _default_audit
        self._settings = settings
        self._triage = triage
        self._storage_root = Path(storage_root) if storage_root else None
        self.run_files = run_files or RunFileService()

    # ------------------------------------------------------------ dependencies

    @property
    def repo(self):
        if self._repo is None:
            from backend.repository.visual_repository import get_visual_repository

            self._repo = get_visual_repository()
        return self._repo

    @property
    def settings(self):
        if self._settings is None:
            from backend.config.settings import get_settings

            self._settings = get_settings()
        return self._settings

    @property
    def config(self):
        return self.settings.visual

    @property
    def triage(self):
        if self._triage is None:
            from backend.services.visual_triage_service import VisualTriageService

            self._triage = VisualTriageService(settings=self.settings)
        return self._triage

    @property
    def storage_root(self) -> Path:
        if self._storage_root is None and DEFAULT_STORAGE_OVERRIDE is not None:
            self._storage_root = Path(DEFAULT_STORAGE_OVERRIDE)
        if self._storage_root is None:
            path = Path(self.config.storage_dir)
            self._storage_root = path if path.is_absolute() else REPO_ROOT / path
        return self._storage_root

    # ------------------------------------------------------------ settings

    def capture_enabled(self, project_config: dict | None) -> bool:
        """AC-1, AC-12: the global switch AND the project's `visual_enabled` (off by default)."""
        try:
            enabled = self.config.enabled
        except Exception:
            return False
        return enabled and _truthy(_snapshot_value(project_config, "visual_enabled"), False)

    @staticmethod
    def gate_mode(project_config: dict | None) -> GateMode:
        try:
            return GateMode(_snapshot_value(project_config, "visual_gate_mode") or GateMode.WARN)
        except ValueError:
            return GateMode.WARN

    @staticmethod
    def threshold(project_config: dict | None) -> float:
        try:
            value = float(_snapshot_value(project_config, "visual_threshold_percent"))
        except (TypeError, ValueError):
            return DEFAULT_THRESHOLD
        return value if 0.0 <= value <= 100.0 else DEFAULT_THRESHOLD

    @staticmethod
    def mask_selectors(project_config: dict | None) -> list[str]:
        value = _snapshot_value(project_config, "visual_mask_selectors")
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except ValueError:
                value = []
        return clean_mask_selectors(value if isinstance(value, list) else [])

    def runner_settings(self, project_config: dict | None) -> dict | None:
        """The capture settings a runner uses for a run, from its snapshot; None when off."""
        try:
            if not self.capture_enabled(project_config):
                return None
            return {
                "enabled": True,
                "mask_selectors": self.mask_selectors(project_config),
                "viewport_width": self.config.viewport_width,
                "viewport_height": self.config.viewport_height,
                "max_pages": self.config.max_pages,
                "page_budget_ms": self.config.page_budget_ms,
            }
        except Exception:
            logger.exception("Visual capture settings could not be read")
            return None

    def capture_settings(self, project) -> dict:
        """The capture settings a runner needs, from the project's current values."""
        from backend.services.project_configuration import capture_project_snapshot

        snapshot = capture_project_snapshot(project, require_ready=False)
        return {
            "enabled": self.capture_enabled(snapshot),
            "gate_mode": self.gate_mode(snapshot).value,
            "threshold_percent": self.threshold(snapshot),
            "mask_selectors": self.mask_selectors(snapshot),
            "viewport_width": self.config.viewport_width,
            "viewport_height": self.config.viewport_height,
            "max_pages": self.config.max_pages,
            "page_budget_ms": self.config.page_budget_ms,
        }

    # ------------------------------------------------------------ storage

    def _keep_image(self, report: VisualReport, kind: str, name: str, data: bytes) -> None:
        """Never raises: a page without its image still has its result (spec 0026, AC-8)."""
        try:
            self.run_files.store(report.project_id, OWNER_VISUAL_REPORT, report.id, kind, name, data)
        except Exception as exc:
            logger.warning(
                "Could not keep a visual image: report_id=%s kind=%s file=%s error=%s",
                report.id, kind, name, type(exc).__name__,
            )

    def _keep_baseline(self, baseline: VisualBaseline, data: bytes) -> None:
        """Kept before the baseline is saved, so an active baseline always has its image."""
        self.run_files.store(
            baseline.project_id, OWNER_VISUAL_BASELINE, baseline.id, KIND_VISUAL_BASELINE, baseline.image_file, data,
            expires=False,
        )

    def _baseline_row(self, baseline: VisualBaseline) -> RunFile | None:
        return self.run_files.find(OWNER_VISUAL_BASELINE, baseline.id, KIND_VISUAL_BASELINE, baseline.image_file)

    def _retire_baseline(self, baseline: VisualBaseline) -> None:
        """Its image expires, counted from now (spec 0026, AC-14). Never raises:
        at worst the image stays."""
        try:
            file = self._baseline_row(baseline)
            if file is not None:
                self.run_files.expire_after_retention(file)
        except Exception as exc:
            logger.warning("Could not expire a baseline: baseline_id=%s error=%s", baseline.id, type(exc).__name__)

    def read_image(self, found: RunFile | Path | None) -> bytes:
        """The bytes behind `image` or `baseline_image`. Raises StorageObjectMissing
        when the image is gone and StorageUnavailable when it can't be fetched now."""
        if isinstance(found, Path):
            return found.read_bytes()
        if found is None or self.run_files.state(found) != RunFileState.AVAILABLE:
            raise StorageObjectMissing("image")
        if self.run_files.local_copy(found) is None:
            from backend.database.request_session import end_request_session

            end_request_session()  # the download may be slow (spec 0022)
        return self.run_files.read(found)

    # The folders below hold only images from before spec 0026.

    def project_dir(self, project_id: UUID) -> Path:
        return self.storage_root / str(project_id)

    def report_dir(self, report: VisualReport) -> Path:
        return self.project_dir(report.project_id) / "reports" / str(report.id)

    def baseline_path(self, baseline: VisualBaseline) -> Path:
        return self.project_dir(baseline.project_id) / "baselines" / baseline.image_file

    def delete_project_files(self, project_id: UUID) -> None:
        folder = self.project_dir(project_id)
        try:
            if folder.resolve().parent == self.storage_root.resolve() and folder.exists():
                shutil.rmtree(folder)
        except OSError:
            logger.exception("Visual files could not be removed: project_id=%s", project_id)

    # ------------------------------------------------------------ processing

    def process(
        self,
        project_id: UUID,
        execution_result=None,
        raw: dict | None = None,
        *,
        project_config: dict | None = None,
        source: VisualSource = VisualSource.EXECUTION,
        enabled: bool | None = None,
        base: VisualReport | None = None,
        run_dir: Path | None = None,
    ) -> VisualReport | None:
        """Builds and saves the report of one run. Never raises.

        Returns None when capture is off for the run: no report is saved, so
        the gate reads `NOT_SCANNED` with `no_report`. `base` is a standalone
        check's queued report, which the result replaces."""
        snapshot = project_config
        if snapshot is None and execution_result is not None:
            snapshot = getattr(execution_result, "project_config_snapshot", None)
        if enabled is None:
            enabled = self.capture_enabled(snapshot)
        if not enabled:
            return None

        report = VisualReport(
            project_id=project_id,
            source=source,
            gate_mode=self.gate_mode(snapshot),
            threshold_percent=self.threshold(snapshot),
        )
        if base is not None:
            report.id = base.id
            report.created_at = base.created_at
            report.created_by = base.created_by
            report.login_status = base.login_status
        if execution_result is not None:
            report.execution_id = execution_result.id
            report.test_case_id = execution_result.test_case_id
            batch = getattr(execution_result, "batch_id", None)
            report.batch_id = str(batch) if batch else None
            # A retried run or webhook replaces the same report (and its images).
            try:
                existing = self.repo.get_by_execution(execution_result.id)
            except Exception:
                existing = None
            if existing is not None:
                report.id, report.created_at = existing.id, existing.created_at

        try:
            report.viewport = self.config.viewport
            if not isinstance(raw, dict):
                self._mark_failed(report)
            else:
                folder = Path(run_dir) if run_dir else run_dir_for(execution_result, report)
                self._fill(report, raw, folder / SHOT_DIR)
                if raw.get("status") == "failed":
                    self._mark_failed(report, str(raw.get("error") or "capture_error"))
        except Exception:
            logger.exception("Visual report processing failed: project_id=%s", project_id)
            self._mark_failed(report)

        report.recount()
        report.finished_at = _utc_now()
        return self._save(report)

    @staticmethod
    def _mark_failed(report: VisualReport, error: str = "capture_error") -> None:
        report.status = VisualReportStatus.FAILED
        report.error = error[:50]

    def _fill(self, report: VisualReport, raw: dict, shots: Path) -> None:
        viewport = str(raw.get("viewport") or report.viewport)
        report.viewport = viewport
        report.truncated = bool(raw.get("truncated"))
        if raw.get("login_status"):
            report.login_status = str(raw["login_status"])[:20]
        seen: set[str] = set()
        for item in (raw.get("pages") or [])[: max(self.config.max_pages, 1) * 2]:
            if not isinstance(item, dict):
                continue
            path_key = str(item.get("path_key") or item.get("url") or "")[:2048]
            if not path_key or path_key in seen:
                continue
            seen.add(path_key)
            report.pages.append(self._page(report, viewport, path_key, item, shots))

    def _page(self, report: VisualReport, viewport: str, path_key: str, item: dict, shots: Path) -> VisualPageResult:
        page = VisualPageResult(path_key=path_key, url=str(item.get("url") or "")[:2048], status=VisualPageStatus.ERROR)
        error = item.get("error")
        if error:
            page.error = str(error)[:50]
            page.status = VisualPageStatus.SKIPPED if error in _SKIP_ERRORS else VisualPageStatus.ERROR
            return page

        name = safe_shot_name(item.get("file"))
        source = (shots / name) if name else None
        if source is None or not source.is_file():
            page.error = "missing_file"
            return page
        current = source.read_bytes()
        page.width, page.height = visual_diff.image_size(current)
        page.current_file = f"{page.page_id}.png"
        self._keep_image(report, KIND_VISUAL_CURRENT, page.current_file, current)

        baseline = self.repo.get_active_baseline(report.project_id, path_key, viewport)
        if baseline is None:
            candidate = VisualBaseline(
                project_id=report.project_id, path_key=path_key, url=page.url, viewport=viewport,
                image_file=f"{uuid4()}.png", width=page.width, height=page.height,
                source_report_id=report.id, approved_by=None,
            )
            try:
                self._keep_baseline(candidate, current)
            except Exception as exc:
                logger.warning("Could not keep a baseline: report_id=%s error=%s", report.id, type(exc).__name__)
                page.error = "baseline_not_saved"
                return page
            baseline, created = self.repo.adopt_baseline(candidate)
            if created:
                self.run_files.queue_uploads(baseline.id, OWNER_VISUAL_BASELINE)
                page.status = VisualPageStatus.NEW
                page.baseline_id, page.baseline_version = baseline.id, baseline.version
                return page
            # Another run adopted the page first: compare against its baseline.
            self._drop_candidate(candidate)

        page.baseline_id, page.baseline_version = baseline.id, baseline.version
        # Never adopt a new baseline because the old one can't be read (spec 0026, AC-14).
        try:
            approved = self.read_image(self._baseline_file(baseline))
        except StorageUnavailable:
            page.error = "baseline_unavailable"
            return page
        except (StorageObjectMissing, OSError):
            page.error = "baseline_missing"
            return page
        diff = visual_diff.compare(
            approved, current,
            pixel_tolerance=self.config.pixel_tolerance,
            threshold_percent=report.threshold_percent,
            max_regions=self.config.max_regions,
        )
        page.changed_ratio = round(diff.changed_ratio, 6)
        page.size_changed = diff.size_changed
        if not diff.changed:
            page.status = VisualPageStatus.UNCHANGED
            return page
        page.status = VisualPageStatus.CHANGED
        page.review = VisualReview.PENDING
        page.regions = [VisualRegion(**region) for region in diff.regions]
        if diff.diff_png:
            page.diff_file = f"{page.page_id}.png"
            self._keep_image(report, KIND_VISUAL_DIFF, page.diff_file, diff.diff_png)
        return page

    def _drop_candidate(self, candidate: VisualBaseline) -> None:
        try:
            file = self._baseline_row(candidate)
            if file is not None:
                self.run_files.expire_now(file)
        except Exception as exc:
            logger.warning("Could not drop an unused baseline: error=%s", type(exc).__name__)

    def _save(self, report: VisualReport) -> VisualReport:
        try:
            self.repo.save(report)
        except Exception:
            logger.exception("Visual report could not be saved: execution_id=%s", report.execution_id)
            return report
        self.run_files.queue_uploads(report.id, OWNER_VISUAL_REPORT)
        return report

    def relink_execution(self, old_id: UUID, new_id: UUID) -> None:
        """Point a run's report at its final execution id (queued runs keep the client's id)."""
        if old_id == new_id:
            return
        try:
            report = self.repo.get_by_execution(old_id)
            if report is None or self.repo.get_by_execution(new_id) is not None:
                return
            report.execution_id = new_id
            self.repo.save(report)
        except Exception:
            logger.exception("Visual report could not be relinked: %s -> %s", old_id, new_id)

    # ------------------------------------------------------------ AI triage

    def triage_saved(self, report_id: UUID) -> VisualReport | None:
        """AC-5: vision LLM verdicts for the largest changes. Never raises, never
        changes a page's status or the gate."""
        try:
            if not self.config.ai_triage or self.config.max_llm_pages <= 0:
                return None
            report = self.repo.get(report_id)
            if report is None:
                return None
            pending = sorted(
                (p for p in report.pages if p.status == VisualPageStatus.CHANGED and p.ai_verdict is None),
                key=lambda p: p.changed_ratio, reverse=True,
            )[: self.config.max_llm_pages]
            if not pending:
                return report
            verdicts = {}
            for page in pending:
                verdicts[page.page_id] = self._triage_page(report, page)
            # Reread under the review lock, so a review made meanwhile is kept.
            with self._review_lock:
                fresh = self.repo.get(report_id) or report
                for page in fresh.pages:
                    if page.page_id in verdicts:
                        page.ai_verdict, page.ai_summary = verdicts[page.page_id]
                self.repo.save(fresh)
            return fresh
        except Exception:
            logger.exception("Visual triage failed: report_id=%s", report_id)
            return None

    def _triage_page(self, report: VisualReport, page: VisualPageResult) -> tuple[VisualVerdict, str]:
        try:
            baseline = self.repo.get_baseline(page.baseline_id) if page.baseline_id else None
            current = self._report_image(report, page, "current")
            if baseline is None or current is None:
                return VisualVerdict.UNKNOWN, ""
            regions = [r.model_dump() for r in page.regions]
            images = [
                visual_diff.crop_for_triage(self.read_image(self._baseline_file(baseline)), regions),
                visual_diff.crop_for_triage(self.read_image(current), regions),
            ]
            diff = self._report_image(report, page, "diff")
            if diff is not None:
                images.append(visual_diff.crop_for_triage(self.read_image(diff), regions))
            result = self.triage.triage(page, images)
            return result.verdict, result.summary[:1000]
        except Exception:
            logger.exception("Visual triage of one page failed: report_id=%s page=%s", report.id, page.page_id)
            return VisualVerdict.UNKNOWN, ""

    # ------------------------------------------------------------ review

    def approve(self, project_id: UUID, report_id: UUID, page_id: str, user_id: UUID | None) -> VisualReport:
        """AC-6: the page's current capture becomes the next baseline version."""
        report, page = self._reviewable(project_id, report_id, page_id)
        captures = self._captures(report, [page])
        with self._review_lock:
            report, page = self._reviewable(project_id, report_id, page_id)
            self._approve_page(report, page, user_id, captures)
            self.repo.save(report)
        self._audit(project_id, user_id, "APPROVE", report, [page.path_key])
        return report

    def approve_all(self, project_id: UUID, report_id: UUID, user_id: UUID | None) -> VisualReport:
        report = self._succeeded(project_id, report_id)
        captures = self._captures(report, [p for p in report.pages if p.review == VisualReview.PENDING])
        with self._review_lock:
            report = self._succeeded(project_id, report_id)
            approved = []
            for page in report.pages:
                if page.page_id in captures and page.review == VisualReview.PENDING:
                    self._approve_page(report, page, user_id, captures)
                    approved.append(page.path_key)
            self.repo.save(report)
        if approved:
            self._audit(project_id, user_id, "APPROVE", report, approved, approve_all=True)
        return report

    def reject(self, project_id: UUID, report_id: UUID, page_id: str, user_id: UUID | None) -> VisualReport:
        """AC-6: the baseline stays, and the page keeps failing the gate."""
        with self._review_lock:
            report, page = self._reviewable(project_id, report_id, page_id)
            if page.status != VisualPageStatus.CHANGED:
                raise VisualReviewError("Only a changed page can be rejected")
            page.review = VisualReview.REJECTED
            page.reviewed_by, page.reviewed_at = user_id, _utc_now()
            self.repo.save(report)
        self._audit(project_id, user_id, "REJECT", report, [page.path_key])
        return report

    def _audit(
        self, project_id, user_id, action: str, report: VisualReport, pages: list[str], *, approve_all: bool = False,
    ) -> None:
        from backend.services.activity_feed import visual_feed

        try:
            self.audit(project_id, user_id, action, {
                "entity": "visual_review", "report_id": str(report.id), "pages": pages[:50],
            }, **visual_feed(action, pages, approve_all=approve_all))
        except Exception:
            logger.exception("Recording the visual review audit entry failed: report_id=%s", report.id)

    def _succeeded(self, project_id: UUID, report_id: UUID) -> VisualReport:
        report = self.report(project_id, report_id)
        if report is None:
            raise VisualReviewError("Visual report not found", 404)
        if report.status != VisualReportStatus.SUCCEEDED:
            raise VisualReviewError("Only a finished visual report can be reviewed")
        return report

    def _reviewable(self, project_id, report_id, page_id) -> tuple[VisualReport, VisualPageResult]:
        report = self._succeeded(project_id, report_id)
        page = report.page(page_id)
        if page is None:
            raise VisualReviewError("Page not found in this report", 404)
        if page.status not in _REVIEWABLE:
            raise VisualReviewError("Only a changed or new page can be reviewed")
        return report, page

    def _captures(self, report: VisualReport, pages: list[VisualPageResult]) -> dict[str, bytes]:
        """The captures of the changed pages, by page id. Read before the review
        lock and before any page is approved, because storage can be slow or fail."""
        captures = {}
        for page in pages:
            if page.status != VisualPageStatus.CHANGED:
                continue
            try:
                captures[page.page_id] = self.read_image(self._report_image(report, page, "current"))
            except StorageUnavailable:
                raise VisualReviewError(
                    "File storage can't be reached. Try again in a few minutes.", 503, "STORAGE_UNAVAILABLE",
                ) from None
            except (StorageObjectMissing, OSError):
                raise VisualReviewError(
                    "The capture of this page is no longer available", code="IMAGE_EXPIRED",
                ) from None
        return captures

    def _approve_page(
        self, report: VisualReport, page: VisualPageResult, user_id: UUID | None, captures: dict[str, bytes],
    ) -> None:
        if page.status == VisualPageStatus.CHANGED:
            if page.page_id not in captures:
                raise VisualReviewError("This page was captured again. Reload the report and try again.")
            baseline = VisualBaseline(
                project_id=report.project_id, path_key=page.path_key, url=page.url, viewport=report.viewport,
                image_file=f"{uuid4()}.png", width=page.width, height=page.height,
                source_report_id=report.id, approved_by=user_id, approved_at=_utc_now(),
            )
            replaced = self.repo.get_active_baseline(report.project_id, page.path_key, report.viewport)
            self._keep_baseline(baseline, captures[page.page_id])
            self.repo.promote_baseline(baseline)
            if replaced is not None:
                self._retire_baseline(replaced)
            self.run_files.queue_uploads(baseline.id, OWNER_VISUAL_BASELINE)
        page.review = VisualReview.APPROVED
        page.reviewed_by, page.reviewed_at = user_id, _utc_now()

    def baselines(self, project_id: UUID, active_only: bool = True) -> list[VisualBaseline]:
        return self.repo.list_baselines(project_id, active_only=active_only)

    def revert_baseline(self, project_id: UUID, baseline_id: UUID, user_id: UUID | None = None) -> VisualBaseline:
        with self._review_lock:
            baseline = self.repo.get_baseline(baseline_id)
            if baseline is None or baseline.project_id != project_id:
                raise VisualReviewError("Baseline not found", 404)
            if not baseline.active:
                raise VisualReviewError("Only the active baseline can be reverted")
            older = [
                b for b in self.repo.list_baselines(project_id, active_only=False, path_key=baseline.path_key)
                if b.viewport == baseline.viewport and b.version < baseline.version
            ]
            if not older:
                raise VisualReviewError("This page has no older baseline")
            # Its image must stay before it is active again (spec 0026, AC-14).
            target = max(older, key=lambda b: b.version)
            image = self._baseline_file(target)
            if image is None or (isinstance(image, RunFile) and not self.run_files.keep_forever(image)):
                raise VisualReviewError("The image of the older baseline is no longer available", code="IMAGE_EXPIRED")
            reverted = self.repo.revert_baseline(project_id, baseline.path_key, baseline.viewport)
            if reverted is None:
                raise VisualReviewError("This page has no older baseline")
            self._retire_baseline(baseline)
        try:
            from backend.services.activity_feed import visual_feed

            self.audit(project_id, user_id, "REVERT", {
                "entity": "visual_baseline", "path_key": baseline.path_key,
                "from_version": baseline.version, "to_version": reverted.version,
            }, **visual_feed("REVERT", [baseline.path_key]))
        except Exception:
            logger.exception("Recording the baseline revert audit entry failed")
        return reverted

    # ------------------------------------------------------------ reads

    def report(self, project_id: UUID, report_id: UUID) -> VisualReport | None:
        report = self.repo.get(report_id)
        return report if report is not None and report.project_id == project_id else None

    def report_for_execution(self, project_id: UUID, execution_id: UUID) -> VisualReport | None:
        report = self.repo.get_by_execution(execution_id)
        return report if report is not None and report.project_id == project_id else None

    def image(self, project_id: UUID, report_id: UUID, kind: str, page_id: str) -> RunFile | Path | None:
        """AC-13: only a file a page of this report records. A `Path` is an image
        from before spec 0026, inside the project's folder."""
        if kind not in IMAGE_KINDS:
            return None
        report = self.report(project_id, report_id)
        page = report.page(page_id) if report else None
        if page is None:
            return None
        if kind == "baseline":
            baseline = self.repo.get_baseline(page.baseline_id) if page.baseline_id else None
            return self.baseline_image(project_id, baseline.id) if baseline else None
        return self._report_image(report, page, kind)

    def _report_image(self, report: VisualReport, page: VisualPageResult, kind: str) -> RunFile | Path | None:
        name = safe_shot_name(page.current_file if kind == "current" else page.diff_file)
        if name is None:
            return None
        return (
            self.run_files.find(OWNER_VISUAL_REPORT, report.id, _FILE_KINDS[kind], name)
            or self._contained(self.report_dir(report) / kind, name)
        )

    def baseline_image(self, project_id: UUID, baseline_id: UUID) -> RunFile | Path | None:
        baseline = self.repo.get_baseline(baseline_id)
        if baseline is None or baseline.project_id != project_id:
            return None
        return self._baseline_file(baseline)

    def _baseline_file(self, baseline: VisualBaseline) -> RunFile | Path | None:
        name = safe_shot_name(baseline.image_file)
        if name is None:
            return None
        return self._baseline_row(baseline) or self._contained(self.project_dir(baseline.project_id) / "baselines", name)

    @staticmethod
    def _contained(folder: Path, name: str) -> Path | None:
        folder = folder.resolve()
        path = (folder / name).resolve()
        if path.parent != folder or not path.is_file():
            return None
        return path

    @staticmethod
    def view(report: VisualReport) -> dict:
        """The report as the API and report sections show it, with its live gate."""
        status, reason = compute_gate(report)
        data = report.model_dump(mode="json")
        data["gate_status"], data["gate_reason"] = status.value, reason
        return data

    def gate_for_execution(self, project_id: UUID, execution_id: UUID) -> dict:
        report = self.report_for_execution(project_id, execution_id)
        status, reason = compute_gate(report)
        return {
            "gate_status": status.value,
            "gate_reason": reason,
            "gate_mode": report.gate_mode.value if report else None,
            "runs": [{"execution_id": str(execution_id), "gate_status": status.value}],
        }

    def gate_for_batch(
        self, project_id: UUID, batch_id: str, execution_ids: list[UUID], log_state: str | None = None,
    ) -> dict | None:
        """AC-8: the worst status among the batch's runs. A run with no report counts as NOT_SCANNED."""
        reports = {r.execution_id: r for r in self.repo.list_by_batch(project_id, batch_id) if r.execution_id}
        run_ids = list(dict.fromkeys([*execution_ids, *reports.keys()]))
        if not run_ids:
            reason = {"running": GATE_REASON_BATCH_RUNNING, "ended": GATE_REASON_BATCH_NO_RUNS}.get(log_state)
            if reason is None:
                return None
            return {"gate_status": GateStatus.NOT_SCANNED.value, "gate_reason": reason, "gate_mode": None, "runs": []}
        runs, gates = [], {}
        for execution_id in run_ids:
            status, reason = compute_gate(reports.get(execution_id))
            gates[execution_id] = (status, reason)
            runs.append({"execution_id": str(execution_id), "gate_status": status.value})
        worst = worst_gate([status for status, _ in gates.values()])
        reason = next((r for s, r in gates.values() if s == worst), GATE_REASON_NO_REPORT)
        modes = {r.gate_mode.value for r in reports.values()}
        return {
            "gate_status": worst.value,
            "gate_reason": reason,
            "gate_mode": (modes.pop() if len(modes) == 1 else "mixed") if modes else None,
            "runs": runs,
        }


__all__ = [
    "GATE_REASON_DISABLED",
    "IMAGE_KINDS",
    "VisualRegressionService",
    "VisualReviewError",
    "page_hash",
    "read_visual_file",
    "run_dir_for",
]
