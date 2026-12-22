"""Reseller accounts + reseller-attributed license keys.

Adds the ``resellers`` table (a username/password account scoped to one
application) and ``license_keys.reseller_id`` so every key a reseller mints
is attributed back to them. The column is nullable: admin-minted keys keep
NULL, and deleting a reseller sets their keys to NULL (SET NULL) so sold
licenses survive.

Revision ID: 0005_resellers
Revises: 0004_revoked_tokens
Create Date: 2026-12-17

NOTE: the revision id MUST stay <= 32 characters (alembic_version.version_num
is VARCHAR(32) on PostgreSQL).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_resellers"
down_revision: str | None = "0004_revoked_tokens"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "resellers",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("username", sa.String(50), nullable=False),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("application_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["application_id"], ["applications.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by"], ["admins.id"], ondelete="SET NULL"),
    )
    op.create_index("ix_resellers_username", "resellers", ["username"], unique=True)
    op.create_index("ix_resellers_application_id", "resellers", ["application_id"])

    op.add_column(
        "license_keys",
        sa.Column("reseller_id", sa.Uuid(as_uuid=True), nullable=True),
    )
    op.create_index(
        "ix_license_keys_reseller_id", "license_keys", ["reseller_id"], unique=False
    )
    # SQLite has no ALTER TABLE ... ADD CONSTRAINT; the column is declared
    # nullable so the FK is only added on backends that support it (Postgres).
    if op.get_bind().dialect.name != "sqlite":
        op.create_foreign_key(
            "fk_license_keys_reseller_id",
            "license_keys",
            "resellers",
            ["reseller_id"],
            ["id"],
            ondelete="SET NULL",
        )


def downgrade() -> None:
    if op.get_bind().dialect.name != "sqlite":
        op.drop_constraint("fk_license_keys_reseller_id", "license_keys", type_="foreignkey")
    op.drop_index("ix_license_keys_reseller_id", table_name="license_keys")
    op.drop_column("license_keys", "reseller_id")
    op.drop_index("ix_resellers_application_id", table_name="resellers")
    op.drop_index("ix_resellers_username", table_name="resellers")
    op.drop_table("resellers")
