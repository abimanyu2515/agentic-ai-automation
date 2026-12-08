"""
Golden dataset persistence (spec 0023).

`GoldenRepository` is the interface. `InMemoryGoldenRepository` keeps golden
cases and scores in dicts (tests). `JsonGoldenRepository` stores both in
`backend/database/golden_store.json` (keys `cases` and `scores`) under one
process lock and writes through a temp file plus an atomic rename.
`PostgresGoldenRepository` (postgres_golden_repository.py) is the SQL
implementation. The active store follows the same provider setting as
`get_project_repository()`.

Every read and write takes a `project_id`; a case or score of another project
is never returned. Changes to a project's golden set go through `mutate`, which
hands the current list to a function and saves the list it returns all or
nothing (AC-9, AC-11). A function that raises saves nothing.
"""

import json
import os
import tempfile
import threading
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Callable, TypeVar
from uuid import UUID

from backend.models.golden import GoldenScore, GoldenTestCase

GOLDEN_STORE_PATH = Path(__file__).parent.parent / "database" / "golden_store.json"

R = TypeVar("R")
# Gets the project's current golden cases; returns the full new list and a result.
Mutation = Callable[[list[GoldenTestCase]], tuple[list[GoldenTestCase], R]]


class GoldenRepository(ABC):
    @abstractmethod
    def list_cases(self, project_id: UUID) -> list[GoldenTestCase]:
        """Every golden case of the project, ordered by ref id."""

    @abstractmethod
    def get_case(self, project_id: UUID, golden_id: UUID) -> GoldenTestCase | None:
        """The case, or None when it is missing or belongs to another project."""

    @abstractmethod
    def mutate(self, project_id: UUID, fn: Mutation) -> R:
        """Replace the project's golden set with what `fn` returns, in one
        transaction (SQL) or one atomic file write (JSON). Cases are matched by
        id: missing ones are deleted, changed ones updated, new ones inserted.
        A deleted case's scores keep their copies but lose the link."""

    @abstractmethod
    def list_scores(self, project_id: UUID) -> list[GoldenScore]:
        pass

    @abstractmethod
    def save_score(self, score: GoldenScore) -> GoldenScore:
        """Insert or replace the score of `score.test_case_id`."""

    @abstractmethod
    def delete_score(self, test_case_id: UUID) -> None:
        pass

    @abstractmethod
    def delete_for_project(self, project_id: UUID) -> None:
        """Removes every golden case and score of a deleted project."""


def _key(case: GoldenTestCase) -> tuple:
    return (case.ref_id.lower(), case.ref_id)


