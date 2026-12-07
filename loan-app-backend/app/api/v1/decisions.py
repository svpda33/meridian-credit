"""FastAPI Manager Decision Review & Server-to-Server ML Prediction Routes (Phase 5.4–5.5)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import get_db_session
from app.core.rate_limit import ml_rate_limiter, rate_limit
from app.core.rbac import AuthenticatedActor, get_current_actor
from app.schemas.domain import (
    DecisionSubmitRequest,
    Stage1PredictionRunRequest,
    Stage1SimulationRequest,
    Stage2PredictionRunRequest,
    Stage2SimulationRequest,
)
from app.services.decision_service import get_decision_queue_items, submit_manager_decision
from app.services.ml_client_service import (
    run_stage1_prediction,
    run_stage2_prediction,
    simulate_stage1_scenario,
    simulate_stage2_scenario,
)

router = APIRouter(tags=["Decision Review & ML Predictions"])


@router.get("/decisions/queue")
async def get_decision_queue(
    queue: str = Query(default="ready"),
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
) -> dict:
    items = await get_decision_queue_items(db, actor=actor, queue_tab=queue)
    return {"queue": queue, "items": items, "total": len(items)}


@router.post("/applications/{app_code}/decisions")
async def post_decision(
    app_code: str,
    payload: DecisionSubmitRequest,
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
) -> dict:
    app_dto = await submit_manager_decision(
        db, app_code=app_code, payload=payload, actor=actor
    )
    return {"application": app_dto}


@router.post(
    "/applications/{app_code}/predictions/stage1",
    dependencies=[Depends(rate_limit(ml_rate_limiter))],
)
async def post_stage1_prediction(
    app_code: str,
    payload: Stage1PredictionRunRequest = Stage1PredictionRunRequest(),
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> dict:
    return await run_stage1_prediction(
        db, app_code=app_code, actor=actor, persist=payload.persist, settings=settings
    )


@router.post(
    "/applications/{app_code}/predictions/stage2",
    dependencies=[Depends(rate_limit(ml_rate_limiter))],
)
async def post_stage2_prediction(
    app_code: str,
    payload: Stage2PredictionRunRequest = Stage2PredictionRunRequest(),
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> dict:
    return await run_stage2_prediction(
        db, app_code=app_code, actor=actor, req=payload, settings=settings
    )


@router.post(
    "/applications/{app_code}/simulate/stage1",
    dependencies=[Depends(rate_limit(ml_rate_limiter))],
)
async def post_simulate_stage1(
    app_code: str,
    payload: Stage1SimulationRequest = Stage1SimulationRequest(),
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> dict:
    return await simulate_stage1_scenario(
        db, app_code=app_code, actor=actor, req=payload, settings=settings
    )


@router.post(
    "/applications/{app_code}/simulate/stage2",
    dependencies=[Depends(rate_limit(ml_rate_limiter))],
)
async def post_simulate_stage2(
    app_code: str,
    payload: Stage2SimulationRequest = Stage2SimulationRequest(),
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> dict:
    return await simulate_stage2_scenario(
        db, app_code=app_code, actor=actor, req=payload, settings=settings
    )
