"""Manager Decision Review Workflow, Maker-Checker & Additive Audit Persistence (Stage 5.5)."""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import desc, exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import ensure_utc, utc_now
from app.core.rbac import AuthenticatedActor, enforce_maker_checker
from app.models.applications import (
    ApplicantFinancialProfile,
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
from app.models.integrity import IntegrityFinding, IntegrityReview
from app.schemas.domain import DecisionSubmitRequest
from app.services.application_service import serialize_applications


async def get_decision_queue_items(
    db: AsyncSession,
    *,
    actor: AuthenticatedActor,
    queue_tab: str = "ready",
) -> list[dict[str, Any]]:
    """
    Keep 'Ready for Decision Review' strictly separated from 'Escalated for Manager Review'
    and 'Completed & Returned' records.
    """
    base = select(LoanApplication).where(
        LoanApplication.institution_id == actor.institution_id,
        LoanApplication.deleted_at.is_(None),
    )
    if actor.role_key == "loan_officer":
        base = base.where(LoanApplication.assigned_officer_id == actor.user.user_id)
    elif actor.role_key not in {"manager", "admin"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Internal staff role required to access Decision Review queues.",
        )

    if queue_tab == "ready":
        stmt = base.where(LoanApplication.status == "Ready for Decision Review")
    elif queue_tab == "escalated":
        stmt = base.where(LoanApplication.status == "Escalated for Manager Review")
    elif queue_tab == "completed":
        has_dec = exists(
            select(ManagerDecision.decision_id).where(
                ManagerDecision.application_id == LoanApplication.application_id
            )
        )
        stmt = base.where(LoanApplication.status.in_(["Approved", "Rejected"]) | has_dec)
    else:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Invalid queue tab. Expected 'ready', 'escalated', or 'completed'.",
        )

    stmt = stmt.order_by(desc(LoanApplication.submitted_at), desc(LoanApplication.application_id))
    apps = list((await db.execute(stmt)).scalars().all())
    return await serialize_applications(db, apps, include_internal_notes=True)


