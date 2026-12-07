"""Async SQLAlchemy 2.x + asyncmy database engine, UTC helpers, and session dependencies."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from datetime import datetime, timezone
import ssl
from typing import Any

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.core.config import Settings, get_settings


class Base(DeclarativeBase):
    """Declarative base for all 17 MySQL 8 ORM tables."""


def utc_now() -> datetime:
    """Return timezone-aware UTC timestamp for DATETIME(6) storage."""
    return datetime.now(timezone.utc)


def ensure_utc(dt: datetime | None) -> datetime | None:
    """Normalize naive MySQL DATETIME(6) values (stored as UTC) into UTC-aware datetimes."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def build_db_connect_args(settings: Settings | None = None) -> dict[str, Any]:
    """Return aiomysql connect_args enforcing strict TLS when DB_SSL_MODE=required."""
    cfg = settings or get_settings()
    if cfg.db_ssl_mode != "required":
        return {}
    cafile = cfg.db_ssl_ca_path.strip() if cfg.db_ssl_ca_path else None
    ssl_ctx = ssl.create_default_context(cafile=cafile or None)
    ssl_ctx.check_hostname = True
    ssl_ctx.verify_mode = ssl.CERT_REQUIRED
    return {"ssl": ssl_ctx}


def build_async_engine(database_url: str, settings: Settings | None = None) -> AsyncEngine:
    cfg = settings or get_settings()
    engine = create_async_engine(
        database_url,
        echo=cfg.db_echo,
        pool_size=cfg.db_pool_size,
        max_overflow=cfg.db_max_overflow,
        pool_pre_ping=True,
        pool_recycle=1800,
        connect_args=build_db_connect_args(cfg),
    )
    # SQLAlchemy 2.0.40 + PyMySQL>=1.1 compatibility: ensure pool_pre_ping calls ping(False)
    # because AsyncAdapt_aiomysql_connection.ping(self, reconnect) requires reconnect arg.
    if engine.sync_engine.dialect.driver == "aiomysql":
        engine.sync_engine.dialect.__dict__["_send_false_to_ping"] = True
    return engine


def build_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )


_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def init_db_engine(database_url: str | None = None) -> tuple[AsyncEngine, async_sessionmaker[AsyncSession]]:
    global _engine, _session_factory
    settings = get_settings()
    url = database_url or settings.require_database_url()
    _engine = build_async_engine(url, settings)
    _session_factory = build_session_factory(_engine)
    return _engine, _session_factory


async def dispose_db_engine() -> None:
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _session_factory = None


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    if _session_factory is None:
        init_db_engine()
    assert _session_factory is not None
    async with _session_factory() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
