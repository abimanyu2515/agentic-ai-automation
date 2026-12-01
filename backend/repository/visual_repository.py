"""
Visual regression persistence (spec 0013).

`VisualRepository` is the interface for both reports and baselines.
`InMemoryVisualRepository` keeps them in dicts (tests). `JsonVisualRepository`
stores them in `backend/database/visual_store.json` under one process lock and
writes through a temp file plus an atomic rename. `PostgresVisualRepository`
(postgres_visual_repository.py) is the SQL implementation. The active store
follows the same provider setting as `get_project_repository()`.

Image bytes never live here: reports and baselines hold file names only, and
`VisualRegressionService` keeps the files under `visual.storage_dir`.
"""

import json
import os
import tempfile
import threading
from abc import ABC, abstractmethod
from pathlib import Path
from uuid import UUID

from backend.models.visual import (
    VisualBaseline,
    VisualReport,
    VisualReportStatus,
    VisualSource,
)

VISUAL_STORE_PATH = Path(__file__).parent.parent / "database" / "visual_store.json"

_ACTIVE_STATUSES = (VisualReportStatus.QUEUED, VisualReportStatus.RUNNING)


class ActiveVisualScanExists(Exception):
    """A project already has a standalone visual check queued or running (AC-9)."""


class VisualRepository(ABC):
    # ---- reports -------------------------------------------------------
    @abstractmethod
    def get(self, report_id: UUID) -> VisualReport | None:
        pass

    @abstractmethod
    def get_by_execution(self, execution_id: UUID) -> VisualReport | None:
        """The one report of a run, if any."""

    @abstractmethod
    def save(self, report: VisualReport) -> VisualReport:
        """Insert or replace by id. At most one report per `execution_id`."""

    @abstractmethod
    def list_reports(
        self,
        project_id: UUID,
        source: VisualSource | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[VisualReport], int]:
        """Newest first, plus the total count before paging."""

    @abstractmethod
    def list_by_batch(self, project_id: UUID, batch_id: str) -> list[VisualReport]:
        pass

    @abstractmethod
    def list_active_scans(self, project_id: UUID | None = None) -> list[VisualReport]:
        """Standalone checks still queued or running, for one project or all of them."""

    def save_new_scan(self, report: VisualReport) -> VisualReport:
        """Inserts a queued check, refusing a second active one for the project (AC-9)."""
        if self.list_active_scans(report.project_id):
            raise ActiveVisualScanExists(str(report.project_id))
        return self.save(report)

    # ---- baselines -----------------------------------------------------
    @abstractmethod
    def get_baseline(self, baseline_id: UUID) -> VisualBaseline | None:
        pass

    @abstractmethod
    def get_active_baseline(self, project_id: UUID, path_key: str, viewport: str) -> VisualBaseline | None:
        pass

    @abstractmethod
    def list_baselines(
        self, project_id: UUID, *, active_only: bool = True, path_key: str | None = None,
    ) -> list[VisualBaseline]:
        """Active baselines (or every version) of a project, by path then newest version first."""

    @abstractmethod
    def adopt_baseline(self, baseline: VisualBaseline) -> tuple[VisualBaseline, bool]:
        """Saves `baseline` as version 1 only when the page has no active baseline.
        Returns the active baseline and whether this call created it (AC-3: the
        first save wins when two runs race)."""

    @abstractmethod
    def promote_baseline(self, baseline: VisualBaseline) -> VisualBaseline:
        """Makes `baseline` the active version, numbered after the newest existing
        version, and deactivates the previous active one (AC-3, AC-6)."""

    @abstractmethod
    def revert_baseline(self, project_id: UUID, path_key: str, viewport: str) -> VisualBaseline | None:
        """Deactivates the active version and activates the newest older version.
        Returns the newly active baseline, or None when there is no older version."""

    @abstractmethod
    def delete_for_project(self, project_id: UUID) -> int:
        """Removes every report and baseline of a deleted project. Returns how many rows."""


