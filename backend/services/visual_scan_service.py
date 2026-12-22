"""
Standalone visual regression checks (spec 0013, AC-9).

A user picks pages on the project page and starts a check. The flow:
- `start` checks the request, saves the report as `queued`, and writes the
  audit entry.
- `run` runs in a background thread. It moves the report to `running`,
  writes `scan-input.json`, runs the fixed template spec through
  `PlaywrightRunner`, and hands the `visual.json` it wrote to
  `VisualRegressionService.process`, which fills the same report in place.

The rules match the standalone accessibility scan:
- The page checklist and the same-origin path rule are the same, reused
  from `AccessibilityScanService`.
- At most `visual.max_pages` pages per check.
- Only one check can be active per project (409).
- Logins happen only on safe test environments (409).
- A check older than `visual.scan_stale_after_seconds` is closed as
  `timeout`.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable
from uuid import UUID

from backend.models.visual import VisualReport, VisualReportStatus, VisualSource
from backend.repository.visual_repository import ActiveVisualScanExists
from backend.services.accessibility_scan_service import (
    AccessibilityScanConflict as VisualScanConflict,
    AccessibilityScanError as VisualScanError,
    AccessibilityScanInvalid as VisualScanInvalid,
    AccessibilityScanNotFound as VisualScanNotFound,
    AccessibilityScanService,
    _origin,
    _path_key,
)
from backend.services.visual_regression_service import VisualRegressionService, read_visual_file
from backend.services.workspace_paths import ENGINE_ROOT

logger = logging.getLogger(__name__)

SCAN_INPUT_FILE = "scan-input.json"
ERROR_TIMEOUT = "timeout"
ERROR_LOGIN_FAILED = "login_failed"
_SCAN_TIMEOUT_MARGIN_SECONDS = 120
_SCAN_MODULE = ENGINE_ROOT / "visual-standalone-scan"

_TEMPLATE = """\
import {{ test }} from '@playwright/test';
import {{ runStandaloneVisualCheck }} from {module};

