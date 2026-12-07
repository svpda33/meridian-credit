"""Identity, Institution, Role, Permission, User, and Revocable Session ORM models (Tables 1–6)."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import (
    Boolean,
    CHAR,
    Computed,
    Enum,
    ForeignKey,
    Index,
    SmallInteger,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.mysql import BIGINT, DATETIME, TINYINT
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base, utc_now

BigIntPK = BIGINT(unsigned=True)

INSTITUTION_STATUS_ENUM = Enum("Active", "Suspended", name="institution_status_enum")
ROLE_KEY_ENUM = Enum(
    "admin", "manager", "loan_officer", "auditor", "applicant", name="role_key_enum"
)


class Institution(Base):
    """Table 1: Multi-institution organizational boundary."""

    __tablename__ = "institutions"
    __table_args__ = (
        UniqueConstraint("code", "active_marker", name="uq_institutions_code_active"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )

    institution_id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    status: Mapped[str] = mapped_column(INSTITUTION_STATUS_ENUM, nullable=False, default="Active")
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DATETIME(fsp=6), nullable=False, default=utc_now, onupdate=utc_now
    )
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DATETIME(fsp=6), nullable=True)
    active_marker: Mapped[Optional[int]] = mapped_column(
        TINYINT, Computed("IF(deleted_at IS NULL, 1, NULL)", persisted=True), nullable=True
    )

    users: Mapped[list["User"]] = relationship(back_populates="institution")


class Role(Base):
    """Table 2: Canonical RBAC role registry."""

    __tablename__ = "roles"
    __table_args__ = (
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )

    role_id: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=True)
    role_key: Mapped[str] = mapped_column(ROLE_KEY_ENUM, unique=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False, default=utc_now)

    permissions: Mapped[list["RolePermission"]] = relationship(back_populates="role")


class Permission(Base):
    """Table 3: Fine-grained capability permission keys."""

    __tablename__ = "permissions"
    __table_args__ = (
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )

    permission_id: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=True)
    perm_key: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    description: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False, default=utc_now)


class RolePermission(Base):
    """Table 4: Role-to-permission join table."""

    __tablename__ = "role_permissions"
    __table_args__ = (
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )

    role_id: Mapped[int] = mapped_column(
        SmallInteger, ForeignKey("roles.role_id", ondelete="CASCADE"), primary_key=True
    )
    permission_id: Mapped[int] = mapped_column(
        SmallInteger, ForeignKey("permissions.permission_id", ondelete="CASCADE"), primary_key=True
    )

    role: Mapped["Role"] = relationship(back_populates="permissions")
    permission: Mapped["Permission"] = relationship()


class User(Base):
    """Table 5: Authenticated employee & applicant user accounts."""

    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("email", "active_marker", name="uq_users_email_active"),
        Index("ix_users_inst_role_active", "institution_id", "role_id", "is_active"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )

    user_id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    institution_id: Mapped[int] = mapped_column(
        BigIntPK, ForeignKey("institutions.institution_id", ondelete="RESTRICT"), nullable=False
    )
    role_id: Mapped[int] = mapped_column(
        SmallInteger, ForeignKey("roles.role_id", ondelete="RESTRICT"), nullable=False
    )
    email: Mapped[str] = mapped_column(String(191), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    failed_login_attempts: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0
    )
    locked_until: Mapped[Optional[datetime]] = mapped_column(DATETIME(fsp=6), nullable=True)
    last_login_at: Mapped[Optional[datetime]] = mapped_column(DATETIME(fsp=6), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DATETIME(fsp=6), nullable=False, default=utc_now, onupdate=utc_now
    )
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DATETIME(fsp=6), nullable=True)
    active_marker: Mapped[Optional[int]] = mapped_column(
        TINYINT, Computed("IF(deleted_at IS NULL, 1, NULL)", persisted=True), nullable=True
    )

    institution: Mapped["Institution"] = relationship(back_populates="users")
    role: Mapped["Role"] = relationship(lazy="selectin")
    sessions: Mapped[list["UserSession"]] = relationship(back_populates="user")


class UserSession(Base):
    """Table 6: Revocable refresh-token session registry for JWT rotation & logout."""

    __tablename__ = "user_sessions"
    __table_args__ = (
        Index("ix_user_sessions_user_exp", "user_id", "expires_at"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )

    session_id: Mapped[str] = mapped_column(CHAR(36), primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigIntPK, ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False
    )
    refresh_token_hash: Mapped[str] = mapped_column(CHAR(64), unique=True, nullable=False)
    user_agent: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    ip_address: Mapped[Optional[str]] = mapped_column(String(45), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(DATETIME(fsp=6), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False, default=utc_now)

    user: Mapped["User"] = relationship(back_populates="sessions")