class InMemoryVisualRepository(VisualRepository):
    def __init__(self):
        self._reports: dict[UUID, VisualReport] = {}
        self._baselines: dict[UUID, VisualBaseline] = {}
        self._lock = threading.RLock()

    # The JSON store overrides these two to read and write the file.
    def _load(self) -> tuple[dict[UUID, VisualReport], dict[UUID, VisualBaseline]]:
        return self._reports, self._baselines

    def _store(self, reports: dict[UUID, VisualReport], baselines: dict[UUID, VisualBaseline]) -> None:
        self._reports, self._baselines = reports, baselines

    # ---- reports -------------------------------------------------------
    def get(self, report_id):
        with self._lock:
            report = self._load()[0].get(report_id)
            return report.model_copy(deep=True) if report else None

    def get_by_execution(self, execution_id):
        with self._lock:
            for report in self._load()[0].values():
                if report.execution_id == execution_id:
                    return report.model_copy(deep=True)
        return None

    def save(self, report):
        with self._lock:
            reports, baselines = self._load()
            reports = dict(reports)
            if report.execution_id is not None:
                for other in reports.values():
                    if other.execution_id == report.execution_id and other.id != report.id:
                        raise ValueError(f"Execution {report.execution_id} already has a visual report")
            reports[report.id] = report.model_copy(deep=True)
            self._store(reports, baselines)
        return report

    def list_reports(self, project_id, source=None, limit=20, offset=0):
        with self._lock:
            rows = [
                r.model_copy(deep=True) for r in self._load()[0].values()
                if r.project_id == project_id and (source is None or r.source == VisualSource(source))
            ]
        rows.sort(key=lambda r: r.created_at, reverse=True)
        return rows[offset:offset + limit], len(rows)

    def list_by_batch(self, project_id, batch_id):
        with self._lock:
            rows = [
                r.model_copy(deep=True) for r in self._load()[0].values()
                if r.project_id == project_id and batch_id and r.batch_id == batch_id
            ]
        return sorted(rows, key=lambda r: r.created_at)

    def list_active_scans(self, project_id=None):
        with self._lock:
            rows = [
                r.model_copy(deep=True) for r in self._load()[0].values()
                if r.source == VisualSource.SCAN and r.status in _ACTIVE_STATUSES
                and (project_id is None or r.project_id == project_id)
            ]
        return sorted(rows, key=lambda r: r.created_at)

    def save_new_scan(self, report):
        # The process lock makes the check and the insert one step (the JSON
        # store's stand in for the Postgres partial unique index).
        with self._lock:
            return super().save_new_scan(report)

    # ---- baselines -----------------------------------------------------
    @staticmethod
    def _versions(baselines, project_id, path_key, viewport) -> list[VisualBaseline]:
        return sorted(
            (b for b in baselines.values()
             if b.project_id == project_id and b.path_key == path_key and b.viewport == viewport),
            key=lambda b: b.version,
        )

    def get_baseline(self, baseline_id):
        with self._lock:
            baseline = self._load()[1].get(baseline_id)
            return baseline.model_copy(deep=True) if baseline else None

    def get_active_baseline(self, project_id, path_key, viewport):
        with self._lock:
            for baseline in self._versions(self._load()[1], project_id, path_key, viewport):
                if baseline.active:
                    return baseline.model_copy(deep=True)
        return None

    def list_baselines(self, project_id, *, active_only=True, path_key=None):
        with self._lock:
            rows = [
                b.model_copy(deep=True) for b in self._load()[1].values()
                if b.project_id == project_id and (b.active or not active_only)
                and (path_key is None or b.path_key == path_key)
            ]
        return sorted(rows, key=lambda b: (b.path_key, b.viewport, -b.version))

    def adopt_baseline(self, baseline):
        with self._lock:
            reports, baselines = self._load()
            versions = self._versions(baselines, baseline.project_id, baseline.path_key, baseline.viewport)
            active = next((b for b in versions if b.active), None)
            if active is not None:
                return active.model_copy(deep=True), False
            saved = baseline.model_copy(update={
                "version": (versions[-1].version + 1) if versions else 1, "active": True,
            })
            baselines = dict(baselines)
            baselines[saved.id] = saved
            self._store(reports, baselines)
            return saved.model_copy(deep=True), True

    def promote_baseline(self, baseline):
        with self._lock:
            reports, baselines = self._load()
            baselines = dict(baselines)
            versions = self._versions(baselines, baseline.project_id, baseline.path_key, baseline.viewport)
            for old in versions:
                if old.active:
                    baselines[old.id] = old.model_copy(update={"active": False})
            saved = baseline.model_copy(update={
                "version": (versions[-1].version + 1) if versions else 1, "active": True,
            })
            baselines[saved.id] = saved
            self._store(reports, baselines)
            return saved.model_copy(deep=True)

    def revert_baseline(self, project_id, path_key, viewport):
        with self._lock:
            reports, baselines = self._load()
            versions = self._versions(baselines, project_id, path_key, viewport)
            active = next((b for b in versions if b.active), None)
            if active is None:
                return None
            older = [b for b in versions if b.version < active.version]
            if not older:
                return None
            target = older[-1]
            baselines = dict(baselines)
            baselines[active.id] = active.model_copy(update={"active": False})
            baselines[target.id] = target.model_copy(update={"active": True})
            self._store(reports, baselines)
            return baselines[target.id].model_copy(deep=True)

    def delete_for_project(self, project_id):
        with self._lock:
            reports, baselines = self._load()
            kept_reports = {k: v for k, v in reports.items() if v.project_id != project_id}
            kept_baselines = {k: v for k, v in baselines.items() if v.project_id != project_id}
            removed = (len(reports) - len(kept_reports)) + (len(baselines) - len(kept_baselines))
            if removed:
                self._store(kept_reports, kept_baselines)
            return removed


