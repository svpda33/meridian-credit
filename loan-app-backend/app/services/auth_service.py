"""Authentication, session rotation, revocation, lockout, and audit service."""

from __future__ import annotations

import uuid
from datetime import timedelta

from fastapi import HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import ensure_utc, utc_now
from app.core.rbac import ROLE_PERMISSION_MAP
from app.core.security import (
    create_access_token,
    generate_refresh_token,
    hash_refresh_token,
    verify_password,
)
from app.models.governance import AuditLog
from app.models.identity import Institution, Permission, Role, RolePermission, User, UserSession
from app.schemas.auth import (
    AuthenticatedUserDTO,
    DemoStakeholderDTO,
    DemoStakeholdersResponse,
    TokenResponse,
)


DEMO_STAKEHOLDER_EMAILS: dict[str, tuple[str, str, str]] = {
    "admin": ("System Admin", "admin@meridiancredit.io", "Kiran Deshmukh"),
    "loan_officer": ("Loan Officer", "ananya.rao@meridiancredit.io", "Ananya Rao"),
    "manager": ("Credit Manager", "manager@meridiancredit.io", "Shiva Prasad"),
}


def is_demo_stakeholder_entry_enabled(settings: Settings | None = None) -> bool:
    cfg = settings or get_settings()
    return bool(cfg.allow_demo_seed) and cfg.environment.strip().lower() != "production"


def list_demo_stakeholders(settings: Settings | None = None) -> DemoStakeholdersResponse:
    if not is_demo_stakeholder_entry_enabled(settings):
        return DemoStakeholdersResponse(enabled=False, stakeholders=[])
    return DemoStakeholdersResponse(
        enabled=True,
        stakeholders=[
            DemoStakeholderDTO(
                role_key=rk,  # type: ignore[arg-type]
                role_label=label,
                email=email,
                full_name=full_name,
            )
            for rk, (label, email, full_name) in DEMO_STAKEHOLDER_EMAILS.items()
        ],
    )


async def authenticate_demo_stakeholder(
    db: AsyncSession,
    *,
    role_key: str,
    user_agent: str | None = None,
    ip_address: str | None = None,
    settings: Settings | None = None,
) -> tuple[TokenResponse, str]:
    """
    Backend-controlled direct demo-role entry.
    Strictly disabled unless ALLOW_DEMO_SEED=true and non-production environment.
    Issues a genuine revocable MySQL UserSession, refresh token hash, and signed HS256 JWT.
    """
    cfg = settings or get_settings()
    if not is_demo_stakeholder_entry_enabled(cfg):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Direct demo stakeholder entry is disabled in this environment.",
        )

    entry = DEMO_STAKEHOLDER_EMAILS.get(role_key)
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported stakeholder role.",
        )
    role_label, target_email, _ = entry
    now = utc_now()

    stmt = (
        select(User, Role, Institution)
        .join(Role, User.role_id == Role.role_id)
        .join(Institution, User.institution_id == Institution.institution_id)
        .where(
            User.email == target_email,
            Role.role_key == role_key,
            User.deleted_at.is_(None),
        )
    )
    row = (await db.execute(stmt)).first()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Seeded {role_label} account ({target_email}) was not found. Run seed_demo_data.py --activate-dev-accounts.",
        )

    user, role, institution = row
    if not user.is_active or institution.status != "Active":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Seeded {role_label} account is inactive. Activate dev accounts before using demo entry.",
        )

    user.last_login_at = now
    session_id = str(uuid.uuid4())
    raw_refresh = generate_refresh_token()
    session_row = UserSession(
        session_id=session_id,
        user_id=user.user_id,
        refresh_token_hash=hash_refresh_token(raw_refresh),
        user_agent=(user_agent or "")[:255] or None,
        ip_address=(ip_address or "")[:45] or None,
        expires_at=now + timedelta(days=cfg.refresh_token_expire_days),
        created_at=now,
    )
    db.add(session_row)

    await _write_auth_audit(
        db,
        institution_id=user.institution_id,
        actor_user_id=user.user_id,
        actor_email=user.email,
        actor_role=role.role_key,
        event_type="AUTH_DEMO_ROLE_ENTRY",
        entity_id=session_id,
        ip_address=ip_address,
        summary=f"Direct local demo stakeholder entry issued for {role_label} ({user.email}).",
    )
    await db.commit()

    access_token, ttl = create_access_token(
        user_id=user.user_id,
        institution_id=user.institution_id,
        role_key=role.role_key,
        session_id=session_id,
        settings=cfg,
    )
    perms = await _load_user_permissions(db, role.role_id, role.role_key)

    return (
        TokenResponse(
            access_token=access_token,
            expires_in_seconds=ttl,
            user=AuthenticatedUserDTO(
                user_id=user.user_id,
                institution_id=user.institution_id,
                institution_code=institution.code,
                institution_name=institution.name,
                email=user.email,
                full_name=user.full_name,
                role=role.role_key,
                role_display_name=role.display_name,
                permissions=perms,
                last_login_at=ensure_utc(user.last_login_at),
            ),
        ),
        raw_refresh,
    )


