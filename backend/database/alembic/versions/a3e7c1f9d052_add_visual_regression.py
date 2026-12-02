"""Add visual regression reports, baselines, and project settings.

Creates `visual_reports` (one per test run or standalone check) and
`visual_baselines` (versions of each page's approved screenshot, one active
per page and viewport) for the Visual Regression Agent (spec 0013), and adds
the project's visual settings.

Revision ID: a3e7c1f9d052
Revises: d9b4f2a6c871
Create Date: 2026-11-30
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "a3e7c1f9d052"
down_revision: Union[str, Sequence[str], None] = "d9b4f2a6c871"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("projects", sa.Column("visual_enabled", sa.Boolean(), nullable=False, server_default=sa.text("false")))
    op.add_column("projects", sa.Column("visual_gate_mode", sa.String(10), nullable=False, server_default="warn"))
    op.add_column("projects", sa.Column("visual_threshold_percent", sa.Float(), nullable=False, server_default=sa.text("0.1")))
    op.add_column("projects", sa.Column("visual_mask_selectors", sa.JSON(), nullable=False, server_default=sa.text("'[]'")))

    op.create_table(
        "visual_reports",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source", sa.String(20), nullable=False, server_default="execution"),
        sa.Column("execution_id", postgresql.UUID(as_uuid=True), nullable=True, unique=True),
        sa.Column("batch_id", sa.String(100), nullable=True),
        sa.Column("test_case_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="succeeded"),
        sa.Column("error", sa.String(50), nullable=True),
        sa.Column("login_status", sa.String(20), nullable=False, server_default="not_requested"),
        sa.Column("viewport", sa.String(20), nullable=False, server_default=""),
        sa.Column("gate_mode", sa.String(10), nullable=False, server_default="warn"),
        sa.Column("threshold_percent", sa.Float(), nullable=False, server_default=sa.text("0.1")),
        sa.Column("scanned", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("pages", sa.JSON(), nullable=False),
        sa.Column("counts", sa.JSON(), nullable=False),
        sa.Column("truncated", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_visual_reports_batch_id", "visual_reports", ["batch_id"])
    op.create_index("ix_visual_reports_project_created", "visual_reports", ["project_id", "created_at"])
    op.create_index(
        "uq_visual_reports_active_scan", "visual_reports", ["project_id"], unique=True,
        postgresql_where=sa.text("source = 'scan' AND status IN ('queued', 'running')"),
    )

    op.create_table(
        "visual_baselines",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("path_key", sa.String(2048), nullable=False),
        sa.Column("url", sa.Text(), nullable=False, server_default=""),
        sa.Column("viewport", sa.String(20), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("image_file", sa.String(200), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("height", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("source_report_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("approved_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("project_id", "path_key", "viewport", "version", name="uq_visual_baselines_version"),
    )
    op.create_index("ix_visual_baselines_project_key", "visual_baselines", ["project_id", "path_key", "viewport"])
    op.create_index(
        "uq_visual_baselines_active", "visual_baselines", ["project_id", "path_key", "viewport"], unique=True,
        postgresql_where=sa.text("active"),
    )


def downgrade() -> None:
    op.drop_index("uq_visual_baselines_active", table_name="visual_baselines")
    op.drop_index("ix_visual_baselines_project_key", table_name="visual_baselines")
    op.drop_table("visual_baselines")
    op.drop_index("uq_visual_reports_active_scan", table_name="visual_reports")
    op.drop_index("ix_visual_reports_project_created", table_name="visual_reports")
    op.drop_index("ix_visual_reports_batch_id", table_name="visual_reports")
    op.drop_table("visual_reports")
    op.drop_column("projects", "visual_mask_selectors")
    op.drop_column("projects", "visual_threshold_percent")
    op.drop_column("projects", "visual_gate_mode")
    op.drop_column("projects", "visual_enabled")
