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
        from sqlalchemy.pool import StaticPool

        kwargs["connect_args"] = {"check_same_thread": False}
        kwargs["poolclass"] = StaticPool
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
