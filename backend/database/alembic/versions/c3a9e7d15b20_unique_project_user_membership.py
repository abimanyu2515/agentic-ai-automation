"""One membership per user and project: a unique index on project_users.

Duplicate rows are removed first. There is no timestamp to tell which one is
newer, so the row with the lowest id is kept. `assign_user` already updates
an existing row, so duplicates could only come from two requests at once.

Revision ID: c3a9e7d15b20
Revises: f2b7d4a9c613
Create Date: 2026-12-07
"""
from typing import Sequence, Union

from alembic import op


revision: str = "c3a9e7d15b20"
down_revision: Union[str, Sequence[str], None] = "f2b7d4a9c613"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_INDEX = "uq_project_users_project_id_user_id"


def upgrade() -> None:
    op.execute(
        """
        DELETE FROM project_users AS later
        USING project_users AS kept
        WHERE later.project_id = kept.project_id
          AND later.user_id = kept.user_id
          AND later.id::text > kept.id::text
        """
    )
    op.create_index(_INDEX, "project_users", ["project_id", "user_id"], unique=True)


def downgrade() -> None:
    op.drop_index(_INDEX, table_name="project_users")
