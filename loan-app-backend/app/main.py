"""FastAPI Main Application Backend Entrypoint (Complete Meridian Credit API + ML Integration)."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.router import api_v1_router
from app.core.config import get_settings
from app.core.database import dispose_db_engine, get_db_session, init_db_engine


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    settings.require_jwt_secret()
    init_db_engine(settings.require_database_url())
    yield
    await dispose_db_engine()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version="1.0.0",
        description=(
            "Authoritative MySQL 8 + RBAC backend for Meridian Credit. Integrates server-to-server "
            "with existing deployed ML research service while preserving human governance."
        ),
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(_request: Request, _exc: Exception) -> JSONResponse:
        # Never expose raw stack traces or DB credentials to API clients
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": "An unexpected internal server error occurred."},
        )

    @app.get("/health", tags=["Health"])
    async def health_check(db: AsyncSession = Depends(get_db_session)) -> dict[str, str]:
        try:
            ver = (await db.execute(text("SELECT VERSION()"))).scalar_one()
        except Exception:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="MySQL 8 database connection unavailable.",
            )
        return {
            "status": "ok",
            "database": "mysql",
            "mysql_version": str(ver),
            "ml_service_url": settings.ml_api_base_url,
        }

    app.include_router(api_v1_router, prefix="/api/v1")
    return app


app = create_app()
