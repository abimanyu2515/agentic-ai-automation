"""Add run_files, the tracking table of stored run files (spec 0026).

Also switches row level security on for `alembic_version`, which Alembic creates
without it. The app connects as the table owner, so it is not limited. With no
policies, everyone else is refused, and that keeps Supabase's web API out.

Revision ID: d8a4f6c2e170
Revises: c5d8f2a1b746
Create Date: 2026-12-17
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "d8a4f6c2e170"
down_revision: Union[str, Sequence[str], None] = "c5d8f2a1b746"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "run_files",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("owner_type", sa.String(30), nullable=False),
        sa.Column("owner_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("kind", sa.String(30), nullable=False),
        sa.Column("file_name", sa.String(255), nullable=False),
        sa.Column("object_path", sa.String(300), nullable=False),
        sa.Column("content_type", sa.String(100), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "uq_run_files_owner_file", "run_files", ["owner_type", "owner_id", "kind", "file_name"], unique=True
    )
    op.create_index("uq_run_files_object_path", "run_files", ["object_path"], unique=True)
    op.create_index("ix_run_files_status_expires_at", "run_files", ["status", "expires_at"])
    op.create_index("ix_run_files_project_id", "run_files", ["project_id"])
    op.execute("ALTER TABLE run_files ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE alembic_version ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    # alembic_version keeps row level security: switching it off would only expose it.
    op.drop_table("run_files")
