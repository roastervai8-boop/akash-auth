"""Database initialisation run by ``start.sh`` on every boot.

Order of operations (all idempotent, safe to run on every boot):

1. ``prepare_db.py`` — if the SQLite file is a legacy pre-Alembic database,
   top up columns and stamp the head so existing data is kept.
2. ``create_all()`` — CREATE TABLE IF NOT EXISTS for every model, so a brand
   new empty SQLite/Postgres database gets all tables.
3. If the database has tables but no ``alembic_version`` row (i.e. it was
   created by ``create_all``), stamp it at head.
4. ``alembic upgrade head`` — apply any pending migrations for older schemas.
"""

from __future__ import annotations

import asyncio
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def _sqlite_path(url: str) -> str | None:
    if not url.startswith("sqlite"):
        return None
    return url.split(":///", 1)[1] if ":///" in url else None


def _needs_stamp(url: str) -> bool:
    """True when the DB has tables but no alembic_version marker."""
    path = _sqlite_path(url)
    if not path or path == ":memory:" or not Path(path).exists():
        return False
    try:
        conn = sqlite3.connect(path)
        tables = {r[0] for r in conn.execute("select name from sqlite_master where type='table'")}
        conn.close()
    except Exception:
        return False
    if not tables:
        return False
    if "alembic_version" not in tables:
        return True
    try:
        conn = sqlite3.connect(path)
        row = conn.execute("select version_num from alembic_version limit 1").fetchone()
        conn.close()
    except Exception:
        return False
    return row is None


def _alembic(*args: str) -> int:
    return subprocess.run([sys.executable, "-m", "alembic", *args], cwd=ROOT).returncode


def _absolutise_sqlite_url() -> None:
    """Make a relative SQLite URL absolute so every step uses one file.

    Alembic runs with cwd=ROOT, while the server is started from whatever
    directory the host chose. A relative ``./akash.db`` would otherwise mean
    two different files.
    """
    url = os.environ.get("DATABASE_URL", "")
    if not url.startswith("sqlite") or ":///" not in url:
        return
    path = url.split(":///", 1)[1]
    if not path or path == ":memory:" or Path(path).is_absolute():
        return
    os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///" + str((Path.cwd() / path).resolve())


def main() -> int:
    _absolutise_sqlite_url()
    subprocess.run(
        [sys.executable, str(ROOT / "prepare_db.py")],
        check=True,
        cwd=ROOT,
        env=os.environ.copy(),
    )

    from app.config import settings
    from app.db import create_all

    async def _create() -> None:
        await create_all()

    try:
        asyncio.run(_create())
        print("schema: create_all ok")
    except Exception as exc:  # noqa: BLE001 - never block boot on this step
        print(f"schema: create_all skipped ({exc})", file=sys.stderr)

    if _needs_stamp(settings.database_url):
        print("schema: fresh create_all detected -> stamping alembic head")
        _alembic("stamp", "head")
    else:
        _alembic("upgrade", "head")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
