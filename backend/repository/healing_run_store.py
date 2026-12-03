"""
Healing run persistence (spec 0011, saved healing runs amendment).

`HealingRunStore` is the interface. `InMemoryHealingRunStore` is for tests.
`JsonHealingRunStore` stores runs in `backend/database/healing_run_store.json`
under one process lock and writes through a temp file plus an atomic rename.
`PostgresHealingRunStore` (postgres_healing_run_store.py) uses the `healing_runs`
table. The active store follows the same provider setting as
`get_project_repository()`.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
from abc import ABC, abstractmethod
from pathlib import Path
from uuid import UUID

from backend.models.healing_run import RUNNING, HealingRun, expired_run_ids

HEALING_RUN_STORE_PATH = Path(__file__).parent.parent / "database" / "healing_run_store.json"


class HealingRunStoreCorrupt(Exception):
    """The JSON store file exists but can't be read or parsed. Raised instead of reading
    it as empty, so the next write never overwrites the runs it still holds."""


class HealingRunStore(ABC):
    @abstractmethod
    def save(self, run: HealingRun) -> None:
        """Insert or update one run, then drop the project's runs past the retention limit."""

    @abstractmethod
    def get(self, project_id: UUID, run_id: UUID) -> HealingRun | None:
        pass

    @abstractmethod
    def list_runs(self, project_id: UUID, limit: int) -> list[HealingRun]:
        """Running runs first, then the others, each newest first."""

    @abstractmethod
    def delete(self, project_id: UUID, run_ids: list[UUID]) -> None:
        pass

    @abstractmethod
    def interrupt_running(self, message: str) -> int:
        """Close every running run as interrupted. Returns how many."""


class InMemoryHealingRunStore(HealingRunStore):
    def __init__(self):
        self._runs: dict[UUID, HealingRun] = {}
        self._lock = threading.RLock()

    def _read(self) -> dict[UUID, HealingRun]:
        return {k: v.model_copy(deep=True) for k, v in self._runs.items()}

    def _write(self, runs: dict[UUID, HealingRun]) -> None:
        self._runs = {k: v.model_copy(deep=True) for k, v in runs.items()}

    def save(self, run: HealingRun) -> None:
        with self._lock:
            runs = self._read()
            runs[run.id] = run
            for run_id in expired_run_ids([r for r in runs.values() if r.project_id == run.project_id]):
                del runs[run_id]
            self._write(runs)

    def get(self, project_id: UUID, run_id: UUID) -> HealingRun | None:
        with self._lock:
            run = self._read().get(run_id)
        return run if run is not None and run.project_id == project_id else None

    def list_runs(self, project_id: UUID, limit: int) -> list[HealingRun]:
        with self._lock:
            runs = [run for run in self._read().values() if run.project_id == project_id]
        runs.sort(key=lambda run: (run.status == RUNNING, run.started_at), reverse=True)
        return runs[:limit]

    def delete(self, project_id: UUID, run_ids: list[UUID]) -> None:
        with self._lock:
            runs = self._read()
            found = [i for i in set(run_ids) if i in runs and runs[i].project_id == project_id]
            if not found:
                return
            for run_id in found:
                del runs[run_id]
            self._write(runs)

    def interrupt_running(self, message: str) -> int:
        with self._lock:
            runs = self._read()
            running = [run for run in runs.values() if run.status == RUNNING]
            for run in running:
                run.interrupt(message)
            if running:
                self._write(runs)
            return len(running)


class JsonHealingRunStore(InMemoryHealingRunStore):
    _file_lock = threading.RLock()

    def __init__(self, path: Path | None = None):
        super().__init__()
        self.path = Path(path or HEALING_RUN_STORE_PATH)
        self._lock = self._file_lock

    def _read(self) -> dict[UUID, HealingRun]:
        if not self.path.exists():
            return {}
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8") or "{}")
            return {UUID(k): HealingRun.model_validate(v) for k, v in raw.get("healing_runs", {}).items()}
        except (OSError, ValueError, AttributeError) as exc:
            # json.JSONDecodeError and pydantic's ValidationError are ValueErrors.
            raise HealingRunStoreCorrupt(f"Could not read {self.path.name}: {type(exc).__name__}") from exc

    def _write(self, runs: dict[UUID, HealingRun]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"healing_runs": {str(k): v.model_dump(mode="json") for k, v in runs.items()}}
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".healing_runs_", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, indent=2)
            os.replace(tmp, self.path)
        except Exception:
            if os.path.exists(tmp):
                os.remove(tmp)
            raise


_store: HealingRunStore | None = None
_store_lock = threading.Lock()


def get_healing_run_store() -> HealingRunStore:
    """The healing run store for the active repository provider (json or postgres)."""
    global _store
    with _store_lock:
        if _store is None:
            from backend.config.settings import get_settings

            if get_settings().repository.provider == "postgres":
                from backend.repository.postgres_healing_run_store import PostgresHealingRunStore

                _store = PostgresHealingRunStore()
            else:
                _store = JsonHealingRunStore()
        return _store


def set_healing_run_store(store: HealingRunStore | None) -> None:
    """Swap the active store. Tests use this; None goes back to the provider default."""
    global _store
    with _store_lock:
        _store = store