class JsonVisualRepository(InMemoryVisualRepository):
    _file_lock = threading.RLock()

    def __init__(self, path: Path | None = None):
        super().__init__()
        self.path = Path(path or VISUAL_STORE_PATH)
        self._lock = self._file_lock

    def _load(self):
        if not self.path.exists():
            return {}, {}
        text = self.path.read_text(encoding="utf-8")
        if not text.strip():
            return {}, {}
        # A damaged file raises (JSONDecodeError is a ValueError). Reading it as
        # empty would let the next save replace every row.
        raw = json.loads(text)
        reports = {UUID(k): VisualReport.model_validate(v) for k, v in raw.get("visual_reports", {}).items()}
        baselines = {UUID(k): VisualBaseline.model_validate(v) for k, v in raw.get("visual_baselines", {}).items()}
        return reports, baselines

    def _store(self, reports, baselines):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "visual_reports": {str(k): v.model_dump(mode="json") for k, v in reports.items()},
            "visual_baselines": {str(k): v.model_dump(mode="json") for k, v in baselines.items()},
        }
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".visual_store_", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, indent=2)
            os.replace(tmp, self.path)
        except Exception:
            if os.path.exists(tmp):
                os.remove(tmp)
            raise


_repository: VisualRepository | None = None
_repository_lock = threading.Lock()


def get_visual_repository() -> VisualRepository:
    """The visual regression store for the active repository provider (json or postgres)."""
    global _repository
    with _repository_lock:
        if _repository is None:
            from backend.config.settings import get_settings

            if get_settings().repository.provider == "postgres":
                from backend.repository.postgres_visual_repository import PostgresVisualRepository

                _repository = PostgresVisualRepository()
            else:
                _repository = JsonVisualRepository()
        return _repository


def set_visual_repository(repository: VisualRepository | None) -> None:
    """Swap the active store. Tests use this; None goes back to the provider default."""
    global _repository
    with _repository_lock:
        _repository = repository
