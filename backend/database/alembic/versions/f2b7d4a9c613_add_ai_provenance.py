"""Add ai_provenance to scenarios, test cases, executions and script heals (spec 0017).

Revision ID: f2b7d4a9c613
Revises: b6d1e8f3a274
Create Date: 2026-12-05
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f2b7d4a9c613"
down_revision: Union[str, Sequence[str], None] = "b6d1e8f3a274"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLES = ("scenarios", "test_cases", "executions", "test_case_script_heals")


def upgrade() -> None:
    for table in _TABLES:
        op.add_column(
            table,
            sa.Column("ai_provenance", sa.JSON(), server_default=sa.text("'{}'"), nullable=False),
        )


def downgrade() -> None:
    for table in _TABLES:
        op.drop_column(table, "ai_provenance")
