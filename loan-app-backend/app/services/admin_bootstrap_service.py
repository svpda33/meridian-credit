"""Guarded provisioning of the first production System Admin account."""

from __future__ import annotations

import os
from collections.abc import Mapping

from pydantic import EmailStr, TypeAdapter
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import utc_now
from app.core.security import hash_password
from app.models.governance import AuditLog
from app.models.identity import Institution, Role, User
from app.schemas.domain import CreateUserRequest
from app.services.demo_seed_catalog import DEFAULT_INSTITUTION
from app.services.seed_service import seed_roles_and_permissions


def build_initial_admin_payload(
    settings: Settings,
    environ: Mapping[str, str] | None = None,
) -> CreateUserRequest:
    """Validate temporary bootstrap inputs without including secrets in error messages."""
    if settings.environment != "production":
        raise RuntimeError("Initial administrator bootstrap is only allowed in production.")

    source = environ if environ is not None else os.environ
    email = source.get("BOOTSTRAP_ADMIN_EMAIL", "").strip()
    full_name = source.get("BOOTSTRAP_ADMIN_FULL_NAME", "").strip()
    password = source.get("BOOTSTRAP_ADMIN_PASSWORD", "")
    if not email or not full_name or not password:
        raise RuntimeError(
            "Set BOOTSTRAP_ADMIN_EMAIL, BOOTSTRAP_ADMIN_FULL_NAME, and BOOTSTRAP_ADMIN_PASSWORD "
            "temporarily before running this command."
        )
    if not 12 <= len(password) <= 128:
        raise RuntimeError("BOOTSTRAP_ADMIN_PASSWORD must be between 12 and 128 characters.")
    if not 2 <= len(full_name) <= 120:
        raise RuntimeError("BOOTSTRAP_ADMIN_FULL_NAME must be between 2 and 120 characters.")

    validated_email = str(TypeAdapter(EmailStr).validate_python(email)).lower()
    return CreateUserRequest(
        email=validated_email,
        full_name=full_name,
        password=password,
        role_key="admin",
    )


async def provision_initial_admin(
    db: AsyncSession,
    *,
    payload: CreateUserRequest,
    institution_name: str = "Meridian Credit",
) -> int:
    """Create only reference metadata and the first admin; never seed demo users or loan data."""
    existing_admin_id = (
        await db.execute(
            select(User.user_id)
            .join(Role, User.role_id == Role.role_id)
            .where(Role.role_key == "admin")
            .limit(1)
        )
    ).scalar_one_or_none()
    if existing_admin_id is not None:
        raise RuntimeError("An admin account already exists; refusing to bootstrap another.")

    email = str(payload.email).strip().lower()
    existing_email = (
        await db.execute(select(User.user_id).where(User.email == email).limit(1))
    ).scalar_one_or_none()
    if existing_email is not None:
        raise RuntimeError("The bootstrap email already belongs to an account.")

    roles_by_key, _ = await seed_roles_and_permissions(db)
    institution = (
        await db.execute(
            select(Institution).where(
                Institution.code == DEFAULT_INSTITUTION["code"],
                Institution.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if institution is None:
        institution = Institution(
            code=DEFAULT_INSTITUTION["code"],
            name=institution_name,
            status="Active",
            created_at=utc_now(),
            updated_at=utc_now(),
        )
        db.add(institution)
        await db.flush()
    elif institution.status != "Active":
        raise RuntimeError("The existing Meridian Credit institution is not active.")

    now = utc_now()
    user = User(
        institution_id=institution.institution_id,
        role_id=roles_by_key["admin"].role_id,
        email=email,
        password_hash=hash_password(payload.password),
        full_name=payload.full_name,
        is_active=True,
        created_at=now,
        updated_at=now,
    )
    db.add(user)
    await db.flush()

    db.add(
        AuditLog(
            institution_id=institution.institution_id,
            actor_user_id=None,
            actor_email=None,
            actor_role=None,
            event_type="INITIAL_ADMIN_BOOTSTRAPPED",
            entity_type="user",
            entity_id=str(user.user_id),
            new_state_json={"email": email, "role": "admin"},
            summary="Initial System Admin provisioned by the guarded production bootstrap command.",
            created_at=now,
        )
    )
    await db.flush()
    return user.user_id
