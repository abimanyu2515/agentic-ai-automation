"""PostgreSQL reviewer feedback store (spec 0027).

Each call uses its own session from `data_session()` (the request's inside a
request, spec 0022). Any failure rolls the session back before the error is
raised, so a failed transaction is never reused.
"""

from contextlib import contextmanager
from datetime import timezone
from uuid import UUID

from sqlalchemy import delete, select

from backend.database.db_models import GenerationFeedbackDB
from backend.database.request_session import data_session
from backend.models.quality import ArtifactType, GenerationFeedback
from backend.repository.feedback_repository import FeedbackRepository

_COLUMNS = (
    "project_id", "artifact_type", "artifact_id", "decision", "reason", "changes",
    "quality_score_at_review", "user_id", "created_at",
)


def _feedback(row: GenerationFeedbackDB) -> GenerationFeedback:
    values = {name: getattr(row, name) for name in _COLUMNS}
    if values["created_at"].tzinfo is None:
        values["created_at"] = values["created_at"].replace(tzinfo=timezone.utc)
    return GenerationFeedback.model_validate({"id": row.id, **values})


class PostgresFeedbackRepository(FeedbackRepository):
    @contextmanager
    def _session(self):
        with data_session() as session:
            try:
                yield session
                session.commit()
            except Exception:
                session.rollback()
                raise

    def add(self, feedback, keep):
        values = feedback.model_dump(mode="json", include={"changes"})
        with self._session() as session:
            session.add(GenerationFeedbackDB(
                id=feedback.id,
                project_id=feedback.project_id,
                artifact_type=feedback.artifact_type.value,
                artifact_id=feedback.artifact_id,
                decision=feedback.decision.value,
                reason=feedback.reason,
                changes=values["changes"],
                quality_score_at_review=feedback.quality_score_at_review,
                user_id=feedback.user_id,
                created_at=feedback.created_at,
            ))
            session.flush()
            stale = session.scalars(
                select(GenerationFeedbackDB.id)
                .where(
                    GenerationFeedbackDB.project_id == feedback.project_id,
                    GenerationFeedbackDB.artifact_type == feedback.artifact_type.value,
                )
                .order_by(GenerationFeedbackDB.created_at.desc())
                .offset(keep)
            ).all()
            if stale:
                session.execute(delete(GenerationFeedbackDB).where(GenerationFeedbackDB.id.in_(stale)))
        return feedback

    def list(self, project_id: UUID, artifact_type: ArtifactType | None = None, limit: int = 100):
        with self._session() as session:
            stmt = select(GenerationFeedbackDB).where(GenerationFeedbackDB.project_id == project_id)
            if artifact_type is not None:
                stmt = stmt.where(GenerationFeedbackDB.artifact_type == artifact_type.value)
            stmt = stmt.order_by(GenerationFeedbackDB.created_at.desc()).limit(limit)
            return [_feedback(row) for row in session.scalars(stmt).all()]

    def delete_project(self, project_id: UUID) -> int:
        with self._session() as session:
            result = session.execute(
                delete(GenerationFeedbackDB).where(GenerationFeedbackDB.project_id == project_id)
            )
            return result.rowcount or 0
