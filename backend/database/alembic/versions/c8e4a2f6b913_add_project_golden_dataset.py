"""Add the golden dataset fields to projects (spec 0014, AC-24).

Six nullable columns, all null when a project has no golden file. No backfill.

Revision ID: c8e4a2f6b913
Revises: b6d1e8f3a274
Create Date: 2026-12-05
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "c8e4a2f6b913"
down_revision: Union[str, Sequence[str], None] = "b6d1e8f3a274"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("projects", sa.Column("golden_dataset_filename", sa.String(255), nullable=True))
    op.add_column("projects", sa.Column("golden_dataset_format", sa.String(10), nullable=True))
    op.add_column("projects", sa.Column("golden_dataset_size", sa.Integer(), nullable=True))
    op.add_column("projects", sa.Column("golden_dataset_case_count", sa.Integer(), nullable=True))
    op.add_column("projects", sa.Column("golden_dataset_uploaded_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("projects", sa.Column("golden_dataset_uploaded_by", postgresql.UUID(as_uuid=True), nullable=True))


def downgrade() -> None:
    for name in ("uploaded_by", "uploaded_at", "case_count", "size", "format", "filename"):
        op.drop_column("projects", f"golden_dataset_{name}")
