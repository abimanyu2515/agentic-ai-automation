"""Join the two migration heads and drop the project golden file columns.

The golden dataset moved to its own tables (spec 0023, d7e3b9a1c482), so the
six `projects.golden_dataset_*` columns of c8e4a2f6b913 are no longer read.
Each column is dropped only when present, since a database can reach this
revision with either branch applied first.

Revision ID: b9f4e1c7d352
Revises: a5e9c3d7f218, e4b8c2f6a017
Create Date: 2026-12-09
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "b9f4e1c7d352"
down_revision: Union[str, Sequence[str], None] = ("a5e9c3d7f218", "e4b8c2f6a017")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

COLUMNS = ("filename", "format", "size", "case_count", "uploaded_at", "uploaded_by")


def upgrade() -> None:
    present = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("projects")}
    for name in COLUMNS:
        if f"golden_dataset_{name}" in present:
            op.drop_column("projects", f"golden_dataset_{name}")


def downgrade() -> None:
    op.add_column("projects", sa.Column("golden_dataset_filename", sa.String(255), nullable=True))
    op.add_column("projects", sa.Column("golden_dataset_format", sa.String(10), nullable=True))
    op.add_column("projects", sa.Column("golden_dataset_size", sa.Integer(), nullable=True))
    op.add_column("projects", sa.Column("golden_dataset_case_count", sa.Integer(), nullable=True))
    op.add_column("projects", sa.Column("golden_dataset_uploaded_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("projects", sa.Column("golden_dataset_uploaded_by", postgresql.UUID(as_uuid=True), nullable=True))
