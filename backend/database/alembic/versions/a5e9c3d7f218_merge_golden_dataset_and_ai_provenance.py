"""Merge the golden dataset and AI provenance migration branches.

Both branches start at b6d1e8f3a274 and touch different columns, so this
revision only joins the two heads.

Revision ID: a5e9c3d7f218
Revises: c8e4a2f6b913, f2b7d4a9c613
Create Date: 2026-12-07
"""
from typing import Sequence, Union


revision: str = "a5e9c3d7f218"
down_revision: Union[str, Sequence[str], None] = ("c8e4a2f6b913", "f2b7d4a9c613")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
