"""Global key -> value settings table (``key_values``).

Holds settings that are not tied to one admin or one application. The first
user is the global loader link (``loader.download_link``): the one download
link every application — existing and future — starts through.

Revision ID: 0010_key_values
Revises: 0009_update_releases
Create Date: 2026-12-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010_key_values"
down_revision: str | None = "0009_update_releases"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "key_values",
        sa.Column("key", sa.String(length=120), nullable=False),
        sa.Column("value", sa.String(length=2000), nullable=False, server_default=""),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("key", name="pk_key_values"),
    )


def downgrade() -> None:
    op.drop_table("key_values")
