"""Audit Logs, Per-User Notifications, and Admin User Governance Services."""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import ensure_utc, utc_now
from app.core.rbac import AuthenticatedActor
from app.core.security import hash_password
from app.models.governance import AuditLog, Notification
from app.models.identity import Role, User
from app.schemas.domain import CreateUserRequest, UpdateUserRequest


async def list_audit_logs(
    db: AsyncSession,
    *,
    actor: AuthenticatedActor,
    event_type: str | None = None,
    entity_id: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    if actor.role_key not in {"manager", "admin"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Audit log access is restricted to Admin and Manager roles.",
        )

    stmt = select(AuditLog).where(
        (AuditLog.institution_id == actor.institution_id) | (AuditLog.institution_id.is_(None))
    )
    if event_type and event_type != "all":
        stmt = stmt.where(AuditLog.event_type == event_type)
    if entity_id and entity_id.strip():
        stmt = stmt.where(AuditLog.entity_id.ilike(f"%{entity_id.strip()}%"))

    stmt = stmt.order_by(desc(AuditLog.created_at), desc(AuditLog.audit_id)).limit(min(limit, 250))
    rows = (await db.execute(stmt)).scalars().all()

    return [
        {
            "auditId": r.audit_id,
            "eventType": r.event_type,
            "entityType": r.entity_type,
            "entityId": r.entity_id,
            "actorEmail": r.actor_email,
            "actorRole": r.actor_role,
            "summary": r.summary,
            "previousState": r.previous_state_json,
            "newState": r.new_state_json,
            "ipAddress": r.ip_address,
            "createdAt": ensure_utc(r.created_at).isoformat(),  # type: ignore[union-attr]
        }
        for r in rows
    ]


async def list_notifications(
    db: AsyncSession, *, actor: AuthenticatedActor, limit: int = 30
) -> list[dict[str, Any]]:
    stmt = (
        select(Notification)
        .where(
            Notification.institution_id == actor.institution_id,
            Notification.recipient_user_id == actor.user.user_id,
        )
        .order_by(desc(Notification.created_at), desc(Notification.notification_id))
        .limit(min(limit, 100))
    )
    rows = (await db.execute(stmt)).scalars().all()
    return [
        {
            "id": r.notification_id,
            "title": r.title,
            "body": r.body,
            "severity": r.severity,
            "unread": not bool(r.is_read),
            "time": ensure_utc(r.created_at).strftime("%d %b %Y, %H:%M"),  # type: ignore[union-attr]
        }
        for r in rows
    ]


async def mark_notification_read(
    db: AsyncSession, *, notification_id: int, actor: AuthenticatedActor
) -> Notification:
    notif = (
        await db.execute(
            select(Notification).where(
                Notification.notification_id == notification_id,
                Notification.recipient_user_id == actor.user.user_id,
            )
        )
    ).scalar_one_or_none()
    if notif is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found.")
    if not notif.is_read:
        notif.is_read = True
        notif.read_at = utc_now()
        await db.commit()
    return notif


async def mark_all_notifications_read(db: AsyncSession, *, actor: AuthenticatedActor) -> int:
    rows = (
        await db.execute(
            select(Notification).where(
                Notification.recipient_user_id == actor.user.user_id,
                Notification.is_read.is_(False),
            )
        )
    ).scalars().all()
    now = utc_now()
    for r in rows:
        r.is_read = True
        r.read_at = now
    if rows:
        await db.commit()
    return len(rows)


async def list_officers(db: AsyncSession, *, actor: AuthenticatedActor) -> list[dict[str, Any]]:
    if actor.role_key not in {"manager", "admin", "loan_officer"}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Staff access required.")
    stmt = (
        select(User)
        .join(Role, User.role_id == Role.role_id)
        .where(
            User.institution_id == actor.institution_id,
            User.is_active.is_(True),
            User.deleted_at.is_(None),
            Role.role_key == "loan_officer",
        )
        .order_by(User.full_name.asc())
    )
    users = (await db.execute(stmt)).scalars().all()
    return [{"userId": u.user_id, "fullName": u.full_name, "email": u.email} for u in users]


async def list_users_admin(db: AsyncSession, *, actor: AuthenticatedActor) -> list[dict[str, Any]]:
    if actor.role_key != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin role required.")
    stmt = (
        select(User, Role)
        .join(Role, User.role_id == Role.role_id)
        .where(User.institution_id == actor.institution_id, User.deleted_at.is_(None))
        .order_by(User.user_id.asc())
    )
    rows = (await db.execute(stmt)).all()
    return [
        {
            "userId": u.user_id,
            "email": u.email,
            "fullName": u.full_name,
            "role": r.role_key,
            "roleDisplayName": r.display_name,
            "isActive": bool(u.is_active),
        }
        for u, r in rows
    ]


async def create_user_admin(
    db: AsyncSession, *, payload: CreateUserRequest, actor: AuthenticatedActor
) -> dict[str, Any]:
    if actor.role_key != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin role required.")
    email = payload.email.strip().lower()
    existing = (
        await db.execute(select(User).where(User.email == email, User.deleted_at.is_(None)))
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Active user with this email already exists.")

    role = (await db.execute(select(Role).where(Role.role_key == payload.role_key))).scalar_one()
    now = utc_now()
    user = User(
        institution_id=actor.institution_id,
        role_id=role.role_id,
        email=email,
        password_hash=hash_password(payload.password),
        full_name=payload.full_name.strip(),
        is_active=True,
        created_at=now,
        updated_at=now,
    )
    db.add(user)
    await db.flush()
    db.add(
        AuditLog(
            institution_id=actor.institution_id,
            actor_user_id=actor.user.user_id,
            actor_email=actor.user.email,
            actor_role=actor.role_key,
            event_type="ADMIN_USER_CREATED",
            entity_type="user",
            entity_id=str(user.user_id),
            new_state_json={"email": user.email, "role": role.role_key},
            summary=f"Admin created user {user.email} with role '{role.role_key}'.",
            created_at=now,
        )
    )
    await db.commit()
    return {
        "userId": user.user_id,
        "email": user.email,
        "fullName": user.full_name,
        "role": role.role_key,
        "isActive": bool(user.is_active),
    }


async def update_user_admin(
    db: AsyncSession, *, target_user_id: int, payload: UpdateUserRequest, actor: AuthenticatedActor
) -> dict[str, Any]:
    if actor.role_key != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin role required.")
    user = (
        await db.execute(
            select(User).where(
                User.user_id == target_user_id,
                User.institution_id == actor.institution_id,
                User.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")

    prev = {"is_active": user.is_active, "role_id": user.role_id, "full_name": user.full_name}
    if payload.full_name is not None:
        user.full_name = payload.full_name.strip()
    if payload.is_active is not None:
        user.is_active = payload.is_active
    if payload.role_key is not None:
        new_role = (await db.execute(select(Role).where(Role.role_key == payload.role_key))).scalar_one()
        user.role_id = new_role.role_id
    now = utc_now()
    user.updated_at = now

    role_row = (await db.execute(select(Role).where(Role.role_id == user.role_id))).scalar_one()
    db.add(
        AuditLog(
            institution_id=actor.institution_id,
            actor_user_id=actor.user.user_id,
            actor_email=actor.user.email,
            actor_role=actor.role_key,
            event_type="ADMIN_USER_UPDATED",
            entity_type="user",
            entity_id=str(user.user_id),
            previous_state_json=prev,
            new_state_json={"is_active": user.is_active, "role": role_row.role_key},
            summary=f"Admin updated user {user.email}.",
            created_at=now,
        )
    )
    await db.commit()
    return {
        "userId": user.user_id,
        "email": user.email,
        "fullName": user.full_name,
        "role": role_row.role_key,
        "isActive": bool(user.is_active),
    }
