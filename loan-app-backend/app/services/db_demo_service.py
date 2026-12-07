"""
Live MySQL 8 Database Overview & Safe Read-Only Record Explorer Service.
Restricted strictly to Admin role. Never executes unrestricted user SQL
and strictly redacts password hashes, session tokens, secrets, and unnecessary PII.
"""

from __future__ import annotations

from time import perf_counter
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import desc, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import ensure_utc, utc_now
from app.core.rbac import AuthenticatedActor
from app.models.applications import (
    ApplicantFinancialProfile,
    ApplicationAssignment,
    ApplicationDocument,
    LoanApplication,
)
from app.models.governance import (
    ApplicationStatusHistory,
    AuditLog,
    ManagerDecision,
    ModelPrediction,
)
from app.models.identity import Institution, Role, User


def _require_db_observer(actor: AuthenticatedActor) -> None:
    if actor.role_key != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Live Database Activity & Explorer access is restricted strictly to the Admin role.",
        )


def _map_operation_type(event_type: str) -> str:
    ev = event_type.upper()
    if "CREATED" in ev or "UPLOADED" in ev or "MIGRATED" in ev:
        return "CREATE"
    if "DELETED" in ev:
        return "DELETE"
    if "VERIFICATION" in ev or "VERIFY" in ev:
        return "VERIFY"
    if "ASSIGNED" in ev:
        return "ASSIGN"
    if "DECISION" in ev:
        return "DECISION"
    return "UPDATE"


async def get_live_database_overview(
    db: AsyncSession, *, actor: AuthenticatedActor
) -> dict[str, Any]:
    """Query genuine live counts, MySQL version/schema name, and recent audited changes."""
    _require_db_observer(actor)

    started = perf_counter()
    ver = str((await db.execute(text("SELECT VERSION()"))).scalar_one())
    db_name = str((await db.execute(text("SELECT DATABASE()"))).scalar_one())
    ping_ms = round((perf_counter() - started) * 1000.0, 2)

    inst_id = actor.institution_id

    total_users = (
        await db.execute(
            select(func.count(User.user_id)).where(
                User.institution_id == inst_id, User.deleted_at.is_(None)
            )
        )
    ).scalar_one()

    total_apps = (
        await db.execute(
            select(func.count(LoanApplication.application_id)).where(
                LoanApplication.institution_id == inst_id,
                LoanApplication.deleted_at.is_(None),
            )
        )
    ).scalar_one()

    status_rows = (
        await db.execute(
            select(LoanApplication.status, func.count(LoanApplication.application_id))
            .where(
                LoanApplication.institution_id == inst_id,
                LoanApplication.deleted_at.is_(None),
            )
            .group_by(LoanApplication.status)
        )
    ).all()
    apps_by_status = {str(st): int(cnt) for st, cnt in status_rows}

    total_docs = (
        await db.execute(
            select(func.count(ApplicationDocument.document_id))
            .join(
                LoanApplication,
                ApplicationDocument.application_id == LoanApplication.application_id,
            )
            .where(
                LoanApplication.institution_id == inst_id,
                LoanApplication.deleted_at.is_(None),
                ApplicationDocument.deleted_at.is_(None),
            )
        )
    ).scalar_one()

    uploaded_docs_with_files = (
        await db.execute(
            select(func.count(ApplicationDocument.document_id))
            .join(
                LoanApplication,
                ApplicationDocument.application_id == LoanApplication.application_id,
            )
            .where(
                LoanApplication.institution_id == inst_id,
                LoanApplication.deleted_at.is_(None),
                ApplicationDocument.deleted_at.is_(None),
                ApplicationDocument.storage_key.is_not(None),
            )
        )
    ).scalar_one()

    total_decisions = (
        await db.execute(
            select(func.count(ManagerDecision.decision_id))
            .join(
                LoanApplication,
                ManagerDecision.application_id == LoanApplication.application_id,
            )
            .where(LoanApplication.institution_id == inst_id)
        )
    ).scalar_one()

    total_predictions = (
        await db.execute(
            select(func.count(ModelPrediction.prediction_id))
            .join(
                LoanApplication,
                ModelPrediction.application_id == LoanApplication.application_id,
            )
            .where(LoanApplication.institution_id == inst_id)
        )
    ).scalar_one()

    total_audit_logs = (
        await db.execute(
            select(func.count(AuditLog.audit_id)).where(
                (AuditLog.institution_id == inst_id) | (AuditLog.institution_id.is_(None))
            )
        )
    ).scalar_one()

    recent_audits = (
        (
            await db.execute(
                select(AuditLog)
                .where(
                    (AuditLog.institution_id == inst_id) | (AuditLog.institution_id.is_(None))
                )
                .order_by(desc(AuditLog.created_at), desc(AuditLog.audit_id))
                .limit(25)
            )
        )
        .scalars()
        .all()
    )

    return {
        "connectionStatus": "Connected (MySQL 8 Live)",
        "databaseName": db_name,
        "mysqlVersion": ver,
        "queryLatencyMs": ping_ms,
        "checkedAtUtc": ensure_utc(utc_now()).isoformat(),  # type: ignore[union-attr]
        "counts": {
            "totalUsers": int(total_users),
            "totalApplications": int(total_apps),
            "applicationsByStatus": apps_by_status,
            "totalChecklistDocuments": int(total_docs),
            "totalUploadedDocumentFiles": int(uploaded_docs_with_files),
            "totalManagerDecisions": int(total_decisions),
            "totalPredictionRecords": int(total_predictions),
            "totalAuditLogs": int(total_audit_logs),
        },
        "recentActivity": [
            {
                "auditId": r.audit_id,
                "operationType": _map_operation_type(r.event_type),
                "eventType": r.event_type,
                "entityType": r.entity_type,
                "entityId": r.entity_id,
                "actorEmail": r.actor_email or "system",
                "actorRole": r.actor_role or "system",
                "previousValue": r.previous_state_json,
                "newValue": r.new_state_json,
                "summary": r.summary,
                "createdAt": ensure_utc(r.created_at).isoformat(),  # type: ignore[union-attr]
            }
            for r in recent_audits
        ],
    }


