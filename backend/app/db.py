"""Database engine and session helpers."""

import asyncio
from collections.abc import AsyncGenerator

from sqlalchemy import MetaData, create_engine
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.config import settings

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def _postgres_kwargs() -> dict:
    """Pool settings that survive a flaky managed Postgres.

    Render's free database drops idle connections and slows hard under load.
    With SQLAlchemy's defaults a socket that the server already closed stays in
    the pool, and the next request blocks on it with no timeout at all: the
    caller hangs until the edge gives up and the client shows "connecting"
    forever, while ``/api/health`` still answers 200 because it never touches
    the database. Every knob here exists to turn that hang into a fast,
    visible error:

    * ``pool_pre_ping``   - check the connection before handing it out
    * ``pool_recycle``    - retire connections before the server drops them
    * ``pool_timeout``    - fail fast instead of queueing an entire worker
    * ``timeout``         - cap the TCP/connect phase
    * ``command_timeout`` - cap a single statement
    """
    return {
        "pool_pre_ping": True,
        "pool_recycle": 280,
        "pool_size": 3,
        "max_overflow": 4,
        "pool_timeout": 8,
        "connect_args": {
            "timeout": 10,
            "command_timeout": 15,
            "server_settings": {"application_name": "akash-auth-api"},
        },
    }


def init_engine(url: str | None = None) -> AsyncEngine:
    """Create or recreate the async engine. Tests call this with SQLite."""
    global _engine, _session_factory
    target = url or settings.database_url
    kwargs: dict = {"echo": False}
    if target.startswith("sqlite"):
        from sqlalchemy.event import listens_for
        from sqlalchemy.pool import StaticPool

        kwargs["connect_args"] = {"check_same_thread": False}
        kwargs["poolclass"] = StaticPool
        _engine = create_async_engine(target, **kwargs)

        # SQLite ships with foreign_keys=OFF unless asked. Without this, deleting
        # a licence key leaves its sessions and devices as orphans, and a removed
        # key can keep an already-issued session alive.
        @listens_for(_engine.sync_engine, "connect")
        def _enable_sqlite_foreign_keys(dbapi_conn, _record) -> None:  # pragma: no cover
            cursor = dbapi_conn.cursor()
            try:
                cursor.execute("PRAGMA foreign_keys=ON")
            finally:
                cursor.close()

        _session_factory = async_sessionmaker(_engine, expire_on_commit=False, autoflush=False)
        return _engine
    _engine = create_async_engine(target, **kwargs, **_postgres_kwargs())
    _session_factory = async_sessionmaker(_engine, expire_on_commit=False, autoflush=False)
    return _engine


def get_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        _engine = init_engine()
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    global _session_factory
    if _session_factory is None:
        init_engine()
    assert _session_factory is not None
    return _session_factory


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with get_session_factory()() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


async def create_all() -> None:
    """Development/test convenience. Production uses Alembic migrations."""
    from app import models  # noqa: F401  (registers tables before create_all)

    async with get_engine().begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.run_sync(_ensure_reseller_columns)
        await conn.run_sync(_ensure_application_columns)
    # Backfill grants for resellers created before the multi-app system.
    from sqlalchemy import select
    from app.models import Reseller, ResellerApplication

    async with get_session_factory()() as session:
        existing = set(
            (
                await session.execute(
                    select(ResellerApplication.reseller_id, ResellerApplication.application_id)
                )
            ).all()
        )
        rows = (await session.execute(select(Reseller.id, Reseller.application_id))).all()
        added = False
        for reseller_id, application_id in rows:
            if (reseller_id, application_id) not in existing:
                session.add(
                    ResellerApplication(reseller_id=reseller_id, application_id=application_id)
                )
                added = True
        if added:
            await session.commit()


