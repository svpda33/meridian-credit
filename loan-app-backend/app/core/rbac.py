"""Server-side RBAC, DB identity resolution, institution scoping, ownership, and maker-checker guards."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import ensure_utc, get_db_session, utc_now
from app.core.security import decode_access_token
from app.models.applications import ApplicationDocument, LoanApplication
from app.models.identity import Permission, Role, RolePermission, User, UserSession

bearer_scheme = HTTPBearer(auto_error=False)


ROLE_PERMISSION_MAP: dict[str, set[str]] = {
    "admin": {
        "users:manage",
        "institutions:read",
        "application:read_all",
        "note:write_internal",
        "report:read_all",
        "report:export_csv",
        "audit:read",
        "database:read",
        "notifications:read",
    },
    "manager": {
        "officers:read",
        "application:read_all",
        "application:assign",
        "application:update_status",
        "document:verify",
        "note:write_supervisory",
        "prediction:run",
        "simulation:run",
        "decision:review_queue",
        "decision:finalize",
        "report:read_all",
        "report:export_csv",
        "audit:read",
        "notifications:read",
    },
    "loan_officer": {
        "application:read_assigned",
        "application:create",
        "application:update_status_assigned",
        "document:verify_assigned",
        "note:write_recommendation",
        "prediction:run_assigned",
        "simulation:run_assigned",
        "decision:read_assigned",
        "report:read_assigned",
        "report:export_csv_assigned",
        "notifications:read",
    },
}


@dataclass(frozen=True)
class AuthenticatedActor:
    """Verified server-side actor context loaded from MySQL (never from client headers)."""

    user: User
    role_key: str
    institution_id: int
    session_id: str
    permissions: frozenset[str]


async def get_current_actor(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> AuthenticatedActor:
    """
    Resolve identity strictly from verified JWT -> active MySQL UserSession -> active DB User + Role.
    Rejects revoked sessions, inactive/soft-deleted users, and locked accounts immediately.
    """
    if not credentials or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication credentials were not provided.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        payload = decode_access_token(credentials.credentials, settings)
        user_id = int(payload["sub"])
        session_id = str(payload["sid"])
    except (jwt.PyJWTError, ValueError, KeyError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Verify session has not been revoked or expired
    sess_stmt = select(UserSession).where(
        UserSession.session_id == session_id,
        UserSession.user_id == user_id,
    )
    sess_row = (await db.execute(sess_stmt)).scalar_one_or_none()
    now = utc_now()
    if (
        sess_row is None
        or sess_row.revoked_at is not None
        or ensure_utc(sess_row.expires_at) <= now  # type: ignore[operator]
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session is revoked or expired.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Fetch authoritative user + role from DB (never trust claims alone for role/active state)
    user_stmt = (
        select(User, Role)
        .join(Role, User.role_id == Role.role_id)
        .where(
            User.user_id == user_id,
            User.deleted_at.is_(None),
        )
    )
    row = (await db.execute(user_stmt)).first()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authenticated account no longer exists.",
        )

    user, role = row
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is deactivated.",
        )
    if user.locked_until and ensure_utc(user.locked_until) > now:  # type: ignore[operator]
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is temporarily locked due to failed login attempts.",
        )

    perm_stmt = (
        select(Permission.perm_key)
        .join(RolePermission, RolePermission.permission_id == Permission.permission_id)
        .where(RolePermission.role_id == role.role_id)
    )
    db_perms = set((await db.execute(perm_stmt)).scalars().all())
    # Fallback to canonical role map if permission table not populated in lightweight unit setup
    effective_perms = db_perms if db_perms else ROLE_PERMISSION_MAP.get(role.role_key, set())

    actor = AuthenticatedActor(
        user=user,
        role_key=role.role_key,
        institution_id=user.institution_id,
        session_id=session_id,
        permissions=frozenset(effective_perms),
    )
    request.state.actor = actor
    return actor


def require_roles(*allowed_roles: str):
    """Enforce verified DB role membership."""

    async def _guard(actor: AuthenticatedActor = Depends(get_current_actor)) -> AuthenticatedActor:
        if actor.role_key not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{actor.role_key}' is not authorized for this resource.",
            )
        return actor

    return _guard


def require_permission(perm_key: str):
    """Enforce fine-grained server-side permission."""

    async def _guard(actor: AuthenticatedActor = Depends(get_current_actor)) -> AuthenticatedActor:
        if perm_key not in actor.permissions:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Missing required permission: {perm_key}",
            )
        return actor

    return _guard


def assert_application_read_access(actor: AuthenticatedActor, app: LoanApplication) -> None:
    """
    Enforce institution boundary + role-specific record visibility:
      - Must belong to actor's institution (prevents cross-tenant access / IDOR).
      - Loan Officer: ONLY assigned applications (`app.assigned_officer_id == actor.user.user_id`).
      - Manager / Admin: institution-wide read visibility.
    """
    if app.institution_id != actor.institution_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found.")

    if actor.role_key == "loan_officer":
        if app.assigned_officer_id != actor.user.user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Loan Officers may only access applications assigned to them.",
            )
        return

    if actor.role_key in {"manager", "admin"}:
        return

    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")


def assert_application_write_access(
    actor: AuthenticatedActor,
    app: LoanApplication,
    *,
    allowed_roles: Iterable[str],
) -> None:
    """Enforce role and ownership/assignment checks for mutating workflow endpoints."""
    if app.institution_id != actor.institution_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found.")
    if actor.role_key not in set(allowed_roles):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Role '{actor.role_key}' cannot modify this resource.",
        )
    if actor.role_key == "loan_officer" and app.assigned_officer_id != actor.user.user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Loan Officers can only update applications assigned to them.",
        )


def enforce_maker_checker(
    actor: AuthenticatedActor,
    app: LoanApplication,
    documents: Iterable[ApplicationDocument],
) -> None:
    """
    Maker-Checker Governance Enforcement for Final Manager Decisions:
      - Only verified `manager` role can finalize (Approve / Reject / Return).
      - Admin and Loan Officer are strictly denied.
      - Tracks ACTUAL application creator (`created_by_user_id`), applicant record (`applicant_user_id`),
        AND ACTUAL verification actors (`doc.verified_by_user_id`) — never relying on
        `assigned_officer_id` alone!
    """
    if app.institution_id != actor.institution_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found.")

    if actor.role_key != "manager" or "decision:finalize" not in actor.permissions:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only an authorized Manager may execute final lending decisions.",
        )

    uid = actor.user.user_id
    if app.applicant_user_id is not None and app.applicant_user_id == uid:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Maker-checker violation: cannot decide on your own loan application.",
        )

    if app.created_by_user_id is not None and app.created_by_user_id == uid:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Maker-checker violation: application creator cannot perform final Decision Review on the same application.",
        )

    verifier_ids = {
        doc.verified_by_user_id
        for doc in documents
        if doc.deleted_at is None and doc.verified_by_user_id is not None
    }
    if uid in verifier_ids:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Maker-checker violation: user who verified supporting documents cannot finalize Decision Review on the same application.",
        )

    if app.assigned_officer_id is not None and app.assigned_officer_id == uid:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Maker-checker violation: assigned underwriting officer cannot cast the final Manager decision.",
        )
