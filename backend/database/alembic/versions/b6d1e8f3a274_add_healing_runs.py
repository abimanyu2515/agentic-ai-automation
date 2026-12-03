"""Add saved healing runs (spec 0011 amendment).

Creates `healing_runs`.

Revision ID: b6d1e8f3a274
Revises: a3e7c1f9d052
Create Date: 2026-12-03
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "b6d1e8f3a274"
down_revision: Union[str, Sequence[str], None] = "a3e7c1f9d052"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "healing_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("test_case_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("test_case_title", sa.Text(), nullable=False, server_default=sa.text("''")),
        sa.Column("requested_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("stage", sa.String(30), nullable=False),
        sa.Column("outcome", sa.String(20), nullable=True),
        sa.Column("message", sa.Text(), nullable=False, server_default=sa.text("''")),
        sa.Column("locator_heals", sa.JSON(), nullable=False),
        sa.Column("script_heals", sa.JSON(), nullable=False),
        sa.Column("test_status", sa.String(20), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_healing_runs_project_started", "healing_runs", ["project_id", "started_at"])


def downgrade() -> None:
    op.drop_index("ix_healing_runs_project_started", table_name="healing_runs")
    op.drop_table("healing_runs")
