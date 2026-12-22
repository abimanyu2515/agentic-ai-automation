"""Better Auth sign in (spec 0027): its session, account, and verification
tables, and the columns its user model needs on `users`.

`refresh_tokens` belonged to the old JWT login and is dropped. Every id column
gets `gen_random_uuid()`, because Better Auth leaves UUID generation to
PostgreSQL. Row level security is on for the new tables with no policies, so
only the app (the table owner) can reach them.

Revision ID: f7b2c4e9a031
Revises: e3b9a7d5c482
Create Date: 2026-12-22
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "f7b2c4e9a031"
down_revision: Union[str, Sequence[str], None] = "e3b9a7d5c482"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_UUID_DEFAULT = sa.text("gen_random_uuid()")
_NOW = sa.text("now()")


def _id():
    return sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=_UUID_DEFAULT)


def _user_id():
    return sa.Column(
        "user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )


def _timestamps():
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=_NOW),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=_NOW),
    ]


def upgrade() -> None:
    op.alter_column("users", "id", server_default=_UUID_DEFAULT)
    op.alter_column("users", "password_hash", existing_type=sa.String(255), nullable=True, server_default="")
    op.add_column("users", sa.Column("email_verified", sa.Boolean(), nullable=False, server_default=sa.text("false")))
    op.add_column("users", sa.Column("image", sa.Text(), nullable=True))
    op.add_column(
        "users", sa.Column("approval_status", sa.String(20), nullable=False, server_default=sa.text("'pending'"))
    )
    # Rows that existed before Better Auth were made by an Admin, so they count as approved.
    op.execute("UPDATE users SET approval_status = 'approved'")

    op.create_table(
        "auth_sessions",
        _id(),
        _user_id(),
        sa.Column("token", sa.String(255), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ip_address", sa.String(100), nullable=True),
        sa.Column("user_agent", sa.Text(), nullable=True),
        *_timestamps(),
    )
    op.create_index("ix_auth_sessions_token", "auth_sessions", ["token"], unique=True)
    op.create_index("ix_auth_sessions_user_id", "auth_sessions", ["user_id"])

    op.create_table(
        "auth_accounts",
        _id(),
        _user_id(),
        sa.Column("account_id", sa.String(255), nullable=False),
        sa.Column("provider_id", sa.String(50), nullable=False),
        sa.Column("access_token", sa.Text(), nullable=True),
        sa.Column("refresh_token", sa.Text(), nullable=True),
        sa.Column("id_token", sa.Text(), nullable=True),
        sa.Column("access_token_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("refresh_token_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("scope", sa.Text(), nullable=True),
        sa.Column("password", sa.Text(), nullable=True),
        *_timestamps(),
    )
    op.create_index("ix_auth_accounts_user_id", "auth_accounts", ["user_id"])

    op.create_table(
        "auth_verifications",
        _id(),
        sa.Column("identifier", sa.String(255), nullable=False),
        sa.Column("value", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        *_timestamps(),
    )
    op.create_index("ix_auth_verifications_identifier", "auth_verifications", ["identifier"])

    op.execute("ALTER TABLE auth_sessions ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE auth_accounts ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE auth_verifications ENABLE ROW LEVEL SECURITY")

    op.drop_table("refresh_tokens")


def downgrade() -> None:
    op.create_table(
        "refresh_tokens",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("token", sa.String(500), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked", sa.Boolean(), nullable=False),
    )
    op.create_index("ix_refresh_tokens_token", "refresh_tokens", ["token"], unique=True)
    op.create_index("ix_refresh_tokens_user_id", "refresh_tokens", ["user_id"])
    op.execute("ALTER TABLE refresh_tokens ENABLE ROW LEVEL SECURITY")
    op.drop_table("auth_verifications")
    op.drop_table("auth_accounts")
    op.drop_table("auth_sessions")
    op.drop_column("users", "approval_status")
    op.drop_column("users", "image")
    op.drop_column("users", "email_verified")
    op.alter_column("users", "id", server_default=None)
    # password_hash stays nullable: users made by Better Auth have none.
