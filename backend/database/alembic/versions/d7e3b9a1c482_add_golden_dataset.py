"""Add golden dataset tables.

Creates `golden_test_cases` (each project's own reference test cases) and
`golden_scores` (one stored LLM judgment per test case), spec 0023. Both are
removed with their project; a score goes with its test case.

Revision ID: d7e3b9a1c482
Revises: c3a9e7d15b20
Create Date: 2026-12-08
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "d7e3b9a1c482"
down_revision: Union[str, Sequence[str], None] = "c3a9e7d15b20"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "golden_test_cases",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("ref_id", sa.String(50), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("preconditions", sa.JSON(), nullable=False),
        sa.Column("steps", sa.JSON(), nullable=False),
        sa.Column("expected_result", sa.Text(), nullable=False),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("source_ref", sa.Text(), nullable=True),
        sa.Column("source_test_case_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("ai_provenance", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.String(255), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_golden_test_cases_project_id", "golden_test_cases", ["project_id"])
    op.create_index("ix_golden_test_cases_source_test_case_id", "golden_test_cases", ["source_test_case_id"])
    op.create_index(
        "uq_golden_test_cases_project_ref", "golden_test_cases", ["project_id", "ref_id"], unique=True
    )

    op.create_table(
        "golden_scores",
        sa.Column(
            "test_case_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("test_cases.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("verdict", sa.String(20), nullable=False),
        sa.Column("reason", sa.String(200), nullable=False, server_default=""),
        sa.Column(
            "golden_test_case_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("golden_test_cases.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("golden_ref_id", sa.String(50), nullable=True),
        sa.Column("golden_title", sa.String(200), nullable=True),
        sa.Column("test_case_hash", sa.String(64), nullable=False),
        sa.Column("golden_set_fingerprint", sa.String(64), nullable=False),
        sa.Column("ai_provenance", sa.JSON(), nullable=False),
        sa.Column("scored_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_golden_scores_project_id", "golden_scores", ["project_id"])
    op.create_index("ix_golden_scores_golden_test_case_id", "golden_scores", ["golden_test_case_id"])


def downgrade() -> None:
    op.drop_index("ix_golden_scores_golden_test_case_id", table_name="golden_scores")
    op.drop_index("ix_golden_scores_project_id", table_name="golden_scores")
    op.drop_table("golden_scores")
    op.drop_index("uq_golden_test_cases_project_ref", table_name="golden_test_cases")
    op.drop_index("ix_golden_test_cases_source_test_case_id", table_name="golden_test_cases")
    op.drop_index("ix_golden_test_cases_project_id", table_name="golden_test_cases")
    op.drop_table("golden_test_cases")
