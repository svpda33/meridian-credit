"""Strict Pydantic v2 DTOs for Phase 5.4–5.5 Applications, Documents, ML, Decisions, Reports & Audit."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


class StrictDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")


WORKFLOW_STATUS_LITERAL = Literal[
    "Submitted",
    "Under Review",
    "Verification Pending",
    "Ready for Decision Review",
    "Escalated for Manager Review",
]

NOTE_TYPE_LITERAL = Literal[
    "Internal Note",
    "Officer Recommendation",
    "Supervisory Note",
]

DOC_STATUS_LITERAL = Literal["Verified", "Pending", "Missing"]

DECISION_OUTCOME_LITERAL = Literal[
    "Approved",
    "Rejected",
    "Returned for Additional Information",
]


class CreateUserRequest(StrictDTO):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=120)
    password: str = Field(min_length=12, max_length=128)
    role_key: Literal["admin", "manager", "loan_officer"]


class UpdateUserRequest(StrictDTO):
    role_key: Optional[Literal["admin", "manager", "loan_officer"]] = None
    is_active: Optional[bool] = None
    full_name: Optional[str] = Field(default=None, min_length=2, max_length=120)


class CreateApplicationRequest(StrictDTO):
    applicant_name: str = Field(min_length=2, max_length=120)
    applicant_dob: Optional[date] = None
    applicant_email: EmailStr
    applicant_phone: Optional[str] = Field(default=None, max_length=32)
    residential_address: Optional[str] = Field(default=None, max_length=255)
    state_code: str = Field(pattern=r"^[A-Z]{2}$")
    loan_type: str = Field(min_length=2, max_length=80)
    requested_amount: Decimal = Field(gt=0)
    tenure_months: Literal[36, 60]
    purpose: str = Field(min_length=5, max_length=1000)

    occupation: Optional[str] = Field(default=None, max_length=120)
    employer: Optional[str] = Field(default=None, max_length=160)
    employment_status: Optional[str] = Field(default=None, max_length=48)
    employment_length: Optional[str] = Field(default=None, max_length=32)
    annual_income: Decimal = Field(gt=0)
    monthly_income: Optional[Decimal] = Field(default=None, ge=0)
    monthly_expenses: Optional[Decimal] = Field(default=None, ge=0)
    existing_obligations: Optional[Decimal] = Field(default=None, ge=0)
    dti_percent: Optional[Decimal] = Field(default=None, ge=0)
    fico_range_low: Optional[int] = Field(default=None, ge=300, le=850)
    credit_age_years: Optional[Decimal] = Field(default=None, ge=0)
    open_accounts: Optional[int] = Field(default=None, ge=0)
    total_accounts: Optional[int] = Field(default=None, ge=0)
    revolving_balance: Optional[Decimal] = Field(default=None, ge=0)
    revolving_util: Optional[Decimal] = Field(default=None, ge=0)
    delinq_2yrs: int = Field(default=0, ge=0)
    inq_last_6mths: int = Field(default=0, ge=0)
    home_ownership: str = Field(default="RENT", min_length=1, max_length=32)
    income_verification_status: Literal["Verified", "Source Verified", "Not Verified"] = "Not Verified"

    # Optional Stage 2 loan terms (never fabricated if omitted)
    int_rate: Optional[Decimal] = Field(default=None, gt=0)
    installment: Optional[Decimal] = Field(default=None, gt=0)
    pub_rec: Optional[int] = Field(default=None, ge=0)
    mort_acc: Optional[int] = Field(default=None, ge=0)
    total_rev_hi_lim: Optional[Decimal] = Field(default=None, ge=0)
    application_type: Optional[Literal["Individual"]] = None
    sub_grade: Optional[str] = Field(default=None, max_length=8)
    intake_source: Optional[Literal["manual", "excel_upload"]] = "manual"
    intake_filename: Optional[str] = Field(default=None, max_length=255)

    @field_validator("sub_grade", mode="before")
    @classmethod
    def _normalize_create_subgrade(cls, v: Any) -> Any:
        if isinstance(v, str):
            cleaned = v.strip().upper()
            return cleaned or None
        return v

    @field_validator("application_type", mode="before")
    @classmethod
    def _normalize_create_app_type(cls, v: Any) -> Any:
        if isinstance(v, str):
            cleaned = v.strip()
            return cleaned or None
        return v


class AssignOfficerRequest(StrictDTO):
    assigned_officer_id: Optional[int] = None
    expected_version: Optional[int] = Field(default=None, ge=1)


class UpdateWorkflowStatusRequest(StrictDTO):
    status: WORKFLOW_STATUS_LITERAL
    expected_version: Optional[int] = Field(default=None, ge=1)


class AddNoteRequest(StrictDTO):
    note_type: NOTE_TYPE_LITERAL = "Internal Note"
    note_text: str = Field(min_length=4, max_length=4000)

    @field_validator("note_text")
    @classmethod
    def strip_non_empty(cls, v: str) -> str:
        cleaned = v.strip()
        if len(cleaned) < 4:
            raise ValueError("Note text must be at least 4 characters.")
        return cleaned


class VerifyDocumentRequest(StrictDTO):
    verification_status: DOC_STATUS_LITERAL


class UpdateFinancialProfileRequest(StrictDTO):
    employment_status: Optional[str] = Field(default=None, max_length=48)
    employment_length: Optional[str] = Field(default=None, max_length=32)
    home_ownership: Optional[str] = Field(default=None, min_length=1, max_length=32)
    annual_income: Optional[Decimal] = Field(default=None, gt=0)
    monthly_income: Optional[Decimal] = Field(default=None, ge=0)
    monthly_expenses: Optional[Decimal] = Field(default=None, ge=0)
    existing_obligations: Optional[Decimal] = Field(default=None, ge=0)
    dti_percent: Optional[Decimal] = Field(default=None, ge=0)
    fico_range_low: Optional[int] = Field(default=None, ge=300, le=850)
    credit_age_years: Optional[Decimal] = Field(default=None, ge=0)
    open_accounts: Optional[int] = Field(default=None, ge=0)
    total_accounts: Optional[int] = Field(default=None, ge=0)
    revolving_balance: Optional[Decimal] = Field(default=None, ge=0)
    revolving_util: Optional[Decimal] = Field(default=None, ge=0)
    delinq_2yrs: Optional[int] = Field(default=None, ge=0)
    inq_last_6mths: Optional[int] = Field(default=None, ge=0)
    income_verification_status: Optional[
        Literal["Verified", "Source Verified", "Not Verified"]
    ] = None
    int_rate: Optional[Decimal] = Field(default=None, gt=0)
    installment: Optional[Decimal] = Field(default=None, gt=0)
    pub_rec: Optional[int] = Field(default=None, ge=0)
    mort_acc: Optional[int] = Field(default=None, ge=0)
    total_rev_hi_lim: Optional[Decimal] = Field(default=None, ge=0)
    application_type: Optional[Literal["Individual"]] = None
    sub_grade: Optional[str] = Field(default=None, max_length=8)

    @field_validator("sub_grade", mode="before")
    @classmethod
    def _normalize_update_subgrade(cls, v: Any) -> Any:
        if isinstance(v, str):
            cleaned = v.strip().upper()
            return cleaned or None
        return v

    @field_validator("application_type", mode="before")
    @classmethod
    def _normalize_update_app_type(cls, v: Any) -> Any:
        if isinstance(v, str):
            cleaned = v.strip()
            return cleaned or None
        return v
    expected_version: Optional[int] = Field(default=None, ge=1)


class UpdateInstitutionRequest(StrictDTO):
    name: Optional[str] = Field(default=None, min_length=2, max_length=160)
    status: Optional[Literal["Active", "Suspended"]] = None


class Stage1PredictionRunRequest(StrictDTO):
    persist: bool = True


class Stage1SimulationRequest(StrictDTO):
    loan_amount: Optional[float] = Field(default=None, gt=0)
    dti_percent: Optional[float] = Field(default=None, ge=0, le=999)
    employment_length: Optional[str] = Field(default=None, min_length=1, max_length=32)
    state: Optional[str] = Field(default=None, pattern=r"^[A-Z]{2}$")


class Stage2SimulationRequest(StrictDTO):
    loan_amnt: Optional[float] = Field(default=None, gt=0)
    int_rate: Optional[float] = Field(default=None, gt=0, le=100)
    annual_inc: Optional[float] = Field(default=None, gt=0)
    dti: Optional[float] = Field(default=None, ge=0, le=999)
    fico_range_low: Optional[float] = Field(default=None, ge=300, le=850)
    revol_bal: Optional[float] = Field(default=None, ge=0)
    revol_util: Optional[float] = Field(default=None, ge=0, le=999)
    delinq_2yrs: Optional[int] = Field(default=None, ge=0)
    inq_last_6mths: Optional[int] = Field(default=None, ge=0)
    open_acc: Optional[int] = Field(default=None, ge=0)
    pub_rec: Optional[int] = Field(default=None, ge=0)
    total_acc: Optional[int] = Field(default=None, ge=0)
    installment: Optional[float] = Field(default=None, gt=0)
    mort_acc: Optional[int] = Field(default=None, ge=0)
    total_rev_hi_lim: Optional[float] = Field(default=None, ge=0)
    term: Optional[Literal["36 months", "60 months"]] = None
    emp_length: Optional[str] = Field(default=None, min_length=1, max_length=32)
    home_ownership: Optional[str] = Field(default=None, min_length=1, max_length=32)
    verification_status: Optional[str] = Field(default=None, min_length=1, max_length=32)
    application_type: Optional[str] = Field(default=None, min_length=1, max_length=32)
    sub_grade: Optional[str] = Field(default=None, min_length=1, max_length=8)

    @field_validator("sub_grade", mode="before")
    @classmethod
    def _normalize_sim_subgrade(cls, v: Any) -> Any:
        if isinstance(v, str):
            return v.strip().upper()
        return v

    @field_validator("application_type", mode="before")
    @classmethod
    def _normalize_sim_app_type(cls, v: Any) -> Any:
        if isinstance(v, str):
            return v.strip()
        return v


class Stage2PredictionRunRequest(StrictDTO):
    persist: bool = True
    # Optional explicit verified loan terms if profile does not yet hold all 24 Stage 2 fields
    int_rate: Optional[float] = Field(default=None, gt=0)
    installment: Optional[float] = Field(default=None, gt=0)
    pub_rec: Optional[int] = Field(default=None, ge=0)
    mort_acc: Optional[int] = Field(default=None, ge=0)
    total_rev_hi_lim: Optional[float] = Field(default=None, ge=0)
    application_type: Optional[str] = Field(default=None, min_length=1, max_length=32)
    sub_grade: Optional[str] = Field(default=None, min_length=1, max_length=8)

    @field_validator("sub_grade", mode="before")
    @classmethod
    def _normalize_run_subgrade(cls, v: Any) -> Any:
        if isinstance(v, str):
            return v.strip().upper()
        return v


class DecisionSubmitRequest(StrictDTO):
    outcome: DECISION_OUTCOME_LITERAL
    reason_code: str = Field(min_length=3, max_length=160)
    rationale: str = Field(min_length=15, max_length=4000)
    confirmed: bool
    warnings_acknowledged: bool = False
    expected_version: Optional[int] = Field(default=None, ge=1)

    @field_validator("rationale")
    @classmethod
    def check_rationale_length(cls, v: str) -> str:
        cleaned = v.strip()
        if len(cleaned) < 15:
            raise ValueError("Mandatory written rationale must be at least 15 characters.")
        return cleaned


class MarkNotificationReadResponse(BaseModel):
    notification_id: int
    is_read: bool
    read_at: Optional[datetime] = None


class StandardApiMessage(BaseModel):
    ok: bool = True
    message: str
    data: Optional[dict[str, Any]] = None
