"""Application Integrity & Anomaly Detection ORM models (4 normalized MySQL 8 tables)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from sqlalchemy import (
    Boolean,
    Enum,
    ForeignKey,
    Index,
    Integer,
    JSON,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.mysql import BIGINT, DATETIME
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, utc_now

BigIntPK = BIGINT(unsigned=True)

INTEGRITY_OVERALL_STATUS_ENUM = Enum(
    "No Issue Detected",
    "Review Required",
    "Information Unavailable",
    name="integrity_overall_status_enum",
)

INTEGRITY_CATEGORY_ENUM = Enum(
    "Duplicate Application",
    "Duplicate Document",
    "Financial Consistency",
    "Employment & Identity Consistency",
    "Unusual Application Pattern",
    name="integrity_category_enum",
)

INTEGRITY_CLASSIFICATION_ENUM = Enum(
    "Confirmed Data Mismatch",
    "Possible Duplicate",
    "Incomplete Record",
    "Unverified Pattern",
    name="integrity_classification_enum",
)

INTEGRITY_SEVERITY_ENUM = Enum(
    "Informational",
    "Low",
    "Medium",
    "High",
    name="integrity_severity_enum",
)

INTEGRITY_FINDING_STATUS_ENUM = Enum(
    "Open",
    "Under Review",
    "Resolved",
    "False Positive",
    "Unable to Verify",
    name="integrity_finding_status_enum",
)

INTEGRITY_REVIEW_ACTION_ENUM = Enum(
    "REVIEW_COMMENT",
    "STATUS_UNDER_REVIEW",
    "RESOLVED",
    "FALSE_POSITIVE",
    "UNABLE_TO_VERIFY",
    "REOPENED",
    "MANAGER_ACKNOWLEDGED",
    name="integrity_review_action_enum",
)


class IntegrityCheck(Base):
    """Table 18: Append-only record of each integrity scan execution on a loan application."""

    __tablename__ = "integrity_checks"
    __table_args__ = (
        Index("ix_int_checks_app_completed", "application_id", "completed_at"),
        Index("ix_int_checks_inst_completed", "institution_id", "completed_at"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )

    check_id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    application_id: Mapped[int] = mapped_column(
        BigIntPK, ForeignKey("loan_applications.application_id", ondelete="RESTRICT"), nullable=False
    )
    institution_id: Mapped[int] = mapped_column(
        BigIntPK, ForeignKey("institutions.institution_id", ondelete="RESTRICT"), nullable=False
    )
    triggered_by_user_id: Mapped[Optional[int]] = mapped_column(
        BigIntPK, ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=True
    )
    triggered_by_role: Mapped[str] = mapped_column(String(32), nullable=False)
    overall_status: Mapped[str] = mapped_column(INTEGRITY_OVERALL_STATUS_ENUM, nullable=False)
    open_findings_count: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    high_count: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    medium_count: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    low_count: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    informational_count: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    rules_evaluated_count: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    unavailable_checks_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    started_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False, default=utc_now)
    completed_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False, default=utc_now)


class IntegrityFinding(Base):
    """Table 19: Reconciled structured integrity findings per application (unique by application_id + dedup_key)."""

    __tablename__ = "integrity_findings"
    __table_args__ = (
        UniqueConstraint("finding_code", name="uq_integrity_finding_code"),
        UniqueConstraint("application_id", "dedup_key", name="uq_integrity_finding_app_dedup"),
        Index("ix_int_findings_app_status", "application_id", "status"),
        Index("ix_int_findings_inst_sev_status", "institution_id", "severity", "status"),
        Index("ix_int_findings_inst_cat_det", "institution_id", "category", "detected_at"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )

    finding_id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    finding_code: Mapped[str] = mapped_column(String(32), nullable=False)
    application_id: Mapped[int] = mapped_column(
        BigIntPK, ForeignKey("loan_applications.application_id", ondelete="RESTRICT"), nullable=False
    )
    institution_id: Mapped[int] = mapped_column(
        BigIntPK, ForeignKey("institutions.institution_id", ondelete="RESTRICT"), nullable=False
    )
    last_check_id: Mapped[Optional[int]] = mapped_column(
        BigIntPK, ForeignKey("integrity_checks.check_id", ondelete="SET NULL"), nullable=True
    )
    category: Mapped[str] = mapped_column(INTEGRITY_CATEGORY_ENUM, nullable=False)
    rule_id: Mapped[str] = mapped_column(String(64), nullable=False)
    dedup_key: Mapped[str] = mapped_column(String(160), nullable=False)
    classification: Mapped[str] = mapped_column(INTEGRITY_CLASSIFICATION_ENUM, nullable=False)
    severity: Mapped[str] = mapped_column(INTEGRITY_SEVERITY_ENUM, nullable=False)
    title: Mapped[str] = mapped_column(String(180), nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(INTEGRITY_FINDING_STATUS_ENUM, nullable=False, default="Open")
    assigned_reviewer_user_id: Mapped[Optional[int]] = mapped_column(
        BigIntPK, ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=True
    )
    reviewer_comments: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    resolution_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    resolved_by_user_id: Mapped[Optional[int]] = mapped_column(
        BigIntPK, ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=True
    )
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DATETIME(fsp=6), nullable=True)
    detected_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False, default=utc_now)
    last_detected_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False, default=utc_now, onupdate=utc_now)


class IntegrityReview(Base):
    """Table 20: Immutable append-only history of finding reviews, resolutions, reopens & acknowledgements."""

    __tablename__ = "integrity_reviews"
    __table_args__ = (
        Index("ix_int_reviews_finding_created", "finding_id", "created_at"),
        Index("ix_int_reviews_app_created", "application_id", "created_at"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )

    review_id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    finding_id: Mapped[int] = mapped_column(
        BigIntPK, ForeignKey("integrity_findings.finding_id", ondelete="RESTRICT"), nullable=False
    )
    application_id: Mapped[int] = mapped_column(
        BigIntPK, ForeignKey("loan_applications.application_id", ondelete="RESTRICT"), nullable=False
    )
    action: Mapped[str] = mapped_column(INTEGRITY_REVIEW_ACTION_ENUM, nullable=False)
    previous_status: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    new_status: Mapped[str] = mapped_column(String(32), nullable=False)
    comment: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    resolution_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    actor_user_id: Mapped[int] = mapped_column(
        BigIntPK, ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False
    )
    actor_name: Mapped[str] = mapped_column(String(120), nullable=False)
    actor_role: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False, default=utc_now)


class IntegrityRuleConfig(Base):
    """Table 21: Admin-configurable deterministic rule enablement and lookback windows per institution."""

    __tablename__ = "integrity_rule_configs"
    __table_args__ = (
        UniqueConstraint("institution_id", "rule_id", name="uq_integrity_rule_inst"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )

    config_id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    institution_id: Mapped[int] = mapped_column(
        BigIntPK, ForeignKey("institutions.institution_id", ondelete="RESTRICT"), nullable=False
    )
    rule_id: Mapped[str] = mapped_column(String(64), nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    window_days: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    updated_by_user_id: Mapped[Optional[int]] = mapped_column(
        BigIntPK, ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False, default=utc_now, onupdate=utc_now)
