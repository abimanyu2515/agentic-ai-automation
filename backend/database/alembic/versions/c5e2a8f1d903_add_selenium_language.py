"""Add the Selenium language settings to projects (spec 0029).

Every project, existing ones included, writes Selenium in Python with the per
test case choice off, which is what the app did before.

Revision ID: c5e2a8f1d903
Revises: b4d1e7f9a027
Create Date: 2026-12-22
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c5e2a8f1d903"
down_revision: Union[str, Sequence[str], None] = "b4d1e7f9a027"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "projects",
        sa.Column("selenium_language", sa.String(length=20), server_default=sa.text("'python'"), nullable=False),
    )
    op.add_column(
        "projects",
        sa.Column("selenium_language_per_test_case", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("projects", "selenium_language_per_test_case")
    op.drop_column("projects", "selenium_language")
