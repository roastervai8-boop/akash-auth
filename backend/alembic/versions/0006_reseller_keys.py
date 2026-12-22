"""Reseller key-based login, key quota, and single-PC device lock.

Revision ID: 0006_reseller_keys
Revises: 0005_resellers
Create Date: 2026-12-19
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_reseller_keys"
down_revision: str | None = "0005_resellers"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("resellers", sa.Column("key_lookup_hash", sa.String(64), nullable=True))
    op.add_column("resellers", sa.Column("key_preview", sa.String(32), nullable=True))
    op.add_column("resellers", sa.Column("max_keys", sa.Integer(), nullable=True))
    op.add_column("resellers", sa.Column("bound_device_id", sa.String(128), nullable=True))
    op.add_column("resellers", sa.Column("bound_ip", sa.String(64), nullable=True))
    op.add_column("resellers", sa.Column("active_session_jti", sa.String(64), nullable=True))
    op.create_index(
        "ix_resellers_key_lookup_hash", "resellers", ["key_lookup_hash"], unique=True
    )


def downgrade() -> None:
    op.drop_index("ix_resellers_key_lookup_hash", table_name="resellers")
    op.drop_column("resellers", "active_session_jti")
    op.drop_column("resellers", "bound_ip")
    op.drop_column("resellers", "bound_device_id")
    op.drop_column("resellers", "max_keys")
    op.drop_column("resellers", "key_preview")
    op.drop_column("resellers", "key_lookup_hash")
