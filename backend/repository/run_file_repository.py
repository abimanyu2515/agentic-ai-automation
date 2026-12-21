"""
Persistence of `run_files` (spec 0026).

One SQL repository serves both providers: the JSON provider uses its SQLite
fallback. Every call uses `data_session()` and returns plain `RunFile` objects,
so no caller needs a session while it talks to file storage.
"""

from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Iterable, Iterator
from uuid import UUID

from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.database.db_models import RunFileDB
from backend.database.request_session import data_session
from backend.models.run_file import RunFile, RunFileStatus


def _utc(value: datetime | None) -> datetime | None:
    # SQLite drops the time zone. Every value is written in UTC.
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _to_model(row: RunFileDB) -> RunFile:
    values = {field: getattr(row, field) for field in RunFile.model_fields}
    for field in ("created_at", "expires_at", "deleted_at"):
        values[field] = _utc(values[field])
    return RunFile(**values)


@contextmanager
def _session() -> Iterator[Session]:
    with data_session() as session:
        try:
            yield session
        except Exception:
            session.rollback()
            raise


class RunFileRepository:
    def add(self, file: RunFile) -> bool:
        """False when the owner already has a file of this kind and name."""
        try:
            with _session() as session:
                session.add(RunFileDB(**{**file.model_dump(), "status": file.status.value}))
                session.commit()
        except IntegrityError:
            return False
        return True

    def get(self, file_id: UUID) -> RunFile | None:
        return self._first(RunFileDB.id == file_id)

    def find(self, owner_type: str, owner_id: UUID, kind: str, file_name: str) -> RunFile | None:
        return self._first(
            RunFileDB.owner_type == owner_type, RunFileDB.owner_id == owner_id,
            RunFileDB.kind == kind, RunFileDB.file_name == file_name,
        )

    def list_for_owner(self, owner_type: str, owner_id: UUID) -> list[RunFile]:
        """Oldest first, so step screenshots keep their order."""
        return self._all(
            select(RunFileDB)
            .where(RunFileDB.owner_type == owner_type, RunFileDB.owner_id == owner_id)
            .order_by(RunFileDB.created_at, RunFileDB.file_name)
        )

    def list_due(self, now: datetime, limit: int) -> list[RunFile]:
        """Files whose time has passed, whatever their status. A file with no
        expiry is an active baseline and is never due."""
        return self._all(
            select(RunFileDB)
            .where(RunFileDB.expires_at <= now, RunFileDB.status != RunFileStatus.EXPIRED.value)
            .order_by(RunFileDB.expires_at, RunFileDB.id)
            .limit(limit)
        )

    def replace_content(self, file_id: UUID, size_bytes: int, status: RunFileStatus) -> None:
        """The same file was captured again. Its dates don't change."""
        self._update(
            update(RunFileDB).where(RunFileDB.id == file_id)
            .values(size_bytes=size_bytes, status=status.value, attempts=0, last_error=None)
        )

    def mark_stored(self, file_id: UUID) -> None:
        self._update(
            update(RunFileDB).where(RunFileDB.id == file_id, RunFileDB.status == RunFileStatus.PENDING.value)
            .values(status=RunFileStatus.STORED.value, attempts=RunFileDB.attempts + 1, last_error=None)
        )

    def record_upload_error(self, file_id: UUID, error: str) -> None:
        self._update(
            update(RunFileDB).where(RunFileDB.id == file_id)
            .values(attempts=RunFileDB.attempts + 1, last_error=error)
        )

    def mark_expired(self, file_ids: Iterable[UUID], deleted_at: datetime) -> None:
        self._update(
            update(RunFileDB).where(RunFileDB.id.in_(list(file_ids)))
            .values(status=RunFileStatus.EXPIRED.value, deleted_at=deleted_at)
        )

    def set_expiry(self, file_id: UUID, expires_at: datetime | None, now: datetime) -> bool:
        """None means never. False, and no change, when the file's time has
        already passed: it is gone, even before the hourly check removes it."""
        return self._update(
            update(RunFileDB).where(
                RunFileDB.id == file_id, RunFileDB.status != RunFileStatus.EXPIRED.value,
                or_(RunFileDB.expires_at.is_(None), RunFileDB.expires_at > now),
            ).values(expires_at=expires_at)
        ) > 0

    def expire_project(self, project_id: UUID, now: datetime) -> None:
        """Every file of the project expires now, active baselines included."""
        self._update(
            update(RunFileDB).where(
                RunFileDB.project_id == project_id, or_(RunFileDB.expires_at.is_(None), RunFileDB.expires_at > now),
            ).values(expires_at=now)
        )

    def change_owner(self, owner_type: str, old_id: UUID, new_id: UUID) -> None:
        self._update(
            update(RunFileDB).where(RunFileDB.owner_type == owner_type, RunFileDB.owner_id == old_id)
            .values(owner_id=new_id)
        )

    @staticmethod
    def _first(*conditions) -> RunFile | None:
        with _session() as session:
            row = session.execute(select(RunFileDB).where(*conditions)).scalar_one_or_none()
            return _to_model(row) if row else None

    @staticmethod
    def _all(query) -> list[RunFile]:
        with _session() as session:
            return [_to_model(row) for row in session.execute(query).scalars()]

    @staticmethod
    def _update(statement) -> int:
        """How many rows changed."""
        with _session() as session:
            changed = session.execute(statement.execution_options(synchronize_session=False)).rowcount
            session.commit()
            # A request reuses its session, so a later read must not see old rows.
            session.expire_all()
            return changed
