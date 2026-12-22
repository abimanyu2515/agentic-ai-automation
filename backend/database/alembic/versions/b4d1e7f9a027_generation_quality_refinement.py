"""Quality refinement before review and reviewer feedback (spec 0027).

Nullable quality report columns on scenarios and test cases, and the
generation_feedback table. Bug reports keep their report in `payload`.

Revision ID: b4d1e7f9a027
Revises: e3b9a7d5c482
Create Date: 2026-12-22
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "b4d1e7f9a027"
down_revision: Union[str, Sequence[str], None] = "e3b9a7d5c482"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("scenarios", sa.Column("quality_report", sa.JSON(), nullable=True))
    op.add_column("test_cases", sa.Column("quality_report", sa.JSON(), nullable=True))
    op.add_column("test_cases", sa.Column("script_quality_report", sa.JSON(), nullable=True))
    op.create_table(
        "generation_feedback",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "project_id", postgresql.UUID(as_uuid=True),
            sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column("artifact_type", sa.String(20), nullable=False),
        sa.Column("artifact_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("decision", sa.String(20), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("changes", sa.JSON(), nullable=False),
        sa.Column("quality_score_at_review", sa.Float(), nullable=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_generation_feedback_project_type_created",
        "generation_feedback",
        ["project_id", "artifact_type", "created_at"],
    )
    op.execute("ALTER TABLE generation_feedback ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    op.drop_index("ix_generation_feedback_project_type_created", table_name="generation_feedback")
    op.drop_table("generation_feedback")
    op.drop_column("test_cases", "script_quality_report")
    op.drop_column("test_cases", "quality_report")
    op.drop_column("scenarios", "quality_report")
