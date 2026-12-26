"""Database initialisation run by ``start.sh`` on every boot.

Order of operations (all idempotent, safe to run on every boot):

1. ``prepare_db.py`` — if the SQLite file is a legacy pre-Alembic database,
   top up columns and stamp the head so existing data is kept.
2. ``create_all()`` — CREATE TABLE IF NOT EXISTS for every model, so a brand
   new empty SQLite/Postgres database gets all tables.
3. ``ensure_key_status_labels()`` — append missing ``key_status`` enum values on
   PostgreSQL, because the kill-switch needs them even when no migration ran.
4. If the database has tables but no ``alembic_version`` row (i.e. it was
   created by ``create_all``), stamp it at head; otherwise ``alembic upgrade
   head``. A failed upgrade is logged loudly instead of being swallowed.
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


async def _postgres_tables_without_version() -> bool:
    """Same question as ``_needs_stamp``, asked of PostgreSQL.

    ``create_all()`` runs before this step, so a Render database is normally
    built from the models and never gets an ``alembic_version`` row. Without a
    marker ``alembic upgrade head`` dies on the first CREATE TABLE and no later
    revision ever runs - silently, because start.sh must not crash-loop.
    """
    from sqlalchemy import text

    from app.db import get_session_factory

    async with get_session_factory()() as session:
        conn = await session.connection()
        tables = (
            await conn.execute(
                text(
                    "select count(*) from information_schema.tables "
                    "where table_schema = current_schema() "
                    "and table_name <> 'alembic_version'"
                )
            )
        ).scalar() or 0
        marker = (
            await conn.execute(
                text("select to_regclass(current_schema() || '.alembic_version')")
            )
        ).scalar()
    return bool(tables) and marker is None


def _alembic(*args: str) -> int:
    return subprocess.run([sys.executable, "-m", "alembic", *args], cwd=ROOT).returncode


# Tables + indexes revision 0009 adds. When all of them already exist the schema
# is at head (``create_all`` built it) and only the alembic_version row is
# behind: ``alembic upgrade head`` would abort on its first CREATE TABLE, so the
# stamp has to be written directly instead.
_HEAD_TABLES = ("app_releases", "release_blobs", "alembic_version")
_HEAD_INDEXES = ("ix_app_releases_application_id", "ix_app_releases_app_created")
_PREVIOUS_REVISION = "0008_key_paused_status"


def _head_schema_present(url: str) -> bool:
    """True when a Postgres/SQLite database already carries every head object."""
    try:
        from sqlalchemy import create_engine, inspect

        sync_url = url.replace("postgresql+asyncpg://", "postgresql://").replace(
            "sqlite+aiosqlite://", "sqlite://"
        )
        connect_args = (
            {"connect_timeout": 10} if sync_url.startswith("postgresql") else {}
        )
        eng = create_engine(sync_url, connect_args=connect_args)
        try:
            insp = inspect(eng)
            names = set(insp.get_table_names())
            if not all(t in names for t in _HEAD_TABLES):
                return False
            indexes = {ix["name"] for ix in insp.get_indexes("app_releases")}
            return all(ix in indexes for ix in _HEAD_INDEXES)
        finally:
            eng.dispose()
    except Exception as exc:  # noqa: BLE001 - a probe must never block boot
        print(f"schema: head-schema probe failed ({exc})", file=sys.stderr)
        return False


def _current_stamp(url: str) -> str | None:
    """The revision in alembic_version, or None when it cannot be read."""
    try:
        from sqlalchemy import create_engine, text

        sync_url = url.replace("postgresql+asyncpg://", "postgresql://").replace(
            "sqlite+aiosqlite://", "sqlite://"
        )
        connect_args = (
            {"connect_timeout": 10} if sync_url.startswith("postgresql") else {}
        )
        eng = create_engine(sync_url, connect_args=connect_args)
        try:
            with eng.connect() as conn:
                return conn.execute(
                    text("select version_num from alembic_version limit 1")
                ).scalar_one_or_none()
        finally:
            eng.dispose()
    except Exception:  # noqa: BLE001 - absent table means "unknown"
        return None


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


async def _boot_schema() -> bool:
    """Every async boot step on one event loop. Returns the ``unstamped`` verdict.

    The pooled asyncpg connections belong to whichever loop opened them, so
    ``create_all``, the enum top-up and the stamp probe may not each get their
    own ``asyncio.run`` - the later calls would fail on a dead pool and the
    migration decision would silently default to "already migrated."
    """
    from app.config import settings
    from app.db import create_all, ensure_key_status_labels, get_engine

    try:
        await create_all()
        print("schema: create_all ok")
    except Exception as exc:  # noqa: BLE001 - never block boot on this step
        print(f"schema: create_all skipped ({exc})", file=sys.stderr)

    # The kill-switch needs every key_status label, migration history or not.
    try:
        print(f"schema: key_status {await ensure_key_status_labels()}")
    except Exception as exc:  # noqa: BLE001 - never block boot on this step
        print(f"schema: key_status top-up failed ({exc})", file=sys.stderr)

    url = settings.database_url
    try:
        if url.startswith("sqlite"):
            return _needs_stamp(url)
        return await _postgres_tables_without_version()
    except Exception as exc:  # noqa: BLE001 - never block boot on this probe
        print(f"schema: stamp probe failed ({exc})", file=sys.stderr)
        return _needs_stamp(url)
    finally:
        # Release the pool before its loop closes, so nothing leaks a warning.
        await get_engine().dispose()


def main() -> int:
    _absolutise_sqlite_url()
    try:
        subprocess.run(
            [sys.executable, str(ROOT / "prepare_db.py")],
            check=True,
            cwd=ROOT,
            env=os.environ.copy(),
        )
    except Exception as exc:  # noqa: BLE001 - a boot step must never abort the boot
        # start.sh runs under `set -e`. Letting this raise would exit the
        # container before uvicorn binds, the deploy would be marked failed, and
        # every EXE would sit on "connecting" until someone pressed redeploy by
        # hand — which is precisely the downtime this whole path exists to avoid.
        print(f"schema: prepare_db failed ({exc}) - continuing", file=sys.stderr)

    url = os.environ.get("DATABASE_URL", "")

    # Migration BEFORE create_all. create_all builds every model table, so when
    # the stamp is behind (e.g. 0008) it would create 0009's tables and then
    # `alembic upgrade head` dies on "table app_releases already exists" - the
    # stamp can never advance. Running the upgrade first lets the migration
    # create its own tables and write its version row; create_all afterwards is
    # a no-op for them and still covers a brand-new/unstamped database.
    stamp = _current_stamp(url)
    if stamp is not None:
        if stamp == _PREVIOUS_REVISION and _head_schema_present(url):
            # Objects already exist (a prior create_all boot built them) but the
            # marker is stale. `upgrade head` would abort on CREATE TABLE, so
            # write the head stamp directly: the schema really is at head.
            print(
                f"schema: stamp {stamp} is behind but head objects exist -> stamping alembic head"
            )
            _alembic("stamp", "head")
        else:
            code = _alembic("upgrade", "head")
            if code != 0:
                # Boot continues on purpose (a crash-loop would take the panel and
                # every running EXE down with it), but the drift stays in the log and
                # in GET /api/status -> migrations.applied.
                print(
                    f"schema: ALEMBIC UPGRADE FAILED (rc={code}) - serving the old schema",
                    file=sys.stderr,
                )

    # start.sh runs with `set -e`, so a boot-time failure must never propagate.
    try:
        unstamped = asyncio.run(_boot_schema())
    except Exception as exc:  # noqa: BLE001
        print(f"schema: boot sequence failed ({exc})", file=sys.stderr)
        unstamped = _needs_stamp(url)
    if unstamped:
        print("schema: tables without a version row -> stamping alembic head")
        _alembic("stamp", "head")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
