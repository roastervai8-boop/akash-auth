"""Online auto-update tables: app_releases + release_blobs.

One uploaded EXE/DLL per row; the raw bytes live in release_blobs so listing
releases never reads file data. Both tables cascade from ``applications``.

Revision ID: 0009_update_releases
Revises: 0008_key_paused_status
Create Date: 2026-12-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009_update_releases"
down_revision: str | None = "0008_key_paused_status"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "app_releases",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("application_id", sa.Uuid(), nullable=False),
        sa.Column("file_name", sa.String(length=200), nullable=False),
        sa.Column("content_type", sa.String(length=120), nullable=False),
        sa.Column("version", sa.String(length=64), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("notes", sa.String(length=1000), nullable=True),
        sa.Column("is_published", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("download_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("uploaded_by", sa.Uuid(), nullable=True),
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
        sa.ForeignKeyConstraint(
            ["application_id"],
            ["applications.id"],
            ondelete="CASCADE",
            name="fk_app_releases_application_id_applications",
        ),
        sa.ForeignKeyConstraint(
            ["uploaded_by"],
            ["admins.id"],
            ondelete="SET NULL",
            name="fk_app_releases_uploaded_by_admins",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_app_releases"),
    )
    op.create_index("ix_app_releases_application_id", "app_releases", ["application_id"])
    op.create_index("ix_app_releases_app_created", "app_releases", ["application_id", "created_at"])

    op.create_table(
        "release_blobs",
        sa.Column("release_id", sa.Uuid(), nullable=False),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        sa.ForeignKeyConstraint(
            ["release_id"],
            ["app_releases.id"],
            ondelete="CASCADE",
            name="fk_release_blobs_release_id_app_releases",
        ),
        sa.PrimaryKeyConstraint("release_id", name="pk_release_blobs"),
    )


def downgrade() -> None:
    op.drop_table("release_blobs")
    op.drop_index("ix_app_releases_app_created", table_name="app_releases")
    op.drop_index("ix_app_releases_application_id", table_name="app_releases")
    op.drop_table("app_releases")
