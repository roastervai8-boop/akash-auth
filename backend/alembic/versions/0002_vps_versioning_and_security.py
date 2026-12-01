"""Add application version enforcement, session heartbeat tracking, and server variables.

Revision ID: 0002_vps_versioning_and_security
Revises: 0001_initial
Create Date: 2026-12-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002_vps_versioning_and_security"
down_revision: str | None = "0001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "applications",
        sa.Column("version", sa.String(64), nullable=False, server_default="1.0.0"),
    )
    op.add_column(
        "applications",
        sa.Column("enforce_version", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.add_column(
        "applications",
        sa.Column("update_url", sa.String(500), nullable=True),
    )
    op.add_column(
        "applications",
        sa.Column("heartbeat_interval_sec", sa.Integer(), nullable=False, server_default="30"),
    )

    op.add_column(
        "sessions",
        sa.Column("app_version", sa.String(64), nullable=True),
    )
    op.add_column(
        "sessions",
        sa.Column("last_heartbeat_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_table(
        "app_variables",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("application_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("key", sa.String(100), nullable=False),
        sa.Column("value", sa.String(2000), nullable=False),
        sa.Column("is_secret", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["application_id"], ["applications.id"], ondelete="CASCADE"),
    )
    op.create_index(
        "ix_app_variables_app_key",
        "app_variables",
        ["application_id", "key"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("ix_app_variables_app_key", table_name="app_variables")
    op.drop_table("app_variables")
    op.drop_column("sessions", "last_heartbeat_at")
    op.drop_column("sessions", "app_version")
    op.drop_column("applications", "heartbeat_interval_sec")
    op.drop_column("applications", "update_url")
    op.drop_column("applications", "enforce_version")
    op.drop_column("applications", "version")
