"""Add site_reader_enabled to projects (spec 0025). Off for every project, existing ones included.

Revision ID: e3b9a7d5c482
Revises: d8a4f6c2e170
Create Date: 2026-12-20
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e3b9a7d5c482"
down_revision: Union[str, Sequence[str], None] = "d8a4f6c2e170"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "projects",
        sa.Column("site_reader_enabled", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("projects", "site_reader_enabled")
