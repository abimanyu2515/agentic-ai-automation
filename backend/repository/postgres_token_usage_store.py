import logging

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from backend.database.request_session import data_session
from backend.database.db_models import TokenUsageDB
from backend.models.token_usage import TokenUsageFilters, TokenUsageRecord
from backend.repository.token_usage_store import TokenUsageStore

logger = logging.getLogger(__name__)

_FIELDS = tuple(TokenUsageRecord.model_fields)


class PostgresTokenUsageStore(TokenUsageStore):
    """Uses a short lived session per call. Every failure rolls back and closes it."""

    def add_many(self, records: list[TokenUsageRecord]) -> None:
        if not records:
            return
        with data_session() as session:
            try:
                session.add_all(
                    TokenUsageDB(**{field: getattr(record, field) for field in _FIELDS})
                    for record in records
                )
                session.commit()
            except SQLAlchemyError:
                session.rollback()
                raise

    def query(self, filters: TokenUsageFilters) -> list[TokenUsageRecord]:
        statement = select(TokenUsageDB)
        if filters.start:
            statement = statement.where(TokenUsageDB.created_at >= filters.start)
        if filters.end:
            statement = statement.where(TokenUsageDB.created_at < filters.end)
        if filters.project_id:
            statement = statement.where(TokenUsageDB.project_id == filters.project_id)
        if filters.exclude_unassigned:
            statement = statement.where(TokenUsageDB.project_id.is_not(None))
        if filters.project_ids is not None:
            statement = statement.where(
                TokenUsageDB.project_id.in_(filters.project_ids) | TokenUsageDB.project_id.is_(None)
            )
        for field in ("agent", "model", "role", "provider", "status", "operation"):
            value = getattr(filters, field)
            if value:
                statement = statement.where(getattr(TokenUsageDB, field) == value)
        statement = statement.order_by(TokenUsageDB.created_at)

        with data_session() as session:
            try:
                rows = session.scalars(statement).all()
                return [
                    TokenUsageRecord.model_validate({field: getattr(row, field) for field in _FIELDS})
                    for row in rows
                ]
            except SQLAlchemyError:
                session.rollback()
                raise
