"""Add the failure analysis status of a run (spec 0024).

Adds the nullable `executions.analysis_status` (a plain string, not a native
enum) and `executions.analyzed_at` columns, plus the
`(analysis_status, executed_at)` index the startup sweep reads. No backfill:
runs saved before this change keep a null status.

The test suite's `create_all` can add these columns to the dev database before
Alembic runs, so each column and the index are added only when missing.

Revision ID: e4b8c2f6a017
Revises: d7e3b9a1c482
Create Date: 2026-12-09
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e4b8c2f6a017"
down_revision: Union[str, Sequence[str], None] = "d7e3b9a1c482"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "executions"
INDEX = "ix_executions_analysis_status_executed_at"


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    columns = {column["name"] for column in inspector.get_columns(TABLE)}
    if "analysis_status" not in columns:
        op.add_column(TABLE, sa.Column("analysis_status", sa.String(16), nullable=True))
    if "analyzed_at" not in columns:
        op.add_column(TABLE, sa.Column("analyzed_at", sa.DateTime(timezone=True), nullable=True))
    existing = {index["name"] for index in sa.inspect(op.get_bind()).get_indexes(TABLE)}
    if INDEX not in existing:
        op.create_index(INDEX, TABLE, ["analysis_status", "executed_at"])


def downgrade() -> None:
    op.drop_index(INDEX, table_name=TABLE)
    op.drop_column(TABLE, "analyzed_at")
    op.drop_column(TABLE, "analysis_status")
