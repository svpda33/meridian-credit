"""Pydantic v2 authentication and identity response schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class StrictSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LoginRequest(StrictSchema):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class DemoStakeholderEntryRequest(StrictSchema):
    role_key: Literal["admin", "loan_officer", "manager"]


class DemoStakeholderDTO(BaseModel):
    role_key: Literal["admin", "loan_officer", "manager"]
    role_label: str
    email: str
    full_name: str


class DemoStakeholdersResponse(BaseModel):
    enabled: bool
    stakeholders: list[DemoStakeholderDTO]


class AuthenticatedUserDTO(BaseModel):
    user_id: int
    institution_id: int
    institution_code: str
    institution_name: str
    email: str
    full_name: str
    role: str
    role_display_name: str
    permissions: list[str]
    last_login_at: Optional[datetime] = None


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in_seconds: int
    user: AuthenticatedUserDTO


class LogoutResponse(BaseModel):
    status: str = "logged_out"
    session_revoked: bool
