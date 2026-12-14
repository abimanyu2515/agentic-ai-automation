"""Add record_video to test cases. Off for every test case, existing ones included.

Revision ID: c5d8f2a1b746
Revises: b9f4e1c7d352
Create Date: 2026-12-14
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c5d8f2a1b746"
down_revision: Union[str, Sequence[str], None] = "b9f4e1c7d352"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "test_cases",
        sa.Column("record_video", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("test_cases", "record_video")
