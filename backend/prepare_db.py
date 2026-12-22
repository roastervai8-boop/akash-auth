"""Prepare the database schema before the server starts.

Called by ``start.sh`` on every boot:

1. If ``DATABASE_URL`` is SQLite and the file exists but was created by an old
   ``create_all`` deploy (tables present, no ``alembic_version``), bring it to
   the current schema shape (the same idempotent column top-ups ``create_all``
   does) and stamp the Alembic head so the existing data is kept.
2. Print a one-line schema state for the deploy log.
"""

from __future__ import annotations

import os
import sqlite3
import sys
from pathlib import Path


def sqlite_path(url: str) -> str | None:
    if not url.startswith("sqlite"):
        return None
    if ":///" in url:
        return url.split(":///", 1)[1] or None
    return url.split("///", 1)[1] if "///" in url else None


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def bring_legacy_sqlite_to_head(path: str) -> None:
    """Additive column top-ups for pre-Alembic SQLite databases."""
    conn = sqlite3.connect(path)
    try:
        tables = {r[0] for r in conn.execute("select name from sqlite_master where type='table'")}
        if "applications" in tables:
            cols = _columns(conn, "applications")
            if "old_version_allowed" not in cols:
                conn.execute(
                    "ALTER TABLE applications ADD COLUMN old_version_allowed "
                    "BOOLEAN NOT NULL DEFAULT 0"
                )
        if "resellers" in tables:
            cols = _columns(conn, "resellers")
            for name, kind in (
                ("key_lookup_hash", "VARCHAR(64)"),
                ("key_preview", "VARCHAR(32)"),
                ("max_keys", "INTEGER"),
                ("bound_device_id", "VARCHAR(128)"),
                ("bound_ip", "VARCHAR(64)"),
                ("active_session_jti", "VARCHAR(64)"),
            ):
                if name not in cols:
                    conn.execute(f"ALTER TABLE resellers ADD COLUMN {name} {kind}")
            if "key_lookup_hash" not in cols:
                conn.execute(
                    "CREATE UNIQUE INDEX IF NOT EXISTS ix_resellers_key_lookup_hash "
                    "ON resellers (key_lookup_hash)"
                )
        conn.commit()
    finally:
        conn.close()


def main() -> int:
    url = os.environ.get("DATABASE_URL", "")
    path = sqlite_path(url)
    if not path or path == ":memory:" or not Path(path).exists():
        return 0
    try:
        conn = sqlite3.connect(path)
        tables = {r[0] for r in conn.execute("select name from sqlite_master where type='table'")}
        conn.close()
    except Exception as exc:  # pragma: no cover - defensive
        print(f"sqlite probe failed: {exc}", file=sys.stderr)
        return 0
    if tables and "alembic_version" not in tables:
        print("legacy sqlite schema detected -> topping up columns + stamping alembic head")
        bring_legacy_sqlite_to_head(path)
        os.execv(sys.executable, [sys.executable, "-m", "alembic", "stamp", "head"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
