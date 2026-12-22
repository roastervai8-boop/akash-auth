"""Database engine and session helpers."""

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
    _engine = create_async_engine(target, **kwargs)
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


__all__ = [
    "Base",
    "create_all",
    "get_db",
    "get_engine",
    "get_session_factory",
    "init_engine",
    "sync_engine_url",
    "create_engine",
]