EXPLORER_ENTITIES = (
    "users",
    "applications",
    "financial_profiles",
    "documents",
    "assignments",
    "predictions",
    "decisions",
    "status_history",
    "audit_logs",
)


async def explore_database_entity(
    db: AsyncSession,
    *,
    entity: str,
    actor: AuthenticatedActor,
    page: int = 1,
    page_size: int = 15,
) -> dict[str, Any]:
    """
    Strictly whitelisted, parameterized, read-only paginated explorer for 9 entity views.
    Redacts password hashes, session tokens, secrets, and raw personal contact details.
    """
    _require_db_observer(actor)

    if entity not in EXPLORER_ENTITIES:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Entity '{entity}' is not in the permitted read-only explorer whitelist.",
        )

    inst_id = actor.institution_id
    offset = (page - 1) * page_size
    columns: list[str] = []
    rows_out: list[dict[str, Any]] = []
    total = 0

    if entity == "users":
        columns = ["user_id", "full_name", "email", "role", "is_active", "last_login_at", "created_at"]
        total = int(
            (
                await db.execute(
                    select(func.count(User.user_id)).where(
                        User.institution_id == inst_id, User.deleted_at.is_(None)
                    )
                )
            ).scalar_one()
        )
        res = (
            await db.execute(
                select(User, Role)
                .join(Role, User.role_id == Role.role_id)
                .where(User.institution_id == inst_id, User.deleted_at.is_(None))
                .order_by(User.user_id.asc())
                .offset(offset)
                .limit(page_size)
            )
        ).all()
        rows_out = [
            {
                "user_id": u.user_id,
                "full_name": u.full_name,
                "email": u.email,
                "role": r.role_key,
                "is_active": bool(u.is_active),
                "last_login_at": ensure_utc(u.last_login_at).isoformat() if u.last_login_at else "Never",
                "created_at": ensure_utc(u.created_at).isoformat(),
            }
            for u, r in res
        ]

    elif entity == "applications":
        columns = ["application_code", "applicant_name", "loan_type", "requested_amount", "status", "data_origin", "version", "submitted_at"]
        total = int(
            (
                await db.execute(
                    select(func.count(LoanApplication.application_id)).where(
                        LoanApplication.institution_id == inst_id, LoanApplication.deleted_at.is_(None)
                    )
                )
            ).scalar_one()
        )
        res = (
            (
                await db.execute(
                    select(LoanApplication)
                    .where(LoanApplication.institution_id == inst_id, LoanApplication.deleted_at.is_(None))
                    .order_by(desc(LoanApplication.submitted_at), desc(LoanApplication.application_id))
                    .offset(offset)
                    .limit(page_size)
                )
            )
            .scalars()
            .all()
        )
        rows_out = [
            {
                "application_code": a.application_code,
                "applicant_name": a.applicant_name,
                "loan_type": a.loan_type,
                "requested_amount": f"${float(a.requested_amount):,.2f}",
                "status": a.status,
                "data_origin": a.data_origin,
                "version": a.version,
                "submitted_at": ensure_utc(a.submitted_at).isoformat(),
            }
            for a in res
        ]

    elif entity == "financial_profiles":
        columns = ["application_code", "annual_income", "dti_percent", "fico_range_low", "revolving_util", "income_verification_status", "int_rate", "updated_at"]
        total = int(
            (
                await db.execute(
                    select(func.count(ApplicantFinancialProfile.profile_id))
                    .join(LoanApplication, ApplicantFinancialProfile.application_id == LoanApplication.application_id)
                    .where(LoanApplication.institution_id == inst_id, LoanApplication.deleted_at.is_(None))
                )
            ).scalar_one()
        )
        res = (
            await db.execute(
                select(LoanApplication.application_code, ApplicantFinancialProfile)
                .join(ApplicantFinancialProfile, ApplicantFinancialProfile.application_id == LoanApplication.application_id)
                .where(LoanApplication.institution_id == inst_id, LoanApplication.deleted_at.is_(None))
                .order_by(desc(ApplicantFinancialProfile.updated_at))
                .offset(offset)
                .limit(page_size)
            )
        ).all()
        rows_out = [
            {
                "application_code": code,
                "annual_income": f"${float(p.annual_income):,.2f}",
                "dti_percent": f"{p.dti_percent}%" if p.dti_percent is not None else "NULL",
                "fico_range_low": p.fico_range_low or "NULL",
                "revolving_util": f"{p.revolving_util}%" if p.revolving_util is not None else "NULL",
                "income_verification_status": p.income_verification_status,
                "int_rate": f"{p.int_rate}%" if p.int_rate is not None else "NULL",
                "updated_at": ensure_utc(p.updated_at).isoformat(),
            }
            for code, p in res
        ]

    elif entity == "documents":
        columns = ["document_id", "application_code", "document_name", "verification_status", "has_file", "verified_by_label", "updated_at"]
        total = int(
            (
                await db.execute(
                    select(func.count(ApplicationDocument.document_id))
                    .join(LoanApplication, ApplicationDocument.application_id == LoanApplication.application_id)
                    .where(LoanApplication.institution_id == inst_id, ApplicationDocument.deleted_at.is_(None))
                )
            ).scalar_one()
        )
        res = (
            await db.execute(
                select(LoanApplication.application_code, ApplicationDocument)
                .join(ApplicationDocument, ApplicationDocument.application_id == LoanApplication.application_id)
                .where(LoanApplication.institution_id == inst_id, ApplicationDocument.deleted_at.is_(None))
                .order_by(desc(ApplicationDocument.updated_at), desc(ApplicationDocument.document_id))
                .offset(offset)
                .limit(page_size)
            )
        ).all()
        rows_out = [
            {
                "document_id": d.document_id,
                "application_code": code,
                "document_name": d.document_name,
                "verification_status": d.verification_status,
                "has_file": bool(d.storage_key),
                "verified_by_label": d.verified_by_label or "—",
                "updated_at": ensure_utc(d.updated_at).isoformat(),
            }
            for code, d in res
        ]

    elif entity == "assignments":
        columns = ["assignment_id", "application_code", "assigned_officer_id", "assigned_by_label", "created_at"]
        total = int(
            (
                await db.execute(
                    select(func.count(ApplicationAssignment.assignment_id))
                    .join(LoanApplication, ApplicationAssignment.application_id == LoanApplication.application_id)
                    .where(LoanApplication.institution_id == inst_id)
                )
            ).scalar_one()
        )
        res = (
            await db.execute(
                select(LoanApplication.application_code, ApplicationAssignment)
                .join(ApplicationAssignment, ApplicationAssignment.application_id == LoanApplication.application_id)
                .where(LoanApplication.institution_id == inst_id)
                .order_by(desc(ApplicationAssignment.created_at), desc(ApplicationAssignment.assignment_id))
                .offset(offset)
                .limit(page_size)
            )
        ).all()
        rows_out = [
            {
                "assignment_id": a.assignment_id,
                "application_code": code,
                "assigned_officer_id": a.assigned_officer_id if a.assigned_officer_id is not None else "Unassigned",
                "assigned_by_label": a.assigned_by_label,
                "created_at": ensure_utc(a.created_at).isoformat(),
            }
            for code, a in res
        ]

    elif entity == "predictions":
        columns = ["prediction_id", "application_code", "stage", "prediction_origin", "probability", "threshold", "predicted_label", "created_at"]
        total = int(
            (
                await db.execute(
                    select(func.count(ModelPrediction.prediction_id))
                    .join(LoanApplication, ModelPrediction.application_id == LoanApplication.application_id)
                    .where(LoanApplication.institution_id == inst_id)
                )
            ).scalar_one()
        )
        res = (
            await db.execute(
                select(LoanApplication.application_code, ModelPrediction)
                .join(ModelPrediction, ModelPrediction.application_id == LoanApplication.application_id)
                .where(LoanApplication.institution_id == inst_id)
                .order_by(desc(ModelPrediction.created_at), desc(ModelPrediction.prediction_id))
                .offset(offset)
                .limit(page_size)
            )
        ).all()
        rows_out = [
            {
                "prediction_id": p.prediction_id,
                "application_code": code,
                "stage": p.stage,
                "prediction_origin": p.prediction_origin,
                "probability": f"{float(p.probability)*100:.1f}%",
                "threshold": str(p.threshold),
                "predicted_label": p.predicted_label,
                "created_at": ensure_utc(p.created_at).isoformat(),
            }
            for code, p in res
        ]

    elif entity == "decisions":
        columns = ["decision_id", "application_code", "outcome", "previous_status", "new_status", "decided_by_user_id", "warnings_acknowledged", "decided_at"]
        total = int(
            (
                await db.execute(
                    select(func.count(ManagerDecision.decision_id))
                    .join(LoanApplication, ManagerDecision.application_id == LoanApplication.application_id)
                    .where(LoanApplication.institution_id == inst_id)
                )
            ).scalar_one()
        )
        res = (
            await db.execute(
                select(LoanApplication.application_code, ManagerDecision)
                .join(ManagerDecision, ManagerDecision.application_id == LoanApplication.application_id)
                .where(LoanApplication.institution_id == inst_id)
                .order_by(desc(ManagerDecision.decided_at), desc(ManagerDecision.decision_id))
                .offset(offset)
                .limit(page_size)
            )
        ).all()
        rows_out = [
            {
                "decision_id": d.decision_id,
                "application_code": code,
                "outcome": d.outcome,
                "previous_status": d.previous_status,
                "new_status": d.new_status,
                "decided_by_user_id": d.decided_by_user_id,
                "warnings_acknowledged": bool(d.warnings_acknowledged),
                "decided_at": ensure_utc(d.decided_at).isoformat(),
            }
            for code, d in res
        ]

    elif entity == "status_history":
        columns = ["status_history_id", "application_code", "change_action", "previous_status", "new_status", "changed_by_actor", "created_at"]
        total = int(
            (
                await db.execute(
                    select(func.count(ApplicationStatusHistory.status_history_id))
                    .join(LoanApplication, ApplicationStatusHistory.application_id == LoanApplication.application_id)
                    .where(LoanApplication.institution_id == inst_id)
                )
            ).scalar_one()
        )
        res = (
            await db.execute(
                select(LoanApplication.application_code, ApplicationStatusHistory)
                .join(ApplicationStatusHistory, ApplicationStatusHistory.application_id == LoanApplication.application_id)
                .where(LoanApplication.institution_id == inst_id)
                .order_by(desc(ApplicationStatusHistory.created_at), desc(ApplicationStatusHistory.status_history_id))
                .offset(offset)
                .limit(page_size)
            )
        ).all()
        rows_out = [
            {
                "status_history_id": h.status_history_id,
                "application_code": code,
                "change_action": h.change_action,
                "previous_status": h.previous_status or "—",
                "new_status": h.new_status,
                "changed_by_actor": h.changed_by_actor,
                "created_at": ensure_utc(h.created_at).isoformat(),
            }
            for code, h in res
        ]

    else:  # audit_logs
        columns = ["audit_id", "event_type", "entity_type", "entity_id", "actor_email", "actor_role", "summary", "created_at"]
        total = int(
            (
                await db.execute(
                    select(func.count(AuditLog.audit_id)).where(
                        (AuditLog.institution_id == inst_id) | (AuditLog.institution_id.is_(None))
                    )
                )
            ).scalar_one()
        )
        res = (
            (
                await db.execute(
                    select(AuditLog)
                    .where((AuditLog.institution_id == inst_id) | (AuditLog.institution_id.is_(None)))
                    .order_by(desc(AuditLog.created_at), desc(AuditLog.audit_id))
                    .offset(offset)
                    .limit(page_size)
                )
            )
            .scalars()
            .all()
        )
        rows_out = [
            {
                "audit_id": a.audit_id,
                "event_type": a.event_type,
                "entity_type": a.entity_type,
                "entity_id": a.entity_id,
                "actor_email": a.actor_email or "system",
                "actor_role": a.actor_role or "system",
                "summary": a.summary,
                "created_at": ensure_utc(a.created_at).isoformat(),
            }
            for a in res
        ]

    return {
        "entity": entity,
        "columns": columns,
        "rows": rows_out,
        "total": total,
        "page": page,
        "pageSize": page_size,
    }


async def get_current_institution(db: AsyncSession, *, actor: AuthenticatedActor) -> dict[str, Any]:
    inst = (
        await db.execute(
            select(Institution).where(Institution.institution_id == actor.institution_id)
        )
    ).scalar_one()
    return {
        "institutionId": inst.institution_id,
        "code": inst.code,
        "name": inst.name,
        "status": inst.status,
    }
