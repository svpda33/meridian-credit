"""FastAPI Audit Logs, Notifications & User Governance Routes (Phase 5.4–5.5)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db_session
from app.core.rbac import AuthenticatedActor, get_current_actor
from app.schemas.domain import CreateUserRequest, MarkNotificationReadResponse, UpdateUserRequest
from app.services.governance_service import (
    create_user_admin,
    list_audit_logs,
    list_notifications,
    list_officers,
    list_users_admin,
    mark_all_notifications_read,
    mark_notification_read,
    update_user_admin,
)

router = APIRouter(tags=["Audit, Notifications & Governance"])


@router.get("/audit")
async def get_audit_trail(
    event_type: str | None = Query(default=None),
    entity_id: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=250),
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
) -> dict:
    items = await list_audit_logs(
        db, actor=actor, event_type=event_type, entity_id=entity_id, limit=limit
    )
    return {"items": items, "total": len(items)}


@router.get("/notifications")
async def get_notifications(
    limit: int = Query(default=30, ge=1, le=100),
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
) -> dict:
    items = await list_notifications(db, actor=actor, limit=limit)
    unread_count = sum(1 for i in items if i["unread"])
    return {"items": items, "unread_count": unread_count}


@router.patch("/notifications/{notification_id}/read", response_model=MarkNotificationReadResponse)
async def patch_notification_read(
    notification_id: int,
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
) -> MarkNotificationReadResponse:
    row = await mark_notification_read(db, notification_id=notification_id, actor=actor)
    return MarkNotificationReadResponse(
        notification_id=row.notification_id,
        is_read=bool(row.is_read),
        read_at=row.read_at,
    )


@router.post("/notifications/read-all")
async def post_read_all_notifications(
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
) -> dict:
    updated = await mark_all_notifications_read(db, actor=actor)
    return {"updated": updated}


@router.get("/users/officers")
async def get_officers(
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
) -> dict:
    items = await list_officers(db, actor=actor)
    return {"items": items}


@router.get("/users")
async def get_users(
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
) -> dict:
    items = await list_users_admin(db, actor=actor)
    return {"items": items}


@router.post("/users", status_code=status.HTTP_201_CREATED)
async def post_user(
    payload: CreateUserRequest,
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
) -> dict:
    user_dto = await create_user_admin(db, payload=payload, actor=actor)
    return {"user": user_dto}


@router.patch("/users/{user_id}")
async def patch_user(
    user_id: int,
    payload: UpdateUserRequest,
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
) -> dict:
    user_dto = await update_user_admin(
        db, target_user_id=user_id, payload=payload, actor=actor
    )
    return {"user": user_dto}
