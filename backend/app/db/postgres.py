"""Async SQLAlchemy engine for PostgreSQL (users and refresh tokens)."""

from __future__ import annotations

from collections.abc import AsyncIterator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

_engine: AsyncEngine | None = None
_sessionmaker: async_sessionmaker[AsyncSession] | None = None


class Base(DeclarativeBase):
    pass


def init_postgres(url: str) -> None:
    global _engine, _sessionmaker
    # pool_pre_ping drops dead connections after a DB restart instead of failing a request.
    _engine = create_async_engine(url, pool_size=5, max_overflow=5, pool_pre_ping=True)
    _sessionmaker = async_sessionmaker(_engine, expire_on_commit=False)


async def close_postgres() -> None:
    global _engine, _sessionmaker
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _sessionmaker = None


def postgres_ready() -> bool:
    return _sessionmaker is not None


async def get_session() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency: one session per request; commit on success, roll back on error."""
    if _sessionmaker is None:
        raise RuntimeError("PostgreSQL is not configured")
    async with _sessionmaker() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def ping_postgres() -> bool:
    if _engine is None:
        return False
    try:
        async with _engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False