def _ensure_reseller_columns(sync_conn) -> None:
    """Add new reseller key/lock columns to existing SQLite/dev tables if missing."""
    from sqlalchemy import inspect, text

    inspector = inspect(sync_conn)
    if "resellers" not in inspector.get_table_names():
        return
    existing = {col["name"] for col in inspector.get_columns("resellers")}
    additions = [
        ("key_lookup_hash", "VARCHAR(64)"),
        ("key_preview", "VARCHAR(32)"),
        ("max_keys", "INTEGER"),
        ("bound_device_id", "VARCHAR(128)"),
        ("bound_ip", "VARCHAR(64)"),
        ("active_session_jti", "VARCHAR(64)"),
    ]
    for col_name, col_type in additions:
        if col_name not in existing:
            sync_conn.execute(text(f"ALTER TABLE resellers ADD COLUMN {col_name} {col_type}"))
    if "key_lookup_hash" not in existing:
        sync_conn.execute(
            text(
                "CREATE UNIQUE INDEX IF NOT EXISTS ix_resellers_key_lookup_hash "
                "ON resellers (key_lookup_hash)"
            )
        )


def _ensure_application_columns(sync_conn) -> None:
    """Add newer application columns to existing SQLite/dev tables if missing."""
    from sqlalchemy import inspect, text

    inspector = inspect(sync_conn)
    if "applications" not in inspector.get_table_names():
        return
    existing = {col["name"] for col in inspector.get_columns("applications")}
    if "old_version_allowed" not in existing:
        sync_conn.execute(
            text(
                "ALTER TABLE applications ADD COLUMN old_version_allowed "
                "BOOLEAN NOT NULL DEFAULT 0"
            )
        )


def sync_engine_url(url: str) -> str:
    """Convert an asyncpg URL to a synchronous driver URL for offline scripts."""
    return url.replace("postgresql+asyncpg://", "postgresql+psycopg2://")


# Labels the licence-key enum must carry for the kill-switch to work. "paused"
# arrived with revision 0008; a database built by create_all before that has no
# value, and then pausing a key is an HTTP 500 instead of a refusal.
KEY_STATUS_LABELS = ("active", "paused", "inactive", "banned")
KEY_STATUS_TYPE = "key_status"


async def ensure_key_status_labels() -> str:
    """Append any missing ``key_status`` label on PostgreSQL. Idempotent.

    Runs in AUTOCOMMIT: ``ALTER TYPE ... ADD VALUE`` refuses to run inside a
    transaction block, and this is exactly the top-up boot needs when Alembic
    never got a version row (a create_all-built database aborts at 0001).
    SQLite stores the status as VARCHAR + CHECK from the model, so it is skipped.
    """
    from sqlalchemy import text

    # AUTOCOMMIT at the engine level: AsyncConnection.execution_options() is a
    # coroutine, and the statement must not sit inside a transaction block.
    engine = get_engine().execution_options(isolation_level="AUTOCOMMIT")
    async with engine.connect() as conn:
        if conn.dialect.name != "postgresql":
            return "skipped (not postgres)"
        rows = await conn.execute(
            text(
                "select e.enumlabel from pg_type t "
                "join pg_enum e on e.enumtypid = t.oid "
                "where t.typname = :name"
            ),
            {"name": KEY_STATUS_TYPE},
        )
        labels = [row[0] for row in rows]
        if not labels:
            return "skipped (no native key_status enum)"
        added: list[str] = []
        for label in KEY_STATUS_LABELS:
            if label in labels:
                continue
            # TYPE name is a module constant, never user input.
            await conn.execute(
                text(f"ALTER TYPE {KEY_STATUS_TYPE} ADD VALUE IF NOT EXISTS '{label}'")
            )
            added.append(label)
        return f"added={','.join(added) if added else 'none'} (had {len(labels)} labels)"


async def database_reachable(timeout: float = 2.5) -> bool:
    """Answer one trivial query, bounded by ``timeout``.

    Used by the health endpoint so a dead pool is reported as unhealthy and the
    host restarts the instance, instead of a process that serves 200s forever
    while every licence call hangs. ``asyncio.wait_for`` is required: the
    driver's own ``command_timeout`` does not apply to a connect that never
    completes.
    """
    from sqlalchemy import text

    try:
        async with asyncio.timeout(timeout):
            async with get_session_factory()() as session:
                await session.execute(text("select 1"))
        return True
    except Exception:  # noqa: BLE001 - health reports the verdict, never raises
        return False


__all__ = [
    "Base",
    "create_all",
    "database_reachable",
    "ensure_key_status_labels",
    "get_db",
    "get_engine",
    "get_session_factory",
    "init_engine",
    "sync_engine_url",
    "create_engine",
]
