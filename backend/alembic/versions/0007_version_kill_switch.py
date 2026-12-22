"""Version-bump kill-switch flag on applications.

Adds ``applications.old_version_allowed`` (default FALSE — hard kill-switch:
a version change kills running EXEs and blocks old-build logins).

Revision ID: 0007_version_kill_switch
Revises: 0006_reseller_keys
Create Date: 2026-12-22

NOTE: the revision id MUST stay <= 32 characters (alembic_version.version_num
is VARCHAR(32) on PostgreSQL).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007_version_kill_switch"
down_revision: str | None = "0006_reseller_keys"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "applications",
        sa.Column(
            "old_version_allowed",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )


def downgrade() -> None:
    op.drop_column("applications", "old_version_allowed")
