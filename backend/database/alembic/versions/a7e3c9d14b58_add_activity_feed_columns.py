"""Add the activity feed columns and indexes to audit_logs (spec dashboard-activity-feed).

Revision ID: a7e3c9d14b58
Revises: d8a4f6c2e170
Create Date: 2026-12-21
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "a7e3c9d14b58"
down_revision: Union[str, Sequence[str], None] = "d8a4f6c2e170"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("audit_logs", sa.Column("project_ref", postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column("audit_logs", sa.Column("record_type", sa.String(40), nullable=True))
    op.add_column("audit_logs", sa.Column("record_id", sa.String(64), nullable=True))
    op.add_column("audit_logs", sa.Column("summary", sa.String(300), nullable=True))
    op.add_column("audit_logs", sa.Column("actor_label", sa.String(80), nullable=True))
    op.create_index("ix_audit_logs_project_ref", "audit_logs", ["project_ref"])
    op.create_index("ix_audit_logs_feed", "audit_logs", ["project_ref", "timestamp", "id"])
    op.create_index("ix_audit_logs_feed_time", "audit_logs", ["timestamp", "id"])


def downgrade() -> None:
    op.drop_index("ix_audit_logs_feed_time", table_name="audit_logs")
    op.drop_index("ix_audit_logs_feed", table_name="audit_logs")
    op.drop_index("ix_audit_logs_project_ref", table_name="audit_logs")
    for column in ("actor_label", "summary", "record_id", "record_type", "project_ref"):
        op.drop_column("audit_logs", column)
