"""Core Loan Application, Financial Profile, Documents, Assignments, and Notes ORM models (Tables 7–11)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import (
    Boolean,
    CHAR,
    CheckConstraint,
    Computed,
    Date,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.mysql import BIGINT, DATETIME, LONGBLOB, TINYINT
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base, utc_now

BigIntPK = BIGINT(unsigned=True)

APPLICATION_STATUS_ENUM = Enum(
    "Submitted",
    "Under Review",
    "Verification Pending",
    "Ready for Decision Review",
    "Escalated for Manager Review",
    "Approved",
    "Rejected",
    name="application_status_enum",
)

DATA_ORIGIN_ENUM = Enum("live", "demo_seed_stage2", name="application_origin_enum")

INCOME_VERIFICATION_ENUM = Enum(
    "Verified", "Source Verified", "Not Verified", name="income_verification_enum"
)

DOC_VERIFICATION_ENUM = Enum(
    "Verified", "Pending", "Missing", name="doc_verification_enum"
)

NOTE_TYPE_ENUM = Enum(
    "Internal Note",
    "Officer Recommendation",
    "Supervisory Note",
    name="internal_note_type_enum",
)


class LoanApplication(Base):
    """Table 7: Central loan application workflow entity with optimistic locking & soft deletion."""

    __tablename__ = "loan_applications"
    __table_args__ = (
        UniqueConstraint("application_code", "active_marker", name="uq_loan_apps_code_active"),
        CheckConstraint("requested_amount > 0", name="ck_loan_apps_amount_pos"),
        CheckConstraint("tenure_months IN (36, 60)", name="ck_loan_apps_tenure"),
        CheckConstraint("version >= 1", name="ck_loan_apps_version_pos"),
        Index("ix_loan_apps_inst_status_sub", "institution_id", "status", "submitted_at"),
        Index("ix_loan_apps_inst_officer_status", "institution_id", "assigned_officer_id", "status"),
        Index("ix_loan_apps_applicant_sub", "applicant_user_id", "submitted_at"),
        Index("ix_loan_apps_type_state", "loan_type", "state_code"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )

    application_id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    application_code: Mapped[str] = mapped_column(String(32), nullable=False)
    institution_id: Mapped[int] = mapped_column(
        BigIntPK, ForeignKey("institutions.institution_id", ondelete="RESTRICT"), nullable=False
    )
    created_by_user_id: Mapped[Optional[int]] = mapped_column(
        BigIntPK, ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=True
    )
    applicant_user_id: Mapped[Optional[int]] = mapped_column(
        BigIntPK, ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=True
    )
    assigned_officer_id: Mapped[Optional[int]] = mapped_column(
        BigIntPK, ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=True
    )

    applicant_name: Mapped[str] = mapped_column(String(120), nullable=False)
    applicant_dob: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    applicant_email: Mapped[str] = mapped_column(String(191), nullable=False)
    applicant_phone: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    residential_address: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    state_code: Mapped[str] = mapped_column(CHAR(2), nullable=False)
    loan_type: Mapped[str] = mapped_column(String(80), nullable=False)
    requested_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    tenure_months: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        APPLICATION_STATUS_ENUM, nullable=False, default="Submitted"
    )
    data_origin: Mapped[str] = mapped_column(
        DATA_ORIGIN_ENUM, nullable=False, default="live"
    )
    submitted_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False, default=utc_now)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DATETIME(fsp=6), nullable=False, default=utc_now, onupdate=utc_now
    )
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DATETIME(fsp=6), nullable=True)
    active_marker: Mapped[Optional[int]] = mapped_column(
        TINYINT, Computed("IF(deleted_at IS NULL, 1, NULL)", persisted=True), nullable=True
    )

    financial_profile: Mapped[Optional["ApplicantFinancialProfile"]] = relationship(
        back_populates="application", uselist=False
    )
    documents: Mapped[list["ApplicationDocument"]] = relationship(back_populates="application")
    notes: Mapped[list["InternalNote"]] = relationship(back_populates="application")


class ApplicantFinancialProfile(Base):
    """Table 8: Normalized 1:1 applicant financial standing & ML-compatible input fields."""

    __tablename__ = "applicant_financial_profiles"
    __table_args__ = (
        CheckConstraint("annual_income > 0", name="ck_fin_annual_income_pos"),
        CheckConstraint("monthly_income >= 0", name="ck_fin_monthly_income_nn"),
        CheckConstraint("dti_percent IS NULL OR dti_percent >= 0", name="ck_fin_dti_nn"),
        CheckConstraint(
            "fico_range_low IS NULL OR (fico_range_low BETWEEN 300 AND 850)",
            name="ck_fin_fico_bounds",
        ),
        CheckConstraint(
            "credit_age_years IS NULL OR credit_age_years >= 0", name="ck_fin_credit_age_nn"
        ),
        CheckConstraint(
            "revolving_util IS NULL OR revolving_util >= 0", name="ck_fin_revol_util_nn"
        ),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )

    profile_id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    application_id: Mapped[int] = mapped_column(
        BigIntPK,
        ForeignKey("loan_applications.application_id", ondelete="RESTRICT"),
        unique=True,
        nullable=False,
    )
    occupation: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    employer: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    employment_status: Mapped[Optional[str]] = mapped_column(String(48), nullable=True)
    employment_length: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    annual_income: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    monthly_income: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    monthly_expenses: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2), nullable=True)
    existing_obligations: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2), nullable=True)
    dti_percent: Mapped[Optional[Decimal]] = mapped_column(Numeric(5, 2), nullable=True)
    fico_range_low: Mapped[Optional[int]] = mapped_column(SmallInteger, nullable=True)
    credit_age_years: Mapped[Optional[Decimal]] = mapped_column(Numeric(5, 2), nullable=True)
    open_accounts: Mapped[Optional[int]] = mapped_column(SmallInteger, nullable=True)
    total_accounts: Mapped[Optional[int]] = mapped_column(SmallInteger, nullable=True)
    revolving_balance: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2), nullable=True)
    revolving_util: Mapped[Optional[Decimal]] = mapped_column(Numeric(5, 2), nullable=True)
    delinq_2yrs: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    inq_last_6mths: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    home_ownership: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    income_verification_status: Mapped[str] = mapped_column(
        INCOME_VERIFICATION_ENUM, nullable=False, default="Not Verified"
    )

    # Nullable additional Stage 2 ML API terms (never fabricated when absent on demo records)
    int_rate: Mapped[Optional[Decimal]] = mapped_column(Numeric(5, 2), nullable=True)
    installment: Mapped[Optional[Decimal]] = mapped_column(Numeric(10, 2), nullable=True)
    pub_rec: Mapped[Optional[int]] = mapped_column(SmallInteger, nullable=True)
    mort_acc: Mapped[Optional[int]] = mapped_column(SmallInteger, nullable=True)
    total_rev_hi_lim: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2), nullable=True)
    application_type: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    sub_grade: Mapped[Optional[str]] = mapped_column(String(8), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DATETIME(fsp=6), nullable=False, default=utc_now, onupdate=utc_now
    )

    application: Mapped["LoanApplication"] = relationship(back_populates="financial_profile")


class ApplicationDocument(Base):
    """
    Table 9: Required/optional verification checklist + file metadata.
    Uses generated column `active_marker` (1 when active, NULL when soft-deleted) so MySQL 8
    enforces true uniqueness among active documents without failing on NULL `deleted_at`.
    """

    __tablename__ = "application_documents"
    __table_args__ = (
        UniqueConstraint(
            "application_id",
            "document_name",
            "active_marker",
            name="uq_app_documents_name_active",
        ),
        Index("ix_app_docs_app_status", "application_id", "verification_status"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )

    document_id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    application_id: Mapped[int] = mapped_column(
        BigIntPK, ForeignKey("loan_applications.application_id", ondelete="RESTRICT"), nullable=False
    )
    document_name: Mapped[str] = mapped_column(String(120), nullable=False)
    is_required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    verification_status: Mapped[str] = mapped_column(
        DOC_VERIFICATION_ENUM, nullable=False, default="Pending"
    )
    storage_key: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    original_filename: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    mime_type: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    file_size_bytes: Mapped[Optional[int]] = mapped_column(BIGINT(unsigned=True), nullable=True)
    sha256_checksum: Mapped[Optional[str]] = mapped_column(CHAR(64), nullable=True)
    uploaded_by_user_id: Mapped[Optional[int]] = mapped_column(
        BigIntPK, ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=True
    )
    verified_by_user_id: Mapped[Optional[int]] = mapped_column(
        BigIntPK, ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=True
    )
    verified_by_label: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    verified_at: Mapped[Optional[datetime]] = mapped_column(DATETIME(fsp=6), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DATETIME(fsp=6), nullable=False, default=utc_now, onupdate=utc_now
    )
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DATETIME(fsp=6), nullable=True)
    active_marker: Mapped[Optional[int]] = mapped_column(
        TINYINT, Computed("IF(deleted_at IS NULL, 1, NULL)", persisted=True), nullable=True
    )

    application: Mapped["LoanApplication"] = relationship(back_populates="documents")
    blob: Mapped[Optional["ApplicationDocumentBlob"]] = relationship(
        back_populates="document",
        uselist=False,
        cascade="all, delete-orphan",
    )


class ApplicationDocumentBlob(Base):
    """
    Table 22: Persistent binary document storage in MySQL LONGBLOB for ephemeral-disk
    deployments (Render Free). Kept separate from `application_documents` so metadata
    queries never load multi-megabyte binary payloads.
    """

    __tablename__ = "application_document_blobs"
    __table_args__ = (
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )

    document_id: Mapped[int] = mapped_column(
        BigIntPK,
        ForeignKey("application_documents.document_id", ondelete="CASCADE"),
        primary_key=True,
    )
    content_bytes: Mapped[bytes] = mapped_column(LONGBLOB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DATETIME(fsp=6), nullable=False, default=utc_now, onupdate=utc_now
    )

    document: Mapped["ApplicationDocument"] = relationship(back_populates="blob")


class ApplicationAssignment(Base):
    """Table 10 (Append-Only): Immutable ledger of officer assignment and reassignment events."""

    __tablename__ = "application_assignments"
    __table_args__ = (
        Index("ix_app_assign_app_created", "application_id", "created_at"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )

    assignment_id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    application_id: Mapped[int] = mapped_column(
        BigIntPK, ForeignKey("loan_applications.application_id", ondelete="RESTRICT"), nullable=False
    )
    previous_officer_id: Mapped[Optional[int]] = mapped_column(
        BigIntPK, ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=True
    )
    assigned_officer_id: Mapped[Optional[int]] = mapped_column(
        BigIntPK, ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=True
    )
    assigned_by_user_id: Mapped[Optional[int]] = mapped_column(
        BigIntPK, ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=True
    )
    assigned_by_label: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False, default=utc_now)


class InternalNote(Base):
    """Table 11: Underwriting internal notes, officer recommendations, and supervisory notes."""

    __tablename__ = "internal_notes"
    __table_args__ = (
        Index("ix_notes_app_created", "application_id", "created_at"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )

    note_id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    application_id: Mapped[int] = mapped_column(
        BigIntPK, ForeignKey("loan_applications.application_id", ondelete="RESTRICT"), nullable=False
    )
    author_user_id: Mapped[Optional[int]] = mapped_column(
        BigIntPK, ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=True
    )
    author_name: Mapped[str] = mapped_column(String(120), nullable=False)
    author_role: Mapped[str] = mapped_column(String(32), nullable=False)
    note_type: Mapped[str] = mapped_column(NOTE_TYPE_ENUM, nullable=False)
    note_text: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DATETIME(fsp=6), nullable=False, default=utc_now, onupdate=utc_now
    )
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DATETIME(fsp=6), nullable=True)

    application: Mapped["LoanApplication"] = relationship(back_populates="notes")
