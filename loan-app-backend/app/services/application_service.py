"""Application CRUD, filtering, serialization, workflow transitions, assignments, and notes."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import ensure_utc, utc_now
from app.core.rbac import (
    AuthenticatedActor,
    assert_application_read_access,
    assert_application_write_access,
)
from app.models.applications import (
    ApplicantFinancialProfile,
    ApplicationAssignment,
    ApplicationDocument,
    InternalNote,
    LoanApplication,
)
from app.models.governance import (
    ApplicationStatusHistory,
    AuditLog,
    ManagerDecision,
    ModelPrediction,
    Notification,
)
from app.models.identity import Role, User
from app.schemas.domain import (
    AddNoteRequest,
    AssignOfficerRequest,
    CreateApplicationRequest,
    UpdateFinancialProfileRequest,
    UpdateWorkflowStatusRequest,
)

ROLE_LABEL_MAP = {
    "admin": "Admin",
    "manager": "Manager",
    "loan_officer": "Loan Officer",
}


def _fmt_ui_timestamp(dt: datetime | None) -> str:
    if dt is None:
        return ""
    utc_dt = ensure_utc(dt)
    assert utc_dt is not None
    return utc_dt.strftime("%d %b %Y, %H:%M")


async def _load_user_names(db: AsyncSession, user_ids: set[int]) -> dict[int, str]:
    if not user_ids:
        return {}
    stmt = select(User.user_id, User.full_name).where(User.user_id.in_(user_ids))
    return {uid: name for uid, name in (await db.execute(stmt)).all()}


async def serialize_applications(
    db: AsyncSession,
    apps: list[LoanApplication],
    *,
    include_internal_notes: bool = True,
) -> list[dict[str, Any]]:
    """Serialize ORM LoanApplication graphs into Stage 2/3/4 compatible JSON DTOs."""
    if not apps:
        return []

    app_ids = [a.application_id for a in apps]

    profiles = {
        p.application_id: p
        for p in (
            await db.execute(
                select(ApplicantFinancialProfile).where(
                    ApplicantFinancialProfile.application_id.in_(app_ids)
                )
            )
        )
        .scalars()
        .all()
    }

    docs_by_app: dict[int, list[ApplicationDocument]] = {aid: [] for aid in app_ids}
    for doc in (
        (
            await db.execute(
                select(ApplicationDocument)
                .where(
                    ApplicationDocument.application_id.in_(app_ids),
                    ApplicationDocument.deleted_at.is_(None),
                )
                .order_by(ApplicationDocument.document_id.asc())
            )
        )
        .scalars()
        .all()
    ):
        docs_by_app[doc.application_id].append(doc)

    notes_by_app: dict[int, list[InternalNote]] = {aid: [] for aid in app_ids}
    if include_internal_notes:
        for note in (
            (
                await db.execute(
                    select(InternalNote)
                    .where(
                        InternalNote.application_id.in_(app_ids),
                        InternalNote.deleted_at.is_(None),
                    )
                    .order_by(desc(InternalNote.created_at), desc(InternalNote.note_id))
                )
            )
            .scalars()
            .all()
        ):
            notes_by_app[note.application_id].append(note)

    preds_by_app: dict[int, list[ModelPrediction]] = {aid: [] for aid in app_ids}
    for pred in (
        (
            await db.execute(
                select(ModelPrediction)
                .where(ModelPrediction.application_id.in_(app_ids))
                .order_by(desc(ModelPrediction.created_at), desc(ModelPrediction.prediction_id))
            )
        )
        .scalars()
        .all()
    ):
        preds_by_app[pred.application_id].append(pred)

    decs_by_app: dict[int, list[ManagerDecision]] = {aid: [] for aid in app_ids}
    dec_user_ids: set[int] = set()
    for dec in (
        (
            await db.execute(
                select(ManagerDecision)
                .where(ManagerDecision.application_id.in_(app_ids))
                .order_by(desc(ManagerDecision.decided_at), desc(ManagerDecision.decision_id))
            )
        )
        .scalars()
        .all()
    ):
        decs_by_app[dec.application_id].append(dec)
        dec_user_ids.add(dec.decided_by_user_id)

    hist_by_app: dict[int, list[ApplicationStatusHistory]] = {aid: [] for aid in app_ids}
    for ev in (
        (
            await db.execute(
                select(ApplicationStatusHistory)
                .where(ApplicationStatusHistory.application_id.in_(app_ids))
                .order_by(
                    desc(ApplicationStatusHistory.created_at),
                    desc(ApplicationStatusHistory.status_history_id),
                )
            )
        )
        .scalars()
        .all()
    ):
        hist_by_app[ev.application_id].append(ev)

    officer_ids = {a.assigned_officer_id for a in apps if a.assigned_officer_id is not None}
    user_names = await _load_user_names(db, officer_ids | dec_user_ids)

    serialized: list[dict[str, Any]] = []
    for app in apps:
        prof = profiles.get(app.application_id)
        preds = preds_by_app.get(app.application_id, [])
        latest_s1 = next((p for p in preds if p.stage == "stage1"), None)
        latest_s2 = next((p for p in preds if p.stage == "stage2"), None)
        sub_utc = ensure_utc(app.submitted_at)
        assert sub_utc is not None

        serialized.append(
            {
                "id": app.application_code,
                "applicationDbId": app.application_id,
                "version": app.version,
                "applicantName": app.applicant_name,
                "email": app.applicant_email,
                "phone": app.applicant_phone or "",
                "state": app.state_code,
                "loanType": app.loan_type,
                "requestedAmount": float(app.requested_amount),
                "tenure": f"{app.tenure_months} months",
                "tenureMonths": app.tenure_months,
                "purpose": app.purpose,
                "submissionDate": sub_utc.date().isoformat(),
                "submittedAt": sub_utc.isoformat(),
                "assignedOfficer": (
                    user_names.get(app.assigned_officer_id, "Assigned Officer")
                    if app.assigned_officer_id
                    else "Unassigned"
                ),
                "assignedOfficerId": app.assigned_officer_id,
                "status": app.status,
                "dataOrigin": app.data_origin,
                "applicant": {
                    "dateOfBirth": app.applicant_dob.isoformat() if app.applicant_dob else None,
                    "residentialAddress": app.residential_address,
                    "occupation": prof.occupation if prof else None,
                    "employer": prof.employer if prof else None,
                    "employmentStatus": prof.employment_status if prof else None,
                    "employmentLength": prof.employment_length if prof else None,
                    "annualIncome": float(prof.annual_income) if prof else None,
                    "homeOwnership": prof.home_ownership if prof else None,
                    "verificationStatus": prof.income_verification_status if prof else "Not Verified",
                },
                "financial": {
                    "monthlyIncome": float(prof.monthly_income) if prof else None,
                    "monthlyExpenses": float(prof.monthly_expenses) if prof and prof.monthly_expenses is not None else None,
                    "existingObligations": float(prof.existing_obligations) if prof and prof.existing_obligations is not None else None,
                    "dtiPercent": float(prof.dti_percent) if prof and prof.dti_percent is not None else None,
                    "ficoRangeLow": prof.fico_range_low if prof else None,
                    "creditAgeYears": float(prof.credit_age_years) if prof and prof.credit_age_years is not None else None,
                    "openAccounts": prof.open_accounts if prof else None,
                    "totalAccounts": prof.total_accounts if prof else None,
                    "revolvingBalance": float(prof.revolving_balance) if prof and prof.revolving_balance is not None else None,
                    "revolvingUtil": float(prof.revolving_util) if prof and prof.revolving_util is not None else None,
                    "delinq2yrs": prof.delinq_2yrs if prof else 0,
                    "inqLast6mths": prof.inq_last_6mths if prof else 0,
                    "intRate": float(prof.int_rate) if prof and prof.int_rate is not None else None,
                    "installment": float(prof.installment) if prof and prof.installment is not None else None,
                    "pubRec": prof.pub_rec if prof else None,
                    "mortAcc": prof.mort_acc if prof else None,
                    "totalRevHiLim": float(prof.total_rev_hi_lim) if prof and prof.total_rev_hi_lim is not None else None,
                    "applicationType": prof.application_type if prof else None,
                    "subGrade": prof.sub_grade if prof else None,
                    "stage1ProxyProb": float(latest_s1.probability) if latest_s1 else None,
                    "stage1ProxyLabel": latest_s1.predicted_label if latest_s1 else None,
                    "stage1PredictionOrigin": latest_s1.prediction_origin if latest_s1 else None,
                    "stage2DefaultProb": float(latest_s2.probability) if latest_s2 else None,
                    "stage2RiskFlag": bool(latest_s2.predicted_class == 1) if latest_s2 else False,
                    "stage2PredictionOrigin": latest_s2.prediction_origin if latest_s2 else None,
                },
                "documents": [
                    {
                        "id": str(doc.document_id),
                        "documentId": doc.document_id,
                        "name": doc.document_name,
                        "required": bool(doc.is_required),
                        "status": doc.verification_status,
                        "hasFile": bool(doc.storage_key),
                        "originalFilename": doc.original_filename,
                        "updatedBy": doc.verified_by_label or "System",
                        "updatedAt": _fmt_ui_timestamp(doc.verified_at or doc.updated_at),
                    }
                    for doc in docs_by_app.get(app.application_id, [])
                ],
                "notes": [
                    {
                        "id": f"n_{note.note_id}",
                        "author": note.author_name,
                        "role": ROLE_LABEL_MAP.get(note.author_role, note.author_role),
                        "type": note.note_type,
                        "text": note.note_text,
                        "timestamp": _fmt_ui_timestamp(note.created_at),
                    }
                    for note in notes_by_app.get(app.application_id, [])
                ],
                "decisions": [
                    {
                        "id": f"dec_{dec.decision_id}",
                        "applicationId": app.application_code,
                        "outcome": dec.outcome,
                        "reasonCode": dec.reason_code,
                        "rationale": dec.rationale,
                        "previousStatus": dec.previous_status,
                        "newStatus": dec.new_status,
                        "actor": user_names.get(dec.decided_by_user_id, "Manager"),
                        "role": ROLE_LABEL_MAP.get(dec.decided_by_role, dec.decided_by_role),
                        "timestamp": _fmt_ui_timestamp(dec.decided_at),
                        "decidedAt": ensure_utc(dec.decided_at).isoformat(),  # type: ignore[union-attr]
                        "warningsAcknowledged": bool(dec.warnings_acknowledged),
                        "acknowledgedWarnings": dec.acknowledged_warnings_json or [],
                    }
                    for dec in decs_by_app.get(app.application_id, [])
                ],
                "history": [
                    {
                        "id": f"h_{ev.status_history_id}",
                        "actor": ev.changed_by_actor,
                        "role": ROLE_LABEL_MAP.get(ev.changed_by_role, ev.changed_by_role),
                        "action": ev.change_action,
                        "detail": ev.change_reason or f"{ev.previous_status} -> {ev.new_status}",
                        "timestamp": _fmt_ui_timestamp(ev.created_at),
                    }
                    for ev in hist_by_app.get(app.application_id, [])
                ],
            }
        )
    return serialized


def _scoped_applications_query(actor: AuthenticatedActor):
    stmt = select(LoanApplication).where(
        LoanApplication.institution_id == actor.institution_id,
        LoanApplication.deleted_at.is_(None),
    )
    if actor.role_key == "loan_officer":
        stmt = stmt.where(LoanApplication.assigned_officer_id == actor.user.user_id)
    return stmt


async def list_applications(
    db: AsyncSession,
    *,
    actor: AuthenticatedActor,
    search: str | None = None,
    status_filter: str | None = None,
    officer_id: int | None = None,
    loan_type: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
) -> list[dict[str, Any]]:
    stmt = _scoped_applications_query(actor)
    if status_filter and status_filter != "all":
        stmt = stmt.where(LoanApplication.status == status_filter)
    if officer_id is not None:
        if officer_id == 0:
            stmt = stmt.where(LoanApplication.assigned_officer_id.is_(None))
        else:
            stmt = stmt.where(LoanApplication.assigned_officer_id == officer_id)
    if loan_type and loan_type != "all":
        stmt = stmt.where(LoanApplication.loan_type == loan_type)
    if date_from:
        dt_from = datetime.fromisoformat(f"{date_from}T00:00:00+00:00")
        stmt = stmt.where(LoanApplication.submitted_at >= dt_from)
    if date_to:
        dt_to = datetime.fromisoformat(f"{date_to}T23:59:59.999999+00:00")
        stmt = stmt.where(LoanApplication.submitted_at <= dt_to)
    if search and search.strip():
        q = f"%{search.strip()}%"
        stmt = stmt.where(
            LoanApplication.application_code.ilike(q)
            | LoanApplication.applicant_name.ilike(q)
            | LoanApplication.state_code.ilike(q)
            | LoanApplication.purpose.ilike(q)
            | LoanApplication.loan_type.ilike(q)
        )

    stmt = stmt.order_by(desc(LoanApplication.submitted_at), desc(LoanApplication.application_id))
    apps = list((await db.execute(stmt)).scalars().all())
    return await serialize_applications(db, apps, include_internal_notes=True)


async def get_application_detail(
    db: AsyncSession, *, app_code: str, actor: AuthenticatedActor
) -> dict[str, Any]:
    app = (
        await db.execute(
            select(LoanApplication).where(
                LoanApplication.application_code == app_code,
                LoanApplication.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if app is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found.")
    assert_application_read_access(actor, app)
    rows = await serialize_applications(db, [app], include_internal_notes=True)
    return rows[0]


async def create_application(
    db: AsyncSession,
    *,
    payload: CreateApplicationRequest,
    actor: AuthenticatedActor,
) -> dict[str, Any]:
    if actor.role_key != "loan_officer":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only authorized Loan Officers may create new loan applications.",
        )

    now = utc_now()
    max_id = (await db.execute(select(func.max(LoanApplication.application_id)))).scalar_one() or 0
    code = f"MC-2026-{1055 + int(max_id)}"

    monthly_inc = (
        payload.monthly_income
        if payload.monthly_income is not None
        else (payload.annual_income / Decimal("12")).quantize(Decimal("0.01"))
    )

    app = LoanApplication(
        application_code=code,
        institution_id=actor.institution_id,
        created_by_user_id=actor.user.user_id,
        applicant_user_id=None,
        assigned_officer_id=actor.user.user_id,
        applicant_name=payload.applicant_name.strip(),
        applicant_dob=payload.applicant_dob,
        applicant_email=payload.applicant_email.lower(),
        applicant_phone=payload.applicant_phone.strip() if payload.applicant_phone else None,
        residential_address=payload.residential_address.strip() if payload.residential_address else None,
        state_code=payload.state_code,
        loan_type=payload.loan_type,
        requested_amount=payload.requested_amount,
        tenure_months=payload.tenure_months,
        purpose=payload.purpose.strip(),
        status="Submitted",
        data_origin="live",
        submitted_at=now,
        version=1,
        created_at=now,
        updated_at=now,
    )
    db.add(app)
    await db.flush()

    db.add(
        ApplicantFinancialProfile(
            application_id=app.application_id,
            occupation=payload.occupation.strip() if payload.occupation else None,
            employer=payload.employer.strip() if payload.employer else None,
            employment_status=payload.employment_status.strip() if payload.employment_status else None,
            employment_length=payload.employment_length.strip() if payload.employment_length else None,
            annual_income=payload.annual_income,
            monthly_income=monthly_inc,
            monthly_expenses=payload.monthly_expenses,
            existing_obligations=payload.existing_obligations,
            dti_percent=payload.dti_percent,
            fico_range_low=payload.fico_range_low,
            credit_age_years=payload.credit_age_years,
            open_accounts=payload.open_accounts,
            total_accounts=payload.total_accounts,
            revolving_balance=payload.revolving_balance,
            revolving_util=payload.revolving_util,
            delinq_2yrs=payload.delinq_2yrs,
            inq_last_6mths=payload.inq_last_6mths,
            home_ownership=payload.home_ownership,
            income_verification_status=payload.income_verification_status,
            int_rate=payload.int_rate,
            installment=payload.installment,
            pub_rec=payload.pub_rec,
            mort_acc=payload.mort_acc,
            total_rev_hi_lim=payload.total_rev_hi_lim,
            application_type=payload.application_type,
            sub_grade=payload.sub_grade,
            created_at=now,
            updated_at=now,
        )
    )

    for doc_name in [
        "Government Photo ID",
        "Pay Stubs (Last 60 Days)",
        "Bank Statements (3 Months)",
        "Credit Bureau Authorization",
    ]:
        db.add(
            ApplicationDocument(
                application_id=app.application_id,
                document_name=doc_name,
                is_required=True,
                verification_status="Pending",
                created_at=now,
                updated_at=now,
            )
        )

    db.add(
        ApplicationStatusHistory(
            application_id=app.application_id,
            previous_status=None,
            new_status="Submitted",
            changed_by_user_id=actor.user.user_id,
            changed_by_actor=actor.user.full_name,
            changed_by_role=actor.role_key,
            change_action="Application Submitted",
            change_reason=f"Application {code} submitted via authenticated backend.",
            created_at=now,
        )
    )
    db.add(
        AuditLog(
            institution_id=actor.institution_id,
            actor_user_id=actor.user.user_id,
            actor_email=actor.user.email,
            actor_role=actor.role_key,
            event_type="APPLICATION_CREATED",
            entity_type="loan_application",
            entity_id=code,
            new_state_json={
                "status": "Submitted",
                "requested_amount": str(payload.requested_amount),
                "intake_source": payload.intake_source or "manual",
                "intake_filename": payload.intake_filename,
            },
            summary=(
                f"Created loan application {code} via Excel form upload ({payload.intake_filename})."
                if payload.intake_source == "excel_upload" and payload.intake_filename
                else f"Created loan application {code}."
            ),
            created_at=now,
        )
    )
    await db.commit()
    return (await serialize_applications(db, [app]))[0]


async def assign_application_officer(
    db: AsyncSession,
    *,
    app_code: str,
    payload: AssignOfficerRequest,
    actor: AuthenticatedActor,
) -> dict[str, Any]:
    if actor.role_key != "manager":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only a Manager can assign or reassign loan officers.",
        )

    app = (
        await db.execute(
            select(LoanApplication)
            .where(LoanApplication.application_code == app_code, LoanApplication.deleted_at.is_(None))
            .with_for_update()
        )
    ).scalar_one_or_none()
    if app is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found.")
    assert_application_read_access(actor, app)

    if payload.expected_version is not None and app.version != payload.expected_version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Application was updated by another user. Refresh and try again.",
        )
    if app.status in {"Approved", "Rejected"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Finalized application ({app.status}) cannot be reassigned.",
        )

    target_officer: User | None = None
    if payload.assigned_officer_id is not None:
        target_officer = (
            await db.execute(
                select(User)
                .join(Role, User.role_id == Role.role_id)
                .where(
                    User.user_id == payload.assigned_officer_id,
                    User.institution_id == actor.institution_id,
                    User.is_active.is_(True),
                    User.deleted_at.is_(None),
                    Role.role_key == "loan_officer",
                )
            )
        ).scalar_one_or_none()
        if target_officer is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Target officer must be an active Loan Officer in the same institution.",
            )

    prev_officer_id = app.assigned_officer_id
    prev_status = app.status
    now = utc_now()

    app.assigned_officer_id = target_officer.user_id if target_officer else None
    if app.status == "Submitted" and target_officer is not None:
        app.status = "Under Review"
    app.version += 1
    app.updated_at = now

    officer_label = target_officer.full_name if target_officer else "Unassigned"
    db.add(
        ApplicationAssignment(
            application_id=app.application_id,
            previous_officer_id=prev_officer_id,
            assigned_officer_id=app.assigned_officer_id,
            assigned_by_user_id=actor.user.user_id,
            assigned_by_label=actor.user.full_name,
            created_at=now,
        )
    )
    db.add(
        ApplicationStatusHistory(
            application_id=app.application_id,
            previous_status=prev_status,
            new_status=app.status,
            changed_by_user_id=actor.user.user_id,
            changed_by_actor=actor.user.full_name,
            changed_by_role=actor.role_key,
            change_action="Officer Assigned",
            change_reason=f"Assigned application to {officer_label}.",
            created_at=now,
        )
    )
    if target_officer is not None:
        db.add(
            Notification(
                institution_id=actor.institution_id,
                recipient_user_id=target_officer.user_id,
                application_id=app.application_id,
                title=f"Application Assigned — {app.application_code}",
                body=f"{app.applicant_name} assigned to you for underwriting review.",
                severity="action_required",
                created_at=now,
            )
        )
    db.add(
        AuditLog(
            institution_id=actor.institution_id,
            actor_user_id=actor.user.user_id,
            actor_email=actor.user.email,
            actor_role=actor.role_key,
            event_type="OFFICER_ASSIGNED",
            entity_type="loan_application",
            entity_id=app.application_code,
            previous_state_json={"assigned_officer_id": prev_officer_id, "status": prev_status},
            new_state_json={"assigned_officer_id": app.assigned_officer_id, "status": app.status},
            summary=f"Assigned {app.application_code} to {officer_label}.",
            created_at=now,
        )
    )

    await db.commit()
    return (await serialize_applications(db, [app]))[0]


async def update_operational_status(
    db: AsyncSession,
    *,
    app_code: str,
    payload: UpdateWorkflowStatusRequest,
    actor: AuthenticatedActor,
) -> dict[str, Any]:
    app = (
        await db.execute(
            select(LoanApplication)
            .where(LoanApplication.application_code == app_code, LoanApplication.deleted_at.is_(None))
            .with_for_update()
        )
    ).scalar_one_or_none()
    if app is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found.")
    assert_application_write_access(actor, app, allowed_roles={"manager", "loan_officer"})

    if payload.expected_version is not None and app.version != payload.expected_version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Application was updated by another user. Refresh and try again.",
        )
    if app.status in {"Approved", "Rejected"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Finalized application ({app.status}) cannot be reverted via Applications workflow.",
        )
    if app.status == payload.status:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Application status is already '{payload.status}'.",
        )

    prev = app.status
    now = utc_now()
    app.status = payload.status
    app.version += 1
    app.updated_at = now

    db.add(
        ApplicationStatusHistory(
            application_id=app.application_id,
            previous_status=prev,
            new_status=payload.status,
            changed_by_user_id=actor.user.user_id,
            changed_by_actor=actor.user.full_name,
            changed_by_role=actor.role_key,
            change_action="Status Updated",
            change_reason=f"Updated status from {prev} to {payload.status}.",
            created_at=now,
        )
    )
    db.add(
        AuditLog(
            institution_id=actor.institution_id,
            actor_user_id=actor.user.user_id,
            actor_email=actor.user.email,
            actor_role=actor.role_key,
            event_type="WORKFLOW_STATUS_UPDATED",
            entity_type="loan_application",
            entity_id=app.application_code,
            previous_state_json={"status": prev},
            new_state_json={"status": payload.status},
            summary=f"Updated {app.application_code} status from {prev} to {payload.status}.",
            created_at=now,
        )
    )
    await db.commit()
    return (await serialize_applications(db, [app]))[0]


async def add_internal_note(
    db: AsyncSession,
    *,
    app_code: str,
    payload: AddNoteRequest,
    actor: AuthenticatedActor,
) -> dict[str, Any]:
    app = (
        await db.execute(
            select(LoanApplication).where(
                LoanApplication.application_code == app_code,
                LoanApplication.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if app is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found.")
    assert_application_write_access(actor, app, allowed_roles={"manager", "loan_officer", "admin"})

    allowed_types = {
        "manager": {"Supervisory Note", "Internal Note"},
        "loan_officer": {"Officer Recommendation", "Internal Note"},
        "admin": {"Internal Note"},
    }.get(actor.role_key, set())
    if payload.note_type not in allowed_types:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Role '{actor.role_key}' cannot add note type '{payload.note_type}'.",
        )

    now = utc_now()
    db.add(
        InternalNote(
            application_id=app.application_id,
            author_user_id=actor.user.user_id,
            author_name=actor.user.full_name,
            author_role=actor.role_key,
            note_type=payload.note_type,
            note_text=payload.note_text,
            created_at=now,
            updated_at=now,
        )
    )
    db.add(
        ApplicationStatusHistory(
            application_id=app.application_id,
            previous_status=app.status,
            new_status=app.status,
            changed_by_user_id=actor.user.user_id,
            changed_by_actor=actor.user.full_name,
            changed_by_role=actor.role_key,
            change_action=f"{payload.note_type} Added",
            change_reason=payload.note_text[:180],
            created_at=now,
        )
    )
    db.add(
        AuditLog(
            institution_id=actor.institution_id,
            actor_user_id=actor.user.user_id,
            actor_email=actor.user.email,
            actor_role=actor.role_key,
            event_type="INTERNAL_NOTE_ADDED",
            entity_type="loan_application",
            entity_id=app.application_code,
            new_state_json={"note_type": payload.note_type},
            summary=f"Added {payload.note_type} on {app.application_code}.",
            created_at=now,
        )
    )
    await db.commit()
    return (await serialize_applications(db, [app]))[0]


async def update_financial_profile(
    db: AsyncSession,
    *,
    app_code: str,
    payload: UpdateFinancialProfileRequest,
    actor: AuthenticatedActor,
) -> dict[str, Any]:
    """
    Update applicant financial fields (does NOT overwrite historical frozen decision snapshots
    or historical prediction inputs). Records exact before/after field diffs in audit_logs.
    """
    app = (
        await db.execute(
            select(LoanApplication)
            .where(LoanApplication.application_code == app_code, LoanApplication.deleted_at.is_(None))
            .with_for_update()
        )
    ).scalar_one_or_none()
    if app is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found.")
    assert_application_write_access(actor, app, allowed_roles={"manager", "loan_officer"})

    if payload.expected_version is not None and app.version != payload.expected_version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Application version mismatch. Refresh before editing financial details.",
        )
    if app.status in {"Approved", "Rejected"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Finalized application ({app.status}) financial profile is locked.",
        )

    prof = (
        await db.execute(
            select(ApplicantFinancialProfile).where(
                ApplicantFinancialProfile.application_id == app.application_id
            )
        )
    ).scalar_one()

    editable_fields = [
        "employment_status",
        "employment_length",
        "home_ownership",
        "annual_income",
        "monthly_income",
        "monthly_expenses",
        "existing_obligations",
        "dti_percent",
        "fico_range_low",
        "credit_age_years",
        "open_accounts",
        "total_accounts",
        "revolving_balance",
        "revolving_util",
        "delinq_2yrs",
        "inq_last_6mths",
        "income_verification_status",
        "int_rate",
        "installment",
        "pub_rec",
        "mort_acc",
        "total_rev_hi_lim",
        "application_type",
        "sub_grade",
    ]
    prev_state: dict[str, Any] = {}
    new_state: dict[str, Any] = {}
    for field in editable_fields:
        incoming = getattr(payload, field)
        if incoming is not None:
            current_val = getattr(prof, field)
            cur_norm = str(current_val) if isinstance(current_val, Decimal) else current_val
            inc_norm = str(incoming) if isinstance(incoming, Decimal) else incoming
            if cur_norm != inc_norm:
                prev_state[field] = cur_norm
                new_state[field] = inc_norm
                setattr(prof, field, incoming)

    if not new_state:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="No financial profile fields changed.",
        )

    now = utc_now()
    prof.updated_at = now
    app.version += 1
    app.updated_at = now

    changed_list = ", ".join(new_state.keys())
    db.add(
        ApplicationStatusHistory(
            application_id=app.application_id,
            previous_status=app.status,
            new_status=app.status,
            changed_by_user_id=actor.user.user_id,
            changed_by_actor=actor.user.full_name,
            changed_by_role=actor.role_key,
            change_action="Financial Profile Updated",
            change_reason=f"Updated field(s): {changed_list}.",
            created_at=now,
        )
    )
    db.add(
        AuditLog(
            institution_id=actor.institution_id,
            actor_user_id=actor.user.user_id,
            actor_email=actor.user.email,
            actor_role=actor.role_key,
            event_type="FINANCIAL_PROFILE_UPDATED",
            entity_type="applicant_financial_profile",
            entity_id=app.application_code,
            previous_state_json=prev_state,
            new_state_json=new_state,
            summary=f"Updated financial profile ({changed_list}) on {app.application_code}.",
            created_at=now,
        )
    )
    await db.commit()
    return (await serialize_applications(db, [app]))[0]
