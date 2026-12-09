"""PostgreSQL healing run store (spec 0011, saved healing runs amendment).

Each call uses its own short lived session. Any failure rolls the session back
and closes it before the error is raised, so a failed transaction is never reused.
"""

from __future__ import annotations

from contextlib import contextmanager
from uuid import UUID

from sqlalchemy import case, delete, select

from backend.database.request_session import data_session
from backend.database.db_models import HealingRunDB
from backend.models.healing_run import HEALING_RUNS_KEEP, RUNNING, HealingRun
from backend.repository.healing_run_store import HealingRunStore

_FIELDS = tuple(name for name in HealingRun.model_fields if name != "id")


def _run(row: HealingRunDB) -> HealingRun:
    return HealingRun(id=row.id, **{name: getattr(row, name) for name in _FIELDS})


def _apply(row: HealingRunDB, run: HealingRun) -> None:
    for name in _FIELDS:
        setattr(row, name, getattr(run, name))



def _committed(session):
    """Yield the session, commit after the block, roll back on any error."""
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise

class PostgresHealingRunStore(HealingRunStore):
    def __init__(self, session_factory=None):
        # None: the request's session inside a request, else a short one
        # (spec 0022). Tests pass a sessionmaker on their own engine.
        self._session_factory = session_factory

    @contextmanager
    def _session(self):
        if self._session_factory is None:
            with data_session() as session:
                yield from _committed(session)
            return
        session = self._session_factory()
        try:
            yield from _committed(session)
        finally:
            session.close()

    def save(self, run: HealingRun) -> None:
        with self._session() as session:
            row = session.get(HealingRunDB, run.id)
            if row is None:
                row = HealingRunDB(id=run.id)
                _apply(row, run)
                session.add(row)
            else:
                _apply(row, run)
            session.flush()
            expired = session.scalars(
                select(HealingRunDB.id)
                .where(HealingRunDB.project_id == run.project_id, HealingRunDB.status != RUNNING)
                .order_by(HealingRunDB.started_at.desc())
                .offset(HEALING_RUNS_KEEP)
            ).all()
            if expired:
                session.execute(delete(HealingRunDB).where(HealingRunDB.id.in_(expired)))

    def get(self, project_id: UUID, run_id: UUID) -> HealingRun | None:
        with self._session() as session:
            row = session.get(HealingRunDB, run_id)
            return _run(row) if row is not None and row.project_id == project_id else None

    def list_runs(self, project_id: UUID, limit: int) -> list[HealingRun]:
        with self._session() as session:
            rows = session.scalars(
                select(HealingRunDB)
                .where(HealingRunDB.project_id == project_id)
                .order_by(case((HealingRunDB.status == RUNNING, 0), else_=1), HealingRunDB.started_at.desc())
                .limit(limit)
            ).all()
            return [_run(row) for row in rows]

    def delete(self, project_id: UUID, run_ids: list[UUID]) -> None:
        if not run_ids:
            return
        with self._session() as session:
            session.execute(
                delete(HealingRunDB).where(HealingRunDB.project_id == project_id, HealingRunDB.id.in_(run_ids))
            )

    def interrupt_running(self, message: str) -> int:
        with self._session() as session:
            rows = session.scalars(select(HealingRunDB).where(HealingRunDB.status == RUNNING)).all()
            for row in rows:
                run = _run(row)
                run.interrupt(message)
                _apply(row, run)
            return len(rows)
