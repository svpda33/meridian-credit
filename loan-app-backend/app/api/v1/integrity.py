"""FastAPI endpoints for Application Integrity & Anomaly Detection."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db_session
from app.core.rate_limit import export_rate_limiter, rate_limit
from app.core.rbac import AuthenticatedActor, get_current_actor
from app.schemas.integrity import (
    IntegrityResolutionRequest,
    IntegrityReviewRequest,
    IntegrityRuleConfigUpdateRequest,
)
from app.services.integrity_service import (
    build_integrity_report,
    get_application_integrity_summary,
    get_integrity_finding_detail,
    list_integrity_rules,
    render_integrity_csv,
    reopen_integrity_finding,
    resolve_integrity_finding,
    review_integrity_finding,
    run_integrity_check,
    update_integrity_rule,
)

router = APIRouter(tags=["Application Integrity"])


@router.post("/applications/{app_code}/integrity-checks")
async def post_run_integrity_check(
    app_code: str,
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
) -> dict:
    return await run_integrity_check(db, app_code=app_code, actor=actor)


@router.get("/applications/{app_code}/integrity-findings")
async def get_application_integrity_findings(
    app_code: str,
    status_filter: str | None = Query(default=None, alias="status"),
    severity: str | None = Query(default=None),
    category: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
) -> dict:
    return await get_application_integrity_summary(
        db,
        app_code=app_code,
        actor=actor,
        status_filter=status_filter,
        severity_filter=severity,
        category_filter=category,
        limit=limit,
        offset=offset,
    )


@router.get("/integrity-findings/{finding_id}")
async def get_finding(
    finding_id: int,
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
) -> dict:
    return await get_integrity_finding_detail(db, finding_id=finding_id, actor=actor)


@router.patch("/integrity-findings/{finding_id}/review")
async def patch_finding_review(
    finding_id: int,
    payload: IntegrityReviewRequest,
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
) -> dict:
    return await review_integrity_finding(db, finding_id=finding_id, payload=payload, actor=actor)


@router.post("/integrity-findings/{finding_id}/resolve")
async def post_finding_resolve(
    finding_id: int,
    payload: IntegrityResolutionRequest,
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
) -> dict:
    return await resolve_integrity_finding(
        db, finding_id=finding_id, payload=payload, actor=actor, as_false_positive=False
    )


@router.post("/integrity-findings/{finding_id}/false-positive")
async def post_finding_false_positive(
    finding_id: int,
    payload: IntegrityResolutionRequest,
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
) -> dict:
    return await resolve_integrity_finding(
        db, finding_id=finding_id, payload=payload, actor=actor, as_false_positive=True
    )


@router.post("/integrity-findings/{finding_id}/reopen")
async def post_finding_reopen(
    finding_id: int,
    payload: IntegrityResolutionRequest,
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
) -> dict:
    return await reopen_integrity_finding(db, finding_id=finding_id, payload=payload, actor=actor)


@router.get("/integrity/rules")
async def get_integrity_rules(
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
) -> dict:
    return await list_integrity_rules(db, actor=actor)


@router.patch("/integrity/rules/{rule_id}")
async def patch_integrity_rule(
    rule_id: str,
    payload: IntegrityRuleConfigUpdateRequest,
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
) -> dict:
    return await update_integrity_rule(db, rule_id=rule_id, payload=payload, actor=actor)


@router.get("/reports/integrity")
async def get_integrity_report(
    date_from: str | None = Query(default=None),
    date_to: str | None = Query(default=None),
    category: str | None = Query(default=None),
    severity: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
) -> dict:
    return await build_integrity_report(
        db,
        actor=actor,
        date_from=date_from,
        date_to=date_to,
        category=category,
        severity=severity,
        status_filter=status_filter,
    )


@router.get(
    "/reports/integrity.csv",
    dependencies=[Depends(rate_limit(export_rate_limiter))],
)
async def export_integrity_csv(
    date_from: str | None = Query(default=None),
    date_to: str | None = Query(default=None),
    category: str | None = Query(default=None),
    severity: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
) -> Response:
    report = await build_integrity_report(
        db,
        actor=actor,
        date_from=date_from,
        date_to=date_to,
        category=category,
        severity=severity,
        status_filter=status_filter,
    )
    csv_body = render_integrity_csv(report)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return Response(
        content=csv_body,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="meridian_integrity_findings_{stamp}.csv"',
            "X-Content-Type-Options": "nosniff",
        },
    )
