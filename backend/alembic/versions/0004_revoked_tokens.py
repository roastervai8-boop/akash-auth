"""Durable access-token revocation list.

Adds the ``revoked_tokens`` table so a logout (or a password rotation)
stays dead across restarts and redeploys.

Revision ID: 0004_revoked_tokens
Revises: 0003_admin_2fa_session_meta
Create Date: 2026-12-04

NOTE: the revision id MUST stay <= 32 characters (alembic_version.version_num
is VARCHAR(32) on PostgreSQL).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004_revoked_tokens"
down_revision: str | None = "0003_admin_2fa_session_meta"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "revoked_tokens",
        sa.Column("jti", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "revoked_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("jti"),
    )
    op.create_index("ix_revoked_tokens_expires_at", "revoked_tokens", ["expires_at"])


def downgrade() -> None:
    op.drop_index("ix_revoked_tokens_expires_at", table_name="revoked_tokens")
    op.drop_table("revoked_tokens")
