"""FastAPI authentication routes (Phase 5.2): login, refresh rotation, logout, and verified profile."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import ensure_utc, get_db_session
from app.core.rate_limit import login_rate_limiter, rate_limit
from app.core.rbac import AuthenticatedActor, bearer_scheme, get_current_actor
from app.core.security import decode_access_token
from app.models.identity import Institution
from app.schemas.auth import (
    AuthenticatedUserDTO,
    DemoStakeholderEntryRequest,
    DemoStakeholdersResponse,
    LoginRequest,
    LogoutResponse,
    TokenResponse,
)
from app.services.auth_service import (
    authenticate_demo_stakeholder,
    authenticate_user,
    list_demo_stakeholders,
    revoke_session,
    rotate_refresh_session,
)

router = APIRouter(prefix="/auth", tags=["Authentication"])


def _set_refresh_cookie(response: Response, raw_token: str, settings: Settings) -> None:
    response.set_cookie(
        key=settings.refresh_cookie_name,
        value=raw_token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        max_age=int(settings.refresh_token_expire_days) * 86400,
        path="/api/v1/auth",
    )


@router.post(
    "/login",
    response_model=TokenResponse,
    dependencies=[Depends(rate_limit(login_rate_limiter))],
)
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> TokenResponse:
    token_res, raw_refresh = await authenticate_user(
        db,
        email=payload.email,
        password=payload.password,
        user_agent=request.headers.get("user-agent"),
        ip_address=request.client.host if request.client else None,
        settings=settings,
    )
    _set_refresh_cookie(response, raw_refresh, settings)
    return token_res


@router.get("/demo-stakeholders", response_model=DemoStakeholdersResponse)
async def get_demo_stakeholders(
    settings: Settings = Depends(get_settings),
) -> DemoStakeholdersResponse:
    return list_demo_stakeholders(settings)


@router.post(
    "/demo-entry",
    response_model=TokenResponse,
    dependencies=[Depends(rate_limit(login_rate_limiter))],
)
async def demo_stakeholder_entry(
    payload: DemoStakeholderEntryRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> TokenResponse:
    token_res, raw_refresh = await authenticate_demo_stakeholder(
        db,
        role_key=payload.role_key,
        user_agent=request.headers.get("user-agent"),
        ip_address=request.client.host if request.client else None,
        settings=settings,
    )
    _set_refresh_cookie(response, raw_refresh, settings)
    return token_res


@router.post("/refresh", response_model=TokenResponse)
async def refresh_session(
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> TokenResponse:
    raw_refresh = request.cookies.get(settings.refresh_cookie_name)
    if not raw_refresh:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing refresh token cookie.",
        )

    token_res, new_raw_refresh = await rotate_refresh_session(
        db,
        raw_refresh_token=raw_refresh,
        user_agent=request.headers.get("user-agent"),
        ip_address=request.client.host if request.client else None,
        settings=settings,
    )
    _set_refresh_cookie(response, new_raw_refresh, settings)
    return token_res


@router.post("/logout", response_model=LogoutResponse)
async def logout(
    request: Request,
    response: Response,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> LogoutResponse:
    session_id = None
    if credentials and credentials.credentials:
        try:
            payload = decode_access_token(credentials.credentials, settings)
            session_id = str(payload.get("sid") or "")
        except Exception:
            session_id = None

    raw_refresh = request.cookies.get(settings.refresh_cookie_name)
    revoked = await revoke_session(
        db,
        session_id=session_id,
        raw_refresh_token=raw_refresh,
        ip_address=request.client.host if request.client else None,
    )
    response.delete_cookie(
        key=settings.refresh_cookie_name,
        path="/api/v1/auth",
        httponly=True,
        samesite=settings.cookie_samesite,
        secure=settings.cookie_secure,
    )
    return LogoutResponse(session_revoked=revoked)


@router.get("/me", response_model=AuthenticatedUserDTO)
async def get_me(
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
) -> AuthenticatedUserDTO:
    inst = (
        await db.execute(
            select(Institution).where(Institution.institution_id == actor.institution_id)
        )
    ).scalar_one()

    return AuthenticatedUserDTO(
        user_id=actor.user.user_id,
        institution_id=actor.institution_id,
        institution_code=inst.code,
        institution_name=inst.name,
        email=actor.user.email,
        full_name=actor.user.full_name,
        role=actor.role_key,
        role_display_name=actor.user.role.display_name,
        permissions=sorted(actor.permissions),
        last_login_at=ensure_utc(actor.user.last_login_at),
    )
