"""One-time production-only CLI for creating the initial System Admin account."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings  # noqa: E402
from app.core.database import build_async_engine  # noqa: E402
from app.services.admin_bootstrap_service import (  # noqa: E402
    build_initial_admin_payload,
    provision_initial_admin,
)

LOCK_NAME = "meridian_credit_initial_admin_bootstrap"


async def run() -> None:
    settings = get_settings()
    payload = build_initial_admin_payload(settings)
    engine = build_async_engine(settings.require_database_url(), settings)
    try:
        async with engine.connect() as connection:
            acquired = (
                await connection.execute(
                    text("SELECT GET_LOCK(:lock_name, 10)"),
                    {"lock_name": LOCK_NAME},
                )
            ).scalar_one()
            await connection.commit()
            if acquired != 1:
                raise RuntimeError("Could not acquire the initial-admin bootstrap lock.")

            try:
                async with AsyncSession(
                    bind=connection,
                    expire_on_commit=False,
                    autoflush=False,
                ) as db:
                    async with db.begin():
                        user_id = await provision_initial_admin(
                            db,
                            payload=payload,
                            institution_name="Meridian Credit",
                        )
            finally:
                released = (
                    await connection.execute(
                        text("SELECT RELEASE_LOCK(:lock_name)"),
                        {"lock_name": LOCK_NAME},
                    )
                ).scalar_one()
                await connection.commit()
                if released != 1:
                    raise RuntimeError("Could not release the initial-admin bootstrap lock.")
    finally:
        await engine.dispose()

    print(f"Initial System Admin created successfully (user_id={user_id}).")


if __name__ == "__main__":
    asyncio.run(run())
