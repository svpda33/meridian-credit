"""Append-only Governance, ML Prediction, Decision, Notification, Audit & Snapshot ORM models (Tables 12–17)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy import (
    Boolean,
    CHAR,
    CheckConstraint,
    Enum,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.mysql import BIGINT, DATETIME, TINYINT
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, utc_now

BigIntPK = BIGINT(unsigned=True)

ML_STAGE_ENUM = Enum("stage1", "stage2", name="ml_stage_enum")
PREDICTION_ORIGIN_ENUM = Enum(
    "live_ml_api", "demo_seed_historical", name="prediction_origin_enum"
)
DECISION_OUTCOME_ENUM = Enum(
    "Approved",
    "Rejected",
    "Returned for Additional Information",
    name="decision_outcome_enum",
)
NOTIFICATION_SEVERITY_ENUM = Enum(
    "info", "warning", "action_required", name="notification_severity_enum"
)


class ModelPrediction(Base):
    """Table 12 (Append-Only): Immutable record of Stage 1 and Stage 2 ML predictions + raw inputs."""

    __tablename__ = "model_predictions"
    __table_args__ = (
        CheckConstraint("probability >= 0 AND probability <= 1", name="ck_pred_prob_range"),
        CheckConstraint("predicted_class IN (0, 1)", name="ck_pred_class_bin"),
        Index("ix_pred_app_stage_created", "application_id", "stage", "created_at"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )

    prediction_id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    application_id: Mapped[int] = mapped_column(
        BigIntPK, ForeignKey("loan_applications.application_id", ondelete="RESTRICT"), nullable=False
    )
    stage: Mapped[str] = mapped_column(ML_STAGE_ENUM, nullable=False)
    prediction_origin: Mapped[str] = mapped_column(
        PREDICTION_ORIGIN_ENUM, nullable=False, default="live_ml_api"
    )
    probability: Mapped[Decimal] = mapped_column(Numeric(6, 5), nullable=False)
    threshold: Mapped[Decimal] = mapped_column(Numeric(4, 2), nullable=False)
    predicted_class: Mapped[int] = mapped_column(TINYINT, nullable=False)
    predicted_label: Mapped[str] = mapped_column(String(80), nullable=False)
    probabilities_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    request_payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    model_note: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    ml_api_latency_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    requested_by_user_id: Mapped[Optional[int]] = mapped_column(
        BigIntPK, ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False, default=utc_now)


class ManagerDecision(Base):
    """
    Table 13 (Append-Only): Immutable Manager lending decisions + frozen application snapshot.
    Capturing `application_snapshot_json` guarantees later profile edits cannot silently rewrite
    the evidence evaluated at the time an earlier decision was recorded.
    """

    __tablename__ = "manager_decisions"
    __table_args__ = (
        CheckConstraint(
            "verification_percent BETWEEN 0 AND 100", name="ck_decision_verif_pct_range"
        ),
        Index("ix_decisions_app_decided", "application_id", "decided_at"),
        Index("ix_decisions_actor_decided", "decided_by_user_id", "decided_at"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )

    decision_id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    application_id: Mapped[int] = mapped_column(
        BigIntPK, ForeignKey("loan_applications.application_id", ondelete="RESTRICT"), nullable=False
    )
    outcome: Mapped[str] = mapped_column(DECISION_OUTCOME_ENUM, nullable=False)
    reason_code: Mapped[str] = mapped_column(String(160), nullable=False)
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    previous_status: Mapped[str] = mapped_column(String(48), nullable=False)
    new_status: Mapped[str] = mapped_column(String(48), nullable=False)
    decided_by_user_id: Mapped[int] = mapped_column(
        BigIntPK, ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False
    )
    decided_by_role: Mapped[str] = mapped_column(String(32), nullable=False)
    warnings_acknowledged: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    acknowledged_warnings_json: Mapped[Optional[list[str]]] = mapped_column(JSON, nullable=True)
    stage1_prediction_id: Mapped[Optional[int]] = mapped_column(
        BigIntPK, ForeignKey("model_predictions.prediction_id", ondelete="RESTRICT"), nullable=True
    )
    stage2_prediction_id: Mapped[Optional[int]] = mapped_column(
        BigIntPK, ForeignKey("model_predictions.prediction_id", ondelete="RESTRICT"), nullable=True
    )
    application_snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    verification_percent: Mapped[int] = mapped_column(TINYINT, nullable=False)
    decided_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False, default=utc_now)


class ApplicationStatusHistory(Base):
    """Table 14 (Append-Only): Immutable workflow & status transition timeline."""

    __tablename__ = "application_status_history"
    __table_args__ = (
        Index("ix_status_hist_app_created", "application_id", "created_at"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )

    status_history_id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    application_id: Mapped[int] = mapped_column(
        BigIntPK, ForeignKey("loan_applications.application_id", ondelete="RESTRICT"), nullable=False
    )
    previous_status: Mapped[Optional[str]] = mapped_column(String(48), nullable=True)
    new_status: Mapped[str] = mapped_column(String(48), nullable=False)
    changed_by_user_id: Mapped[Optional[int]] = mapped_column(
        BigIntPK, ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=True
    )
    changed_by_actor: Mapped[str] = mapped_column(String(120), nullable=False)
    changed_by_role: Mapped[str] = mapped_column(String(32), nullable=False)
    change_action: Mapped[str] = mapped_column(String(80), nullable=False)
    change_reason: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False, default=utc_now)


class Notification(Base):
    """Table 15: Per-user operational notifications."""

    __tablename__ = "notifications"
    __table_args__ = (
        Index("ix_notif_user_read_created", "recipient_user_id", "is_read", "created_at"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )

    notification_id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    institution_id: Mapped[int] = mapped_column(
        BigIntPK, ForeignKey("institutions.institution_id", ondelete="RESTRICT"), nullable=False
    )
    recipient_user_id: Mapped[int] = mapped_column(
        BigIntPK, ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False
    )
    application_id: Mapped[Optional[int]] = mapped_column(
        BigIntPK, ForeignKey("loan_applications.application_id", ondelete="RESTRICT"), nullable=True
    )
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    body: Mapped[str] = mapped_column(String(500), nullable=False)
    severity: Mapped[str] = mapped_column(
        NOTIFICATION_SEVERITY_ENUM, nullable=False, default="info"
    )
    is_read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    read_at: Mapped[Optional[datetime]] = mapped_column(DATETIME(fsp=6), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False, default=utc_now)


class AuditLog(Base):
    """Table 16 (Append-Only): Institution-scoped security and governance audit ledger."""

    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_inst_created", "institution_id", "created_at"),
        Index("ix_audit_entity_created", "entity_type", "entity_id", "created_at"),
        Index("ix_audit_actor_created", "actor_user_id", "created_at"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )

    audit_id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    institution_id: Mapped[Optional[int]] = mapped_column(
        BigIntPK, ForeignKey("institutions.institution_id", ondelete="RESTRICT"), nullable=True
    )
    actor_user_id: Mapped[Optional[int]] = mapped_column(
        BigIntPK, ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=True
    )
    actor_email: Mapped[Optional[str]] = mapped_column(String(191), nullable=True)
    actor_role: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(48), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(64), nullable=False)
    request_id: Mapped[Optional[str]] = mapped_column(CHAR(36), nullable=True)
    ip_address: Mapped[Optional[str]] = mapped_column(String(45), nullable=True)
    previous_state_json: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    new_state_json: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    summary: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False, default=utc_now)


class OverviewPortfolioSnapshot(Base):
    """Table 17: Isolated storage for the separate 148-record Overview illustrative dataset."""

    __tablename__ = "overview_portfolio_snapshots"
    __table_args__ = (
        UniqueConstraint("institution_id", "snapshot_key", name="uq_overview_snapshot_key"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )

    snapshot_id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    institution_id: Mapped[int] = mapped_column(
        BigIntPK, ForeignKey("institutions.institution_id", ondelete="RESTRICT"), nullable=False
    )
    snapshot_key: Mapped[str] = mapped_column(String(64), nullable=False)
    snapshot_label: Mapped[str] = mapped_column(String(120), nullable=False)
    record_count: Mapped[int] = mapped_column(Integer, nullable=False)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    is_illustrative: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False, default=utc_now)
