"""Add the `paused` license-key status.

Paused keys stay in the database (not deleted, not banned): the EXE is refused
with ``KEY_PAUSED`` and every live session dies on its next heartbeat, so the
panel can show "paused" and the owner can resume later.

SQLite stores enums as VARCHAR + CHECK, so the column has to be rebuilt there;
PostgreSQL only needs an enum value added.

Revision ID: 0008_key_paused_status
Revises: 0007_version_kill_switch
Create Date: 2026-12-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008_key_paused_status"
down_revision: str | None = "0007_version_kill_switch"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD = ("active", "inactive", "banned")
_NEW = ("active", "paused", "inactive", "banned")


def _is_sqlite() -> bool:
    return op.get_bind().dialect.name == "sqlite"


def upgrade() -> None:
    if _is_sqlite():
        # Batch-recreate the table so the CHECK constraint learns "paused".
        with op.batch_alter_table("license_keys") as batch:
            batch.alter_column(
                "status",
                existing_type=sa.VARCHAR(length=9),
                type_=sa.Enum(*_NEW, name="key_status"),
                existing_nullable=False,
            )
        return

    # PostgreSQL: enum values can only be appended, never removed.
    op.execute("ALTER TYPE key_status ADD VALUE IF NOT EXISTS 'paused' BEFORE 'inactive'")


def downgrade() -> None:
    if _is_sqlite():
        with op.batch_alter_table("license_keys") as batch:
            batch.alter_column(
                "status",
                existing_type=sa.Enum(*_NEW, name="key_status"),
                type_=sa.Enum(*_OLD, name="key_status"),
                existing_nullable=False,
            )
        return

    # PostgreSQL cannot drop a single enum value; the value is simply unused.
    pass