async def _load_user_permissions(db: AsyncSession, role_id: int, role_key: str) -> list[str]:
    stmt = (
        select(Permission.perm_key)
        .join(RolePermission, RolePermission.permission_id == Permission.permission_id)
        .where(RolePermission.role_id == role_id)
    )
    perms = sorted(set((await db.execute(stmt)).scalars().all()))
    if perms:
        return perms
    return sorted(ROLE_PERMISSION_MAP.get(role_key, set()))


async def _write_auth_audit(
    db: AsyncSession,
    *,
    institution_id: int | None,
    actor_user_id: int | None,
    actor_email: str | None,
    actor_role: str | None,
    event_type: str,
    entity_id: str,
    ip_address: str | None,
    summary: str,
) -> None:
    db.add(
        AuditLog(
            institution_id=institution_id,
            actor_user_id=actor_user_id,
            actor_email=actor_email,
            actor_role=actor_role,
            event_type=event_type,
            entity_type="user_session",
            entity_id=entity_id,
            ip_address=ip_address,
            summary=summary,
            created_at=utc_now(),
        )
    )


async def authenticate_user(
    db: AsyncSession,
    *,
    email: str,
    password: str,
    user_agent: str | None = None,
    ip_address: str | None = None,
    settings: Settings | None = None,
) -> tuple[TokenResponse, str]:
    """Verify credentials with Argon2id, enforce lockout policy, issue JWT + DB session."""
    cfg = settings or get_settings()
    normalized_email = email.strip().lower()
    now = utc_now()

    stmt = (
        select(User, Role, Institution)
        .join(Role, User.role_id == Role.role_id)
        .join(Institution, User.institution_id == Institution.institution_id)
        .where(User.email == normalized_email, User.deleted_at.is_(None))
    )
    row = (await db.execute(stmt)).first()

    if row is None:
        await _write_auth_audit(
            db,
            institution_id=None,
            actor_user_id=None,
            actor_email=normalized_email,
            actor_role=None,
            event_type="AUTH_LOGIN_FAILED",
            entity_id="unknown",
            ip_address=ip_address,
            summary="Failed login attempt for unrecognized email.",
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    user, role, institution = row

    if not user.is_active or institution.status != "Active":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account or institution is inactive.",
        )

    if user.locked_until and ensure_utc(user.locked_until) > now:  # type: ignore[operator]
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account temporarily locked due to repeated failed login attempts.",
        )

    if not verify_password(password, user.password_hash):
        user.failed_login_attempts += 1
        if user.failed_login_attempts >= cfg.max_failed_login_attempts:
            user.locked_until = now + timedelta(minutes=cfg.login_lockout_minutes)
        await _write_auth_audit(
            db,
            institution_id=user.institution_id,
            actor_user_id=user.user_id,
            actor_email=user.email,
            actor_role=role.role_key,
            event_type="AUTH_LOGIN_FAILED",
            entity_id=str(user.user_id),
            ip_address=ip_address,
            summary=f"Invalid password attempt ({user.failed_login_attempts} of {cfg.max_failed_login_attempts}).",
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    # Success: reset failed counters, create revocable DB session + refresh hash
    user.failed_login_attempts = 0
    user.locked_until = None
    user.last_login_at = now

    session_id = str(uuid.uuid4())
    raw_refresh = generate_refresh_token()
    session_row = UserSession(
        session_id=session_id,
        user_id=user.user_id,
        refresh_token_hash=hash_refresh_token(raw_refresh),
        user_agent=(user_agent or "")[:255] or None,
        ip_address=(ip_address or "")[:45] or None,
        expires_at=now + timedelta(days=cfg.refresh_token_expire_days),
        created_at=now,
    )
    db.add(session_row)

    await _write_auth_audit(
        db,
        institution_id=user.institution_id,
        actor_user_id=user.user_id,
        actor_email=user.email,
        actor_role=role.role_key,
        event_type="AUTH_LOGIN_SUCCESS",
        entity_id=session_id,
        ip_address=ip_address,
        summary="Authenticated session issued.",
    )
    await db.commit()

    access_token, ttl = create_access_token(
        user_id=user.user_id,
        institution_id=user.institution_id,
        role_key=role.role_key,
        session_id=session_id,
        settings=cfg,
    )
    perms = await _load_user_permissions(db, role.role_id, role.role_key)

    return (
        TokenResponse(
            access_token=access_token,
            expires_in_seconds=ttl,
            user=AuthenticatedUserDTO(
                user_id=user.user_id,
                institution_id=user.institution_id,
                institution_code=institution.code,
                institution_name=institution.name,
                email=user.email,
                full_name=user.full_name,
                role=role.role_key,
                role_display_name=role.display_name,
                permissions=perms,
                last_login_at=ensure_utc(user.last_login_at),
            ),
        ),
        raw_refresh,
    )


async def rotate_refresh_session(
    db: AsyncSession,
    *,
    raw_refresh_token: str,
    user_agent: str | None = None,
    ip_address: str | None = None,
    settings: Settings | None = None,
) -> tuple[TokenResponse, str]:
    """Rotate refresh token atomically and revoke stale session to prevent replay."""
    cfg = settings or get_settings()
    token_hash = hash_refresh_token(raw_refresh_token)
    now = utc_now()

    stmt = (
        select(UserSession, User, Role, Institution)
        .join(User, UserSession.user_id == User.user_id)
        .join(Role, User.role_id == Role.role_id)
        .join(Institution, User.institution_id == Institution.institution_id)
        .where(UserSession.refresh_token_hash == token_hash)
    )
    row = (await db.execute(stmt)).first()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid refresh token.",
        )

    old_session, user, role, institution = row

    if old_session.revoked_at is not None:
        # Replay attempt detected -> revoke all active sessions for this user immediately
        await db.execute(
            update(UserSession)
            .where(UserSession.user_id == user.user_id, UserSession.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        await _write_auth_audit(
            db,
            institution_id=user.institution_id,
            actor_user_id=user.user_id,
            actor_email=user.email,
            actor_role=role.role_key,
            event_type="AUTH_REFRESH_REPLAY_DETECTED",
            entity_id=old_session.session_id,
            ip_address=ip_address,
            summary="Revoked all active user sessions after refresh-token reuse attempt.",
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token already used or revoked.",
        )

    if (
        ensure_utc(old_session.expires_at) <= now  # type: ignore[operator]
        or not user.is_active
        or user.deleted_at is not None
        or institution.status != "Active"
    ):
        old_session.revoked_at = now
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh session expired or account disabled.",
        )

    # Revoke previous refresh session and issue rotated child session
    old_session.revoked_at = now
    new_session_id = str(uuid.uuid4())
    new_raw_refresh = generate_refresh_token()
    db.add(
        UserSession(
            session_id=new_session_id,
            user_id=user.user_id,
            refresh_token_hash=hash_refresh_token(new_raw_refresh),
            user_agent=(user_agent or "")[:255] or None,
            ip_address=(ip_address or "")[:45] or None,
            expires_at=now + timedelta(days=cfg.refresh_token_expire_days),
            created_at=now,
        )
    )
    await _write_auth_audit(
        db,
        institution_id=user.institution_id,
        actor_user_id=user.user_id,
        actor_email=user.email,
        actor_role=role.role_key,
        event_type="AUTH_TOKEN_ROTATED",
        entity_id=new_session_id,
        ip_address=ip_address,
        summary=f"Rotated refresh session from {old_session.session_id}.",
    )
    await db.commit()

    access_token, ttl = create_access_token(
        user_id=user.user_id,
        institution_id=user.institution_id,
        role_key=role.role_key,
        session_id=new_session_id,
        settings=cfg,
    )
    perms = await _load_user_permissions(db, role.role_id, role.role_key)

    return (
        TokenResponse(
            access_token=access_token,
            expires_in_seconds=ttl,
            user=AuthenticatedUserDTO(
                user_id=user.user_id,
                institution_id=user.institution_id,
                institution_code=institution.code,
                institution_name=institution.name,
                email=user.email,
                full_name=user.full_name,
                role=role.role_key,
                role_display_name=role.display_name,
                permissions=perms,
                last_login_at=ensure_utc(user.last_login_at),
            ),
        ),
        new_raw_refresh,
    )


async def revoke_session(
    db: AsyncSession,
    *,
    session_id: str | None = None,
    raw_refresh_token: str | None = None,
    ip_address: str | None = None,
) -> bool:
    """Revoke active session by session_id and/or raw refresh cookie token."""
    now = utc_now()
    revoked = False

    if session_id:
        sess = (
            await db.execute(select(UserSession).where(UserSession.session_id == session_id))
        ).scalar_one_or_none()
        if sess and sess.revoked_at is None:
            sess.revoked_at = now
            revoked = True
            await _write_auth_audit(
                db,
                institution_id=None,
                actor_user_id=sess.user_id,
                actor_email=None,
                actor_role=None,
                event_type="AUTH_LOGOUT",
                entity_id=sess.session_id,
                ip_address=ip_address,
                summary="Session revoked via logout.",
            )

    if raw_refresh_token:
        token_hash = hash_refresh_token(raw_refresh_token)
        sess = (
            await db.execute(
                select(UserSession).where(UserSession.refresh_token_hash == token_hash)
            )
        ).scalar_one_or_none()
        if sess and sess.revoked_at is None:
            sess.revoked_at = now
            revoked = True
            await _write_auth_audit(
                db,
                institution_id=None,
                actor_user_id=sess.user_id,
                actor_email=None,
                actor_role=None,
                event_type="AUTH_LOGOUT",
                entity_id=sess.session_id,
                ip_address=ip_address,
                summary="Refresh cookie session revoked via logout.",
            )

    if revoked:
        await db.commit()
    return revoked
