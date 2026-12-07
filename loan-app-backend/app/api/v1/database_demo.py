"""FastAPI Routes for Live MySQL Database Overview, Safe Record Explorer, and Institutions."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db_session
from app.core.rbac import AuthenticatedActor, get_current_actor
from app.services.db_demo_service import (
    explore_database_entity,
    get_current_institution,
    get_live_database_overview,
)

router = APIRouter(tags=["Database Activity & Institutions"])


@router.get("/database/overview")
async def get_db_overview(
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
) -> dict:
    return await get_live_database_overview(db, actor=actor)


@router.get("/database/explorer/{entity}")
async def get_db_explorer(
    entity: str,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=15, ge=1, le=50),
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
) -> dict:
    return await explore_database_entity(
        db, entity=entity, actor=actor, page=page, page_size=page_size
    )


@router.get("/institutions/current")
async def get_institution_current(
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
) -> dict:
    return await get_current_institution(db, actor=actor)