test('visual regression check', async ({{ browser }}) => {{
  await runStandaloneVisualCheck({{
    browser,
    runDir: __dirname,
    username: process.env.TARGET_USERNAME,
    password: process.env.TARGET_PASSWORD,
  }});
}});
"""

__all__ = [
    "VisualScanConflict",
    "VisualScanError",
    "VisualScanInvalid",
    "VisualScanNotFound",
    "VisualScanService",
]


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


from backend.services.activity_feed import scan_feed


def _default_audit(project_id: UUID, user_id: UUID | None, changes: dict, **feed) -> None:
    from backend.database.request_session import data_session
    from backend.services.audit_service import log_audit

    with data_session() as db:
        try:
            log_audit(db, user_id, project_id, "SCAN", "VISUAL", changes, **feed)
        except Exception:
            db.rollback()
            raise


class VisualScanService:
    # Requests waiting for `launch`, keyed by report id. Per process, like the check itself.
    _pending: dict[UUID, tuple[list[str], bool, dict]] = {}

    def __init__(
        self,
        visual_service: VisualRegressionService | None = None,
        project_repo=None,
        runner_factory: Callable | None = None,
        audit: Callable[[UUID, UUID | None, dict], None] | None = None,
        settings=None,
        launcher: Callable[[Callable[[], None]], None] | None = None,
        page_lister: AccessibilityScanService | None = None,
    ):
        self._visual_service = visual_service
        self._project_repo = project_repo
        self._runner_factory = runner_factory
        self.audit = audit or _default_audit
        self._settings = settings
        self._launcher = launcher
        self._page_lister = page_lister

    # ------------------------------------------------------------ dependencies

    @property
    def visual_service(self) -> VisualRegressionService:
        if self._visual_service is None:
            self._visual_service = VisualRegressionService(settings=self._settings)
        return self._visual_service

    @property
    def repo(self):
        return self.visual_service.repo

    @property
    def project_repo(self):
        if self._project_repo is None:
            from backend.repository.project_repository import get_project_repository

            self._project_repo = get_project_repository()
        return self._project_repo

    @property
    def config(self):
        return self.visual_service.config

    @property
    def page_lister(self) -> AccessibilityScanService:
        if self._page_lister is None:
            self._page_lister = AccessibilityScanService(project_repo=self.project_repo)
        return self._page_lister

    def _runner(self):
        if self._runner_factory is not None:
            return self._runner_factory()
        from backend.services.playwright_runner import PlaywrightRunner

        # Two passes at most (public, then signed in), plus browser and login time.
        timeout = 2 * self.config.page_budget_ms // 1000 + _SCAN_TIMEOUT_MARGIN_SECONDS
        return PlaywrightRunner(timeout_seconds=timeout, a11y_scan=False, visual_settings=None, trusted_script=True)

    def _project(self, project_id: UUID):
        project = self.project_repo.get_project(project_id)
        if project is None:
            raise VisualScanNotFound("Project not found")
        return project

    @staticmethod
    def _snapshot(project) -> dict:
        from backend.services.project_configuration import ProjectConfigurationError, capture_project_snapshot

        try:
            return capture_project_snapshot(project)
        except ProjectConfigurationError as exc:
            raise VisualScanConflict("The project needs a valid target URL before it can be checked") from exc

    # ------------------------------------------------------------ pages

    def scan_pages(self, project_id: UUID) -> list[dict]:
        """The dialog's checklist: the same pages the accessibility scan offers."""
        self._project(project_id)
        return self.page_lister.scan_pages(project_id)

    def resolve_paths(self, target_url: str, paths: list[str]) -> list[str]:
        """Absolute URLs on the target origin, deduped by path; empty means the target URL."""
        from urllib.parse import urljoin, urlsplit

        origin = _origin(target_url)
        urls: list[str] = []
        seen: set[str] = set()
        for raw in paths or []:
            value = str(raw or "").strip()
            if not value:
                continue
            url = value if urlsplit(value).scheme else urljoin(origin + "/", value.lstrip("/"))
            if urlsplit(url).scheme not in ("http", "https") or _origin(url) != origin:
                raise VisualScanInvalid(f"Only pages on {origin} can be checked: {value[:200]}")
            key = _path_key(url)
            if key not in seen:
                seen.add(key)
                urls.append(url.split("#", 1)[0])
        if not urls:
            urls = [target_url]
        if len(urls) > self.config.max_pages:
            raise VisualScanInvalid(f"A visual check can cover at most {self.config.max_pages} pages")
        return urls

    # ------------------------------------------------------------ start and run

    def start(self, project_id: UUID, paths: list[str], include_login: bool = False,
              user_id: UUID | None = None) -> VisualReport:
        """Checks the request and saves the queued report. Call `launch` next.

        `visual.enabled` is the server's kill switch. The project's
        `visual_enabled` covers test runs only, so a check a person starts by
        hand ignores it."""
        if not self.config.enabled:
            raise VisualScanConflict("Visual regression is turned off on this server")
        project = self._project(project_id)
        if include_login and not getattr(project, "is_safe_test_environment", False):
            raise VisualScanConflict("Login checks run only for a project marked as a safe test environment")
        snapshot = self._snapshot(project)
        urls = self.resolve_paths(snapshot["target_url"], paths)
        self.expire_stale(project_id)

        report = VisualReport(
            project_id=project_id,
            source=VisualSource.SCAN,
            status=VisualReportStatus.QUEUED,
            gate_mode=self.visual_service.gate_mode(snapshot),
            threshold_percent=self.visual_service.threshold(snapshot),
            viewport=self.config.viewport,
            login_status="failed" if include_login else "not_requested",
            created_by=user_id,
        )
        try:
            self.repo.save_new_scan(report)
        except ActiveVisualScanExists as exc:
            raise VisualScanConflict("A visual check is already running for this project") from exc

        try:
            changes = {
                "entity": "visual_scan",
                "report_id": str(report.id),
                "pages": len(urls),
                "include_login": bool(include_login),
            }
            self.audit(project_id, user_id, changes, **scan_feed("visual", user_id, changes))
        except Exception:
            logger.exception("Recording the visual check audit entry failed: report_id=%s", report.id)

        self._pending[report.id] = (urls, bool(include_login), snapshot)
        return report

    def launch(self, report_id: UUID) -> None:
        """Runs the check in a background thread, in a copy of the caller's context."""
        from backend.models.operation import WorkflowOperation
        from backend.services.llm_context import llm_call_context, run_in_context

        def job():
            with llm_call_context(operation=WorkflowOperation.VISUAL_SCAN.value):
                done = self.run(report_id)
                if done is not None and done.counts.get("changed"):
                    self.visual_service.triage_saved(done.id)

        task = run_in_context(job)
        if self._launcher is not None:
            self._launcher(task)
        else:
            threading.Thread(target=task, name=f"visual-scan-{report_id}", daemon=True).start()

    def run(self, report_id: UUID) -> VisualReport | None:
        """Runs one queued check to the end. Never raises."""
        pending = self._pending.pop(report_id, None)
        report = self.repo.get(report_id)
        if report is None or report.status != VisualReportStatus.QUEUED or pending is None:
            return report
        urls, include_login, snapshot = pending
        report.status = VisualReportStatus.RUNNING
        self.repo.save(report)

        from backend.services.playwright_runner import ARTIFACTS_ROOT

        run_id = f"visual_scan_{report.id}"
        run_dir = ARTIFACTS_ROOT / run_id
        raw = None
        try:
            run_dir.mkdir(parents=True, exist_ok=True)
            config = self.config
            (run_dir / SCAN_INPUT_FILE).write_text(json.dumps({
                "urls": urls,
                "origin": _origin(snapshot["target_url"]),
                "target_url": snapshot["target_url"],
                "include_login": include_login,
                "viewport_width": config.viewport_width,
                "viewport_height": config.viewport_height,
                "max_pages": config.max_pages,
                "page_budget_ms": config.page_budget_ms,
                "mask_selectors": self.visual_service.mask_selectors(snapshot),
            }), encoding="utf-8")
            result = self._runner().run(
                self.template(run_dir),
                run_id=run_id,
                project_id=str(report.project_id),
                target_url=snapshot["target_url"],
            )
            raw = read_visual_file(run_dir)
            if raw is None:
                logger.warning(
                    "Visual check wrote no results: report_id=%s runner_status=%s",
                    report.id, getattr(result, "status", None),
                )
        except Exception:
            logger.exception("Visual check run failed: report_id=%s", report.id)
            raw = None

        # A check closed as timed out while it ran stays closed.
        current = self.repo.get(report_id)
        if current is None or current.status != VisualReportStatus.RUNNING:
            return current

        done = self.visual_service.process(
            report.project_id, None, raw,
            project_config=snapshot, source=VisualSource.SCAN, enabled=True, base=report, run_dir=run_dir,
        )
        if done is not None and include_login and done.login_status == "failed" and done.error is None:
            done.error = ERROR_LOGIN_FAILED
            self.repo.save(done)
        return self.repo.get(report_id) or done

    @staticmethod
    def template(run_dir: Path) -> str:
        """The fixed spec every standalone check runs; only the import path varies."""
        module = os.path.relpath(_SCAN_MODULE, run_dir).replace("\\", "/")
        if not module.startswith("."):
            module = "./" + module
        return _TEMPLATE.format(module=json.dumps(module))

    # ------------------------------------------------------------ stale checks

    def expire_stale(self, project_id: UUID | None = None) -> int:
        """Marks checks queued or running past the stale limit as failed with `timeout`. Never raises."""
        try:
            limit = _utc_now() - timedelta(seconds=self.config.scan_stale_after_seconds)
            closed = 0
            for report in self.repo.list_active_scans(project_id):
                created = report.created_at
                if created.tzinfo is None:
                    created = created.replace(tzinfo=timezone.utc)
                if created > limit:
                    continue
                report.status = VisualReportStatus.FAILED
                report.error = ERROR_TIMEOUT
                report.finished_at = _utc_now()
                self.repo.save(report)
                self._pending.pop(report.id, None)
                closed += 1
            return closed
        except Exception:
            logger.exception("Closing stale visual checks failed")
            return 0
