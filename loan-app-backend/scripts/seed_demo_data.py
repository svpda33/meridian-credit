"""CLI entrypoint for idempotent Stage 5.3 MySQL 8 demo-data migration."""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

# Allow running directly as `python scripts/seed_demo_data.py`
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings
from app.core.database import build_async_engine, build_session_factory
from app.services.seed_service import seed_demo_dataset


async def _run(activate_dev_accounts: bool) -> None:
    settings = get_settings()
    engine = build_async_engine(settings.require_database_url(), settings)
    factory = build_session_factory(engine)
    try:
        async with factory() as session:
            summary = await seed_demo_dataset(
                session,
                activate_dev_accounts=activate_dev_accounts,
                settings=settings,
            )
            print("Seed completed:", summary)
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Idempotent MySQL 8 seeder for Meridian Credit Stage 5.3."
    )
    parser.add_argument(
        "--activate-dev-accounts",
        action="store_true",
        help=(
            "Activate the 5 development role accounts using DEMO_SEED_PASSWORD "
            "(requires ENVIRONMENT=development and ALLOW_DEMO_SEED=true)."
        ),
    )
    args = parser.parse_args()
    asyncio.run(_run(activate_dev_accounts=args.activate_dev_accounts))


if __name__ == "__main__":
    main()
