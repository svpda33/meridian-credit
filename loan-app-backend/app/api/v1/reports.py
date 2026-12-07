"""FastAPI Authoritative MySQL Reports, Overview Snapshot & CSV Export Routes (Phase 5.5)."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db_session
from app.core.rate_limit import export_rate_limiter, rate_limit
from app.core.rbac import AuthenticatedActor, get_current_actor
from app.services.reports_service import (
    build_reports_snapshot,
    get_academic_evaluation_summary,
    get_overview_illustrative_snapshot,
    render_applications_csv,
    render_officers_csv,
)

router = APIRouter(tags=["Reports & Overview"])


@router.get("/overview/snapshot")
async def get_overview_snapshot(
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
) -> dict:
    return await get_overview_illustrative_snapshot(db, actor=actor)


@router.get("/reports/academic-evaluation")
async def get_reports_academic_evaluation(
    actor: AuthenticatedActor = Depends(get_current_actor),
) -> dict:
    return get_academic_evaluation_summary()


@router.get("/reports/snapshot")
async def get_reports_snapshot(
    date_from: str | None = Query(default=None),
    date_to: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    loan_type: str | None = Query(default=None),
    officer_id: int | None = Query(default=None),
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
) -> dict:
    return await build_reports_snapshot(
        db,
        actor=actor,
        date_from=date_from,
        date_to=date_to,
        status_filter=status_filter,
        loan_type=loan_type,
        officer_id=officer_id,
    )


@router.get(
    "/reports/export.csv",
    dependencies=[Depends(rate_limit(export_rate_limiter))],
)
async def export_reports_csv(
    date_from: str | None = Query(default=None),
    date_to: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    loan_type: str | None = Query(default=None),
    officer_id: int | None = Query(default=None),
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
) -> Response:
    snapshot = await build_reports_snapshot(
        db,
        actor=actor,
        date_from=date_from,
        date_to=date_to,
        status_filter=status_filter,
        loan_type=loan_type,
        officer_id=officer_id,
    )
    csv_body = render_applications_csv(snapshot)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return Response(
        content=csv_body,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="meridian_reports_applications_{stamp}.csv"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get(
    "/reports/officers.csv",
    dependencies=[Depends(rate_limit(export_rate_limiter))],
)
async def export_officers_csv(
    date_from: str | None = Query(default=None),
    date_to: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    loan_type: str | None = Query(default=None),
    officer_id: int | None = Query(default=None),
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
) -> Response:
    snapshot = await build_reports_snapshot(
        db,
        actor=actor,
        date_from=date_from,
        date_to=date_to,
        status_filter=status_filter,
        loan_type=loan_type,
        officer_id=officer_id,
    )
    csv_body = render_officers_csv(snapshot)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return Response(
        content=csv_body,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="meridian_reports_officers_{stamp}.csv"',
            "X-Content-Type-Options": "nosniff",
        },
    )
