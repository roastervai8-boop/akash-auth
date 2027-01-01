"""Release files in pieces: release_blob_chunks.

One uploaded EXE/DLL used to be one row in ``release_blobs``, written with
one statement. A 34 MB file needs longer than a single statement may take on
a small database, so the upload ended in HTTP 500. The bytes now live in
pieces in ``release_blob_chunks``; ``release_blobs`` keeps the files that
were uploaded before and is still read as a fallback.

Revision ID: 0011_blob_chunks
Revises: 0010_key_values
Create Date: 2027-01-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011_blob_chunks"
down_revision: str | None = "0010_key_values"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "release_blob_chunks",
        sa.Column("release_id", sa.Uuid(), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        sa.ForeignKeyConstraint(
            ["release_id"],
            ["app_releases.id"],
            ondelete="CASCADE",
            name="fk_release_blob_chunks_release_id_app_releases",
        ),
        sa.PrimaryKeyConstraint(
            "release_id", "chunk_index", name="pk_release_blob_chunks"
        ),
    )


def downgrade() -> None:
    op.drop_table("release_blob_chunks")
