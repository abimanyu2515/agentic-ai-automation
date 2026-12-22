"""Reviewer feedback persistence (spec 0028).

`FeedbackRepository` is the interface. `InMemoryFeedbackRepository` keeps
entries in a list (tests). `JsonFeedbackRepository` stores them in
`backend/database/generation_feedback_store.json` under one process lock and
writes through a temp file plus an atomic rename.
`PostgresFeedbackRepository` (postgres_feedback_repository.py) is the SQL
implementation. The active store follows the same provider setting as
`get_project_repository()`.

Every read takes a `project_id`. `add` keeps at most `keep` entries per project
and artifact type, dropping the oldest, so the store never grows without bound.
"""

import json
import os
import tempfile
import threading
from abc import ABC, abstractmethod
from pathlib import Path
from uuid import UUID

from backend.models.quality import ArtifactType, GenerationFeedback

FEEDBACK_STORE_PATH = Path(__file__).parent.parent / "database" / "generation_feedback_store.json"


class FeedbackRepository(ABC):
    @abstractmethod
    def add(self, feedback: GenerationFeedback, keep: int) -> GenerationFeedback:
        """Save one entry, then trim its project and artifact type to the newest `keep`."""

    @abstractmethod
    def list(
        self, project_id: UUID, artifact_type: ArtifactType | None = None, limit: int = 100,
    ) -> list[GenerationFeedback]:
        """Newest first."""

    @abstractmethod
    def delete_project(self, project_id: UUID) -> int:
        """Remove every entry of the project. Returns how many were removed."""


def _trimmed(entries: list[GenerationFeedback], feedback: GenerationFeedback, keep: int) -> list[GenerationFeedback]:
    entries = [*entries, feedback]
    same = sorted(
        (e for e in entries if e.project_id == feedback.project_id and e.artifact_type == feedback.artifact_type),
        key=lambda e: e.created_at,
        reverse=True,
    )
    dropped = {e.id for e in same[keep:]}
    return [e for e in entries if e.id not in dropped]


def _select(entries, project_id, artifact_type, limit):
    chosen = [
        e for e in entries
        if e.project_id == project_id and (artifact_type is None or e.artifact_type == artifact_type)
    ]
    return sorted(chosen, key=lambda e: e.created_at, reverse=True)[:limit]


class InMemoryFeedbackRepository(FeedbackRepository):
    def __init__(self):
        self._entries: list[GenerationFeedback] = []
        self._lock = threading.Lock()

    def add(self, feedback, keep):
        with self._lock:
            self._entries = _trimmed(self._entries, feedback, keep)
        return feedback

    def list(self, project_id, artifact_type=None, limit=100):
        with self._lock:
            return [e.model_copy() for e in _select(self._entries, project_id, artifact_type, limit)]

    def delete_project(self, project_id):
        with self._lock:
            before = len(self._entries)
            self._entries = [e for e in self._entries if e.project_id != project_id]
            return before - len(self._entries)


class JsonFeedbackRepository(FeedbackRepository):
    def __init__(self, path: Path | None = None):
        # Read when the store is created, so tests can point the constant elsewhere.
        self.path = Path(path or FEEDBACK_STORE_PATH)
        self._lock = threading.Lock()

    def _read(self) -> list[GenerationFeedback]:
        if not self.path.exists():
            return []
        raw = json.loads(self.path.read_text(encoding="utf-8") or "{}")
        return [GenerationFeedback.model_validate(item) for item in raw.get("feedback", [])]

    def _write(self, entries: list[GenerationFeedback]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"feedback": [e.model_dump(mode="json") for e in entries]}
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".feedback-", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, indent=2)
            os.replace(tmp, self.path)
        except Exception:
            if os.path.exists(tmp):
                os.remove(tmp)
            raise

    def add(self, feedback, keep):
        with self._lock:
            self._write(_trimmed(self._read(), feedback, keep))
        return feedback

    def list(self, project_id, artifact_type=None, limit=100):
        with self._lock:
            return _select(self._read(), project_id, artifact_type, limit)

    def delete_project(self, project_id):
        with self._lock:
            entries = self._read()
            kept = [e for e in entries if e.project_id != project_id]
            if len(kept) != len(entries):
                self._write(kept)
            return len(entries) - len(kept)


_repository: FeedbackRepository | None = None
_repository_lock = threading.Lock()


def get_feedback_repository() -> FeedbackRepository:
    """The feedback store for the active repository provider (json or postgres)."""
    global _repository
    with _repository_lock:
        if _repository is None:
            from backend.config.settings import get_settings

            if get_settings().repository.provider == "postgres":
                from backend.repository.postgres_feedback_repository import PostgresFeedbackRepository

                _repository = PostgresFeedbackRepository()
            else:
                _repository = JsonFeedbackRepository()
        return _repository


def set_feedback_repository(repository: FeedbackRepository | None) -> None:
    """Swap the active store. Tests use this; None goes back to the provider default."""
    global _repository
    with _repository_lock:
        _repository = repository