class InMemoryGoldenRepository(GoldenRepository):
    def __init__(self):
        self._cases: dict[UUID, GoldenTestCase] = {}
        self._scores: dict[UUID, GoldenScore] = {}
        self._lock = threading.RLock()

    def _load(self) -> tuple[dict[UUID, GoldenTestCase], dict[UUID, GoldenScore]]:
        return self._cases, self._scores

    def _store(self, cases: dict[UUID, GoldenTestCase], scores: dict[UUID, GoldenScore]) -> None:
        self._cases, self._scores = cases, scores

    def list_cases(self, project_id: UUID) -> list[GoldenTestCase]:
        with self._lock:
            cases, _ = self._load()
            rows = [c.model_copy(deep=True) for c in cases.values() if c.project_id == project_id]
        return sorted(rows, key=_key)

    def get_case(self, project_id: UUID, golden_id: UUID) -> GoldenTestCase | None:
        with self._lock:
            cases, _ = self._load()
            case = cases.get(golden_id)
            if case is None or case.project_id != project_id:
                return None
            return case.model_copy(deep=True)

    def mutate(self, project_id: UUID, fn: Mutation) -> R:
        with self._lock:
            cases, scores = self._load()
            current = sorted(
                (c.model_copy(deep=True) for c in cases.values() if c.project_id == project_id), key=_key
            )
            new_cases, result = fn(current)
            for case in new_cases:
                if case.project_id != project_id:
                    raise ValueError("A golden case belongs to another project")
            refs = [c.ref_id.strip().lower() for c in new_cases]
            if len(refs) != len(set(refs)):
                raise ValueError("Golden case ref ids must be unique within a project")
            kept = {cid: c for cid, c in cases.items() if c.project_id != project_id}
            for case in new_cases:
                if case.id in kept:
                    raise ValueError("A golden case id is already used by another project")
                kept[case.id] = case.model_copy(deep=True)
            gone = {c.id for c in current} - {c.id for c in new_cases}
            new_scores = dict(scores)
            if gone:
                for tid, score in scores.items():
                    if score.golden_test_case_id in gone:
                        new_scores[tid] = score.model_copy(update={"golden_test_case_id": None})
            self._store(kept, new_scores)
            return result

    def list_scores(self, project_id: UUID) -> list[GoldenScore]:
        with self._lock:
            _, scores = self._load()
            return [s.model_copy(deep=True) for s in scores.values() if s.project_id == project_id]

    def save_score(self, score: GoldenScore) -> GoldenScore:
        with self._lock:
            cases, scores = self._load()
            scores = dict(scores)
            scores[score.test_case_id] = score.model_copy(deep=True)
            self._store(cases, scores)
        return score

    def delete_score(self, test_case_id: UUID) -> None:
        with self._lock:
            cases, scores = self._load()
            if test_case_id in scores:
                scores = dict(scores)
                del scores[test_case_id]
                self._store(cases, scores)

    def delete_for_project(self, project_id: UUID) -> None:
        with self._lock:
            cases, scores = self._load()
            kept_cases = {k: v for k, v in cases.items() if v.project_id != project_id}
            kept_scores = {k: v for k, v in scores.items() if v.project_id != project_id}
            if len(kept_cases) != len(cases) or len(kept_scores) != len(scores):
                self._store(kept_cases, kept_scores)


class JsonGoldenRepository(InMemoryGoldenRepository):
    _file_lock = threading.RLock()

    def __init__(self, path: Path | None = None):
        super().__init__()
        self.path = Path(path or GOLDEN_STORE_PATH)
        self._lock = self._file_lock

    def _load(self) -> tuple[dict[UUID, GoldenTestCase], dict[UUID, GoldenScore]]:
        if not self.path.exists():
            return {}, {}
        text = self.path.read_text(encoding="utf-8")
        if not text.strip():
            return {}, {}
        # A damaged file raises; reading it as empty would let the next write
        # replace every project's golden set.
        raw = json.loads(text)
        cases = {UUID(k): GoldenTestCase.model_validate(v) for k, v in raw.get("cases", {}).items()}
        scores = {UUID(k): GoldenScore.model_validate(v) for k, v in raw.get("scores", {}).items()}
        return cases, scores

    def _store(self, cases: dict[UUID, GoldenTestCase], scores: dict[UUID, GoldenScore]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "cases": {str(k): v.model_dump(mode="json") for k, v in cases.items()},
            "scores": {str(k): v.model_dump(mode="json") for k, v in scores.items()},
        }
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".golden_store_", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, indent=2)
            os.replace(tmp, self.path)
        except Exception:
            if os.path.exists(tmp):
                os.remove(tmp)
            raise


_repository: GoldenRepository | None = None
_repository_lock = threading.Lock()


def get_golden_repository() -> GoldenRepository:
    """The golden store for the active repository provider (json or postgres)."""
    global _repository
    with _repository_lock:
        if _repository is None:
            from backend.config.settings import get_settings

            if get_settings().repository.provider == "postgres":
                from backend.repository.postgres_golden_repository import PostgresGoldenRepository

                _repository = PostgresGoldenRepository()
            else:
                _repository = JsonGoldenRepository()
        return _repository


def set_golden_repository(repository: GoldenRepository | None) -> None:
    """Swap the active store. Tests use this; None goes back to the provider default."""
    global _repository
    with _repository_lock:
        _repository = repository
