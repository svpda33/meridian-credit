"""Pytest fixtures targeting actual MySQL 8 via mysql+aiomysql (never SQLite)."""

from __future__ import annotations

import os
from pathlib import Path
import secrets
import sys
from typing import AsyncGenerator

from alembic import command
from alembic.config import Config
import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from app.core.config import Settings, get_settings  # noqa: E402
from app.core.database import build_async_engine, build_session_factory  # noqa: E402


def _get_test_db_url() -> str:
    # Load .env via Settings if present, or OS environment
    get_settings.cache_clear()
    settings = get_settings()
    url = os.environ.get("TEST_DATABASE_URL") or settings.test_database_url
    if not url:
        pytest.skip(
            "TEST_DATABASE_URL is not configured. Set mysql+aiomysql://<user>:<pass>@127.0.0.1:3306/<test_db> to run MySQL 8 integration tests."
        )
    if "<mysql_user>" in url or "<mysql_password>" in url:
        pytest.skip("Replace placeholder credentials in TEST_DATABASE_URL before running tests.")
    return url


@pytest.fixture(scope="session")
def test_settings() -> Settings:
    url = _get_test_db_url()
    jwt_secret = os.environ.get("JWT_SECRET_KEY") or secrets.token_hex(32)
    return Settings(
        environment="test",
        DATABASE_URL=url,
        TEST_DATABASE_URL=url,
        JWT_SECRET_KEY=jwt_secret,
        cookie_secure=False,
        allow_demo_seed=True,
    )


@pytest.fixture(scope="session")
def alembic_cfg(test_settings: Settings) -> Config:
    cfg = Config(str(BACKEND_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", test_settings.require_database_url())
    return cfg


@pytest_asyncio.fixture(scope="session")
async def migrated_mysql_engine(
    test_settings: Settings, alembic_cfg: Config
) -> AsyncGenerator[AsyncEngine, None]:
    """Run real Alembic upgrade head on MySQL 8 and verify MySQL >= 8.0."""
    engine = build_async_engine(test_settings.require_database_url(), test_settings)
    try:
        async with engine.connect() as conn:
            ver = str((await conn.execute(text("SELECT VERSION()"))).scalar_one())
            major = int(ver.split(".")[0])
            assert major >= 8, f"Expected MySQL 8+, got {ver}"
    except Exception as exc:
        await engine.dispose()
        pytest.fail(f"Failed connecting to MySQL 8 TEST_DATABASE_URL: {exc}")

    # Clean start -> reset any partial test tables and run real Alembic upgrade head
    async with engine.begin() as conn:
        db_name = str((await conn.execute(text("SELECT DATABASE()"))).scalar_one())
        assert "test" in db_name.lower(), f"Refusing destructive reset on non-test DB: {db_name}"
        existing_tables = (
            await conn.execute(
                text(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_schema = DATABASE()"
                )
            )
        ).scalars().all()
        if existing_tables:
            await conn.execute(text("SET FOREIGN_KEY_CHECKS = 0"))
            for tbl in existing_tables:
                await conn.execute(text(f"DROP TABLE IF EXISTS `{tbl}`"))
            await conn.execute(text("SET FOREIGN_KEY_CHECKS = 1"))
    await engine.dispose()
    command.upgrade(alembic_cfg, "head")

    engine = build_async_engine(test_settings.require_database_url(), test_settings)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def db_session(
    migrated_mysql_engine: AsyncEngine,
) -> AsyncGenerator[AsyncSession, None]:
    """Provide clean truncated MySQL 8 session for each test case."""
    factory = build_session_factory(migrated_mysql_engine)
    async with migrated_mysql_engine.begin() as conn:
        await conn.execute(text("SET FOREIGN_KEY_CHECKS = 0"))
        tables = (
            await conn.execute(
                text(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_schema = DATABASE() AND table_name <> 'alembic_version'"
                )
            )
        ).scalars().all()
        for tbl in tables:
            await conn.execute(text(f"TRUNCATE TABLE `{tbl}`"))
        await conn.execute(text("SET FOREIGN_KEY_CHECKS = 1"))

    async with factory() as session:
        yield session