async def submit_manager_decision(
    db: AsyncSession,
    *,
    app_code: str,
    payload: DecisionSubmitRequest,
    actor: AuthenticatedActor,
) -> dict[str, Any]:
    if not payload.confirmed:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Explicit second confirmation (`confirmed=true`) is required for Manager decisions.",
        )

    app = (
        await db.execute(
            select(LoanApplication)
            .where(
                LoanApplication.application_code == app_code,
                LoanApplication.deleted_at.is_(None),
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if app is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found.")

    docs = list(
        (
            await db.execute(
                select(ApplicationDocument).where(
                    ApplicationDocument.application_id == app.application_id,
                    ApplicationDocument.deleted_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )

    # Strict RBAC + Creator + Document Verifier Maker-Checker check
    enforce_maker_checker(actor, app, docs)

    if payload.expected_version is not None and app.version != payload.expected_version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Application version mismatch. Reload latest dossier before deciding.",
        )

    if app.status in {"Approved", "Rejected"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Application already finalized ({app.status}). Historical decisions cannot be overwritten.",
        )

    if app.status not in {"Ready for Decision Review", "Escalated for Manager Review"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Application status '{app.status}' is not eligible for Decision Review.",
        )

    prof = (
        await db.execute(
            select(ApplicantFinancialProfile).where(
                ApplicantFinancialProfile.application_id == app.application_id
            )
        )
    ).scalar_one_or_none()

    preds = list(
        (
            await db.execute(
                select(ModelPrediction)
                .where(ModelPrediction.application_id == app.application_id)
                .order_by(desc(ModelPrediction.created_at), desc(ModelPrediction.prediction_id))
            )
        )
        .scalars()
        .all()
    )
    latest_s1 = next((p for p in preds if p.stage == "stage1"), None)
    latest_s2 = next((p for p in preds if p.stage == "stage2"), None)

    # Evaluate pre-decision risk & missing-evidence warnings
    missing_req = [d.document_name for d in docs if d.is_required and d.verification_status == "Missing"]
    pending_req = [d.document_name for d in docs if d.is_required and d.verification_status == "Pending"]
    warnings: list[str] = []
    if missing_req:
        warnings.append(f"Missing required document(s): {', '.join(missing_req)}.")
    if pending_req:
        warnings.append(f"Pending required document verification: {', '.join(pending_req)}.")
    if prof and prof.income_verification_status == "Not Verified":
        warnings.append("Applicant annual income is currently marked 'Not Verified'.")
    if latest_s2 and int(latest_s2.predicted_class) == 1:
        warnings.append(
            f"Active Stage 2 Repayment Risk Flag: probability {float(latest_s2.probability)*100:.1f}% (>= 30.0% watch threshold)."
        )

    unresolved_integrity = list(
        (
            await db.execute(
                select(IntegrityFinding).where(
                    IntegrityFinding.application_id == app.application_id,
                    IntegrityFinding.status.in_(["Open", "Under Review"]),
                    IntegrityFinding.severity.in_(["High", "Medium"]),
                )
            )
        ).scalars().all()
    )
    if unresolved_integrity:
        codes = ", ".join(f"{f.finding_code} ({f.severity})" for f in unresolved_integrity)
        warnings.append(
            f"Unresolved High/Medium integrity finding(s) require Manager acknowledgement: {codes}."
        )

    is_final = payload.outcome in {"Approved", "Rejected"}
    if is_final and warnings and not payload.warnings_acknowledged:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "WARNING_ACK_REQUIRED",
                "message": "Explicit warning acknowledgement is required when deciding on flagged or incomplete dossiers.",
                "warnings": warnings,
            },
        )

    total_docs = len(docs)
    verified_docs = sum(1 for d in docs if d.verification_status == "Verified")
    verif_pct = int(round((verified_docs / total_docs) * 100)) if total_docs > 0 else 0

    prev_status = app.status
    new_status = (
        "Verification Pending"
        if payload.outcome == "Returned for Additional Information"
        else payload.outcome
    )
    now = utc_now()

    frozen_snapshot = {
        "application_code": app.application_code,
        "requested_amount": str(app.requested_amount),
        "tenure_months": app.tenure_months,
        "loan_type": app.loan_type,
        "state_code": app.state_code,
        "annual_income": str(prof.annual_income) if prof else None,
        "dti_percent": str(prof.dti_percent) if prof and prof.dti_percent is not None else None,
        "fico_range_low": prof.fico_range_low if prof else None,
        "revolving_util": str(prof.revolving_util) if prof and prof.revolving_util is not None else None,
        "income_verification_status": prof.income_verification_status if prof else None,
        "verification_percent": verif_pct,
        "documents": [
            {"document_name": d.document_name, "required": bool(d.is_required), "status": d.verification_status}
            for d in docs
        ],
        "stage1_probability": float(latest_s1.probability) if latest_s1 else None,
        "stage2_probability": float(latest_s2.probability) if latest_s2 else None,
        "snapshot_captured_at_utc": ensure_utc(now).isoformat(),  # type: ignore[union-attr]
    }

    dec = ManagerDecision(
        application_id=app.application_id,
        outcome=payload.outcome,
        reason_code=payload.reason_code.strip(),
        rationale=payload.rationale.strip(),
        previous_status=prev_status,
        new_status=new_status,
        decided_by_user_id=actor.user.user_id,
        decided_by_role=actor.role_key,
        warnings_acknowledged=bool(is_final and len(warnings) > 0),
        acknowledged_warnings_json=warnings if (is_final and warnings) else [],
        stage1_prediction_id=latest_s1.prediction_id if latest_s1 else None,
        stage2_prediction_id=latest_s2.prediction_id if latest_s2 else None,
        application_snapshot_json=frozen_snapshot,
        verification_percent=verif_pct,
        decided_at=now,
    )
    db.add(dec)

    if is_final and unresolved_integrity and payload.warnings_acknowledged:
        for finding in unresolved_integrity:
            db.add(
                IntegrityReview(
                    finding_id=finding.finding_id,
                    application_id=app.application_id,
                    action="MANAGER_ACKNOWLEDGED",
                    previous_status=finding.status,
                    new_status=finding.status,
                    comment=f"Acknowledged by Credit Manager {actor.user.full_name} during final decision ({payload.outcome}).",
                    actor_user_id=actor.user.user_id,
                    actor_name=actor.user.full_name,
                    actor_role=actor.role_key,
                    created_at=now,
                )
            )
        db.add(
            AuditLog(
                institution_id=actor.institution_id,
                actor_user_id=actor.user.user_id,
                actor_email=actor.user.email,
                actor_role=actor.role_key,
                event_type="INTEGRITY_MANAGER_ACKNOWLEDGED",
                entity_type="loan_application",
                entity_id=app.application_code,
                new_state_json={
                    "outcome": payload.outcome,
                    "acknowledged_finding_codes": [f.finding_code for f in unresolved_integrity],
                },
                summary=f"Manager acknowledged {len(unresolved_integrity)} unresolved integrity finding(s) on {app.application_code}.",
                created_at=now,
            )
        )

    app.status = new_status
    app.version += 1
    app.updated_at = now

    if payload.outcome == "Returned for Additional Information":
        db.add(
            InternalNote(
                application_id=app.application_id,
                author_user_id=actor.user.user_id,
                author_name=actor.user.full_name,
                author_role=actor.role_key,
                note_type="Supervisory Note",
                note_text=f"[Returned from Decision Review — {payload.reason_code}] {payload.rationale.strip()}",
                created_at=now,
                updated_at=now,
            )
        )

    db.add(
        ApplicationStatusHistory(
            application_id=app.application_id,
            previous_status=prev_status,
            new_status=new_status,
            changed_by_user_id=actor.user.user_id,
            changed_by_actor=actor.user.full_name,
            changed_by_role=actor.role_key,
            change_action=f"Decision Review: {payload.outcome}",
            change_reason=f"Status {prev_status} -> {new_status}. Reason: {payload.reason_code}. {payload.rationale.strip()}",
            created_at=now,
        )
    )

    if app.assigned_officer_id:
        db.add(
            Notification(
                institution_id=actor.institution_id,
                recipient_user_id=app.assigned_officer_id,
                application_id=app.application_id,
                title=f"Decision Recorded ({payload.outcome}) — {app.application_code}",
                body=f"{actor.user.full_name} updated {app.application_code} from {prev_status} to {new_status}.",
                severity="warning" if payload.outcome == "Returned for Additional Information" else "info",
                created_at=now,
            )
        )

    db.add(
        AuditLog(
            institution_id=actor.institution_id,
            actor_user_id=actor.user.user_id,
            actor_email=actor.user.email,
            actor_role=actor.role_key,
            event_type=(
                "DECISION_APPROVED"
                if payload.outcome == "Approved"
                else "DECISION_REJECTED"
                if payload.outcome == "Rejected"
                else "DECISION_RETURNED"
            ),
            entity_type="loan_application",
            entity_id=app.application_code,
            previous_state_json={"status": prev_status},
            new_state_json={
                "status": new_status,
                "outcome": payload.outcome,
                "warnings_acknowledged": bool(is_final and len(warnings) > 0),
            },
            summary=f"Manager {actor.user.full_name} recorded '{payload.outcome}' on {app.application_code}.",
            created_at=now,
        )
    )

    await db.commit()
    return (await serialize_applications(db, [app]))[0]
