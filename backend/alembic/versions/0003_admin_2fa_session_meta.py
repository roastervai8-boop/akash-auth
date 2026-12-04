"""Add admin panel hardening columns: TOTP second factor and login metadata.

Revision ID: 0003_admin_2fa_session_meta
Revises: 0002_vps_versioning_and_security
Create Date: 2026-12-03

NOTE: the revision id MUST stay <= 32 characters. Alembic stores it in
``alembic_version.version_num``, which is a VARCHAR(32) column on PostgreSQL.
A longer id makes ``alembic upgrade head`` fail with "value too long for
type character varying(32)", the container dies during start.sh, and the
deployment silently rolls back to the previous build.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_admin_2fa_session_meta"
down_revision: str | None = "0002_vps_versioning_and_security"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "admins",
        sa.Column("totp_secret", sa.String(256), nullable=True),
    )
    op.add_column(
        "admins",
        sa.Column(
            "totp_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    op.add_column(
        "admins",
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "admins",
        sa.Column("last_login_ip", sa.String(64), nullable=True),
    )
    op.add_column(
        "admins",
        sa.Column("password_changed_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("admins", "password_changed_at")
    op.drop_column("admins", "last_login_ip")
    op.drop_column("admins", "last_login_at")
    op.drop_column("admins", "totp_enabled")
    op.drop_column("admins", "totp_secret")
