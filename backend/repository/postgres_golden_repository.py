"""PostgreSQL golden dataset store (spec 0023).

Each call uses its own session from `data_session()` (the request's inside a
request, spec 0022). Any failure rolls the session back before the error is
raised, so a failed transaction is never reused.

`mutate` takes a transaction scoped advisory lock on the project first, so two
imports of one project never interleave and the cap check (AC-11) sees the
set it writes over. Deletes are flushed before inserts, so a Replace that
brings back the same ref ids never trips the unique index.
"""

from contextlib import contextmanager
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import delete, select, text, update

from backend.database.db_models import GoldenScoreDB, GoldenTestCaseDB
from backend.database.request_session import data_session
from backend.models.golden import GoldenScore, GoldenTestCase
from backend.repository.golden_repository import GoldenRepository, Mutation, R

_CASE_COLUMNS = (
    "project_id", "ref_id", "title", "preconditions", "steps", "expected_result", "source",
    "source_ref", "source_test_case_id", "ai_provenance", "created_by", "created_at", "updated_at",
)
_SCORE_COLUMNS = (
    "project_id", "score", "verdict", "reason", "golden_test_case_id", "golden_ref_id", "golden_title",
    "test_case_hash", "golden_set_fingerprint", "ai_provenance", "scored_at",
)


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _case(row: GoldenTestCaseDB) -> GoldenTestCase:
    values = {name: getattr(row, name) for name in _CASE_COLUMNS}
    values["created_at"], values["updated_at"] = _utc(row.created_at), _utc(row.updated_at)
    return GoldenTestCase.model_validate({"id": row.id, **values})


def _case_columns(case: GoldenTestCase) -> dict:
    as_json = case.model_dump(mode="json", include={"ai_provenance"})
    values = {**case.model_dump(exclude={"id", "ai_provenance"}), **as_json}
    values["source"] = case.source.value
    return {name: values[name] for name in _CASE_COLUMNS}


def _score(row: GoldenScoreDB) -> GoldenScore:
    values = {name: getattr(row, name) for name in _SCORE_COLUMNS}
    values["scored_at"] = _utc(row.scored_at)
    return GoldenScore.model_validate({"test_case_id": row.test_case_id, **values})


def _score_columns(score: GoldenScore) -> dict:
    as_json = score.model_dump(mode="json", include={"ai_provenance"})
    values = {**score.model_dump(exclude={"test_case_id", "ai_provenance"}), **as_json}
    values["verdict"] = score.verdict.value
    return {name: values[name] for name in _SCORE_COLUMNS}


def _lock_key(project_id: UUID) -> int:
    return int.from_bytes(project_id.bytes[:8], "big", signed=True)


class PostgresGoldenRepository(GoldenRepository):
    @contextmanager
    def _session(self):
        with data_session() as session:
            try:
                yield session
                session.commit()
            except Exception:
                session.rollback()
                raise

    def list_cases(self, project_id: UUID) -> list[GoldenTestCase]:
        with self._session() as session:
            rows = session.scalars(select(GoldenTestCaseDB).where(GoldenTestCaseDB.project_id == project_id)).all()
            cases = [_case(row) for row in rows]
        return sorted(cases, key=lambda c: (c.ref_id.lower(), c.ref_id))

    def get_case(self, project_id: UUID, golden_id: UUID) -> GoldenTestCase | None:
        with self._session() as session:
            row = session.get(GoldenTestCaseDB, golden_id)
            if row is None or row.project_id != project_id:
                return None
            return _case(row)

    def mutate(self, project_id: UUID, fn: Mutation) -> R:
        with self._session() as session:
            if session.get_bind().dialect.name == "postgresql":
                session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _lock_key(project_id)})
            rows = {
                row.id: row
                for row in session.scalars(
                    select(GoldenTestCaseDB).where(GoldenTestCaseDB.project_id == project_id)
                ).all()
            }
            current = sorted((_case(row) for row in rows.values()), key=lambda c: (c.ref_id.lower(), c.ref_id))
            new_cases, result = fn(current)
            for case in new_cases:
                if case.project_id != project_id:
                    raise ValueError("A golden case belongs to another project")
            refs = [c.ref_id.strip().lower() for c in new_cases]
            if len(refs) != len(set(refs)):
                raise ValueError("Golden case ref ids must be unique within a project")

            new_ids = {c.id for c in new_cases}
            gone = [rid for rid in rows if rid not in new_ids]
            if gone:
                session.execute(
                    update(GoldenScoreDB)
                    .where(GoldenScoreDB.golden_test_case_id.in_(gone))
                    .values(golden_test_case_id=None)
                )
                session.execute(delete(GoldenTestCaseDB).where(GoldenTestCaseDB.id.in_(gone)))
                for rid in gone:
                    session.expunge(rows.pop(rid))
            # A ref id that moves between kept cases must not collide halfway.
            for case in new_cases:
                row = rows.get(case.id)
                if row is not None and row.ref_id != case.ref_id:
                    row.ref_id = f"~{case.id}"[:50]
            session.flush()
            for case in new_cases:
                columns = _case_columns(case)
                row = rows.get(case.id)
                if row is None:
                    session.add(GoldenTestCaseDB(id=case.id, **columns))
                else:
                    for name, value in columns.items():
                        setattr(row, name, value)
            session.flush()
            return result

    def list_scores(self, project_id: UUID) -> list[GoldenScore]:
        with self._session() as session:
            rows = session.scalars(select(GoldenScoreDB).where(GoldenScoreDB.project_id == project_id)).all()
            return [_score(row) for row in rows]

    def save_score(self, score: GoldenScore) -> GoldenScore:
        columns = _score_columns(score)
        with self._session() as session:
            row = session.get(GoldenScoreDB, score.test_case_id)
            if row is None:
                session.add(GoldenScoreDB(test_case_id=score.test_case_id, **columns))
            else:
                for name, value in columns.items():
                    setattr(row, name, value)
        return score

    def delete_score(self, test_case_id: UUID) -> None:
        with self._session() as session:
            session.execute(delete(GoldenScoreDB).where(GoldenScoreDB.test_case_id == test_case_id))

    def delete_for_project(self, project_id: UUID) -> None:
        with self._session() as session:
            session.execute(delete(GoldenScoreDB).where(GoldenScoreDB.project_id == project_id))
            session.execute(delete(GoldenTestCaseDB).where(GoldenTestCaseDB.project_id == project_id))
