"""API v1 aggregate router."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1.applications import router as applications_router
from app.api.v1.auth import router as auth_router
from app.api.v1.database_demo import router as database_demo_router
from app.api.v1.decisions import router as decisions_router
from app.api.v1.governance import router as governance_router
from app.api.v1.integrity import router as integrity_router
from app.api.v1.reports import router as reports_router

api_v1_router = APIRouter()
api_v1_router.include_router(auth_router)
api_v1_router.include_router(applications_router)
api_v1_router.include_router(decisions_router)
api_v1_router.include_router(integrity_router)
api_v1_router.include_router(reports_router)
api_v1_router.include_router(governance_router)
api_v1_router.include_router(database_demo_router)
