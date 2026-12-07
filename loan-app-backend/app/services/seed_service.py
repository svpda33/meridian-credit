"""
Idempotent Stage 5.3 Migration & Seeding Service

Migrates into MySQL 8 without duplication:
  1. Institution (`MERIDIAN_MAIN`) + 5 canonical Roles + Permissions + RolePermissions
  2. 5 development demo role accounts + named Loan Officers (only when explicitly enabled via env)
  3. All 14 interactive application records (profiles, documents, notes, assignments,
     historical Stage 1 & Stage 2 predictions marked `demo_seed_historical`, status history,
     and seed audit logs)
  4. The separate 148-record Overview Portfolio Snapshot inside `overview_portfolio_snapshots`
     (NEVER merged with the 14 interactive loan_applications rows)
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
import secrets

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import utc_now
from app.core.rbac import ROLE_PERMISSION_MAP
from app.core.security import hash_password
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
    ModelPrediction,
    OverviewPortfolioSnapshot,
)
from app.models.identity import Institution, Permission, Role, RolePermission, User
from app.services.demo_seed_catalog import (
    DEFAULT_INSTITUTION,
    DEMO_STAFF_OFFICERS,
    THREE_ROLE_DEMO_ACCOUNTS,
    INTERACTIVE_DEMO_APPLICATIONS_14,
    OVERVIEW_SNAPSHOT_148,
)

ROLE_DISPLAY = {
    "admin": ("System Admin", "User/role management, system configuration, database overview, and audit activity"),
    "manager": ("Credit Manager", "Application review, final approve/reject/return decisions, reports, and authorized audit access"),
    "loan_officer": ("Loan Officer", "Applicant/application management, verification, ML assessments, and What-If simulations"),
}


def _parse_iso_utc(iso_str: str) -> datetime:
    dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
    return dt.astimezone(timezone.utc)


@dataclass
class SeedSummary:
    institution_code: str
    roles_count: int
    permissions_count: int
    users_created: int
    users_existing: int
    applications_created: int
    applications_existing: int
    documents_created: int
    predictions_created: int
    notes_created: int
    status_history_created: int
    overview_snapshots_created: int
    demo_accounts_active: bool


async def seed_roles_and_permissions(db: AsyncSession) -> tuple[dict[str, Role], int]:
    roles_by_key: dict[str, Role] = {}
    all_perm_keys = sorted({p for perms in ROLE_PERMISSION_MAP.values() for p in perms})

    # 1. Permissions
    perms_by_key: dict[str, Permission] = {}
    for pkey in all_perm_keys:
        existing = (
            await db.execute(select(Permission).where(Permission.perm_key == pkey))
        ).scalar_one_or_none()
        if existing is None:
            existing = Permission(perm_key=pkey, description=f"Permission: {pkey}", created_at=utc_now())
            db.add(existing)
            await db.flush()
        perms_by_key[pkey] = existing

    # 2. Roles & RolePermissions
    for role_key, (display_name, desc) in ROLE_DISPLAY.items():
        role = (
            await db.execute(select(Role).where(Role.role_key == role_key))
        ).scalar_one_or_none()
        if role is None:
            role = Role(
                role_key=role_key,
                display_name=display_name,
                description=desc,
                created_at=utc_now(),
            )
            db.add(role)
            await db.flush()
        roles_by_key[role_key] = role

        for pkey in ROLE_PERMISSION_MAP[role_key]:
            pid = perms_by_key[pkey].permission_id
            link = (
                await db.execute(
                    select(RolePermission).where(
                        RolePermission.role_id == role.role_id,
                        RolePermission.permission_id == pid,
                    )
                )
            ).scalar_one_or_none()
            if link is None:
                db.add(RolePermission(role_id=role.role_id, permission_id=pid))

    await db.flush()
    return roles_by_key, len(perms_by_key)


async def seed_demo_dataset(
    db: AsyncSession,
    *,
    activate_dev_accounts: bool = False,
    dev_seed_password: str | None = None,
    settings: Settings | None = None,
) -> SeedSummary:
    """
    Idempotently seed all 17-table reference metadata, 14 interactive applications,
    separate 148-record overview snapshot, and non-public dev accounts.
    """
    cfg = settings or get_settings()
    if activate_dev_accounts:
        if cfg.environment not in {"development", "test"}:
            raise RuntimeError("Demo accounts can only be activated in development or test environments.")
        if not cfg.allow_demo_seed and cfg.environment != "test":
            raise RuntimeError("Set ALLOW_DEMO_SEED=true before activating demo accounts.")
        effective_pw = dev_seed_password or cfg.demo_seed_password
        if not effective_pw or len(effective_pw) < 12:
            raise RuntimeError(
                "A non-trivial DEMO_SEED_PASSWORD (>= 12 characters) must be provided explicitly when activating dev accounts."
            )
    else:
        # Inactive placeholder hash so seeded user FKs exist cleanly without publicly usable demo accounts
        effective_pw = secrets.token_urlsafe(32)

    roles_by_key, perms_count = await seed_roles_and_permissions(db)

    # Institution
    inst = (
        await db.execute(
            select(Institution).where(
                Institution.code == DEFAULT_INSTITUTION["code"],
                Institution.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if inst is None:
        inst = Institution(
            code=DEFAULT_INSTITUTION["code"],
            name=DEFAULT_INSTITUTION["name"],
            status="Active",
            created_at=utc_now(),
            updated_at=utc_now(),
        )
        db.add(inst)
        await db.flush()

    # Users (3 canonical roles + named stage-2 demo loan officers)
    all_accounts_by_email: dict[str, dict[str, str]] = {}
    for acc in THREE_ROLE_DEMO_ACCOUNTS + DEMO_STAFF_OFFICERS:
        all_accounts_by_email[acc["email"].lower()] = acc

    users_created = 0
    users_existing = 0
    users_by_name: dict[str, User] = {}
    users_by_email: dict[str, User] = {}
    pw_hash = hash_password(effective_pw)

    for email_lower, acc in all_accounts_by_email.items():
        user = (
            await db.execute(
                select(User).where(User.email == email_lower, User.deleted_at.is_(None))
            )
        ).scalar_one_or_none()
        if user is None:
            user = User(
                institution_id=inst.institution_id,
                role_id=roles_by_key[acc["role_key"]].role_id,
                email=email_lower,
                password_hash=pw_hash,
                full_name=acc["full_name"],
                is_active=bool(activate_dev_accounts),
                created_at=utc_now(),
                updated_at=utc_now(),
            )
            db.add(user)
            await db.flush()
            users_created += 1
        else:
            users_existing += 1
        users_by_name[user.full_name] = user
        users_by_email[user.email] = user

    manager_user = users_by_email["manager@meridiancredit.io"]

    # 14 Interactive Demo Applications
    apps_created = 0
    apps_existing = 0
    docs_created = 0
    preds_created = 0
    notes_created = 0
    hist_created = 0

    for item in INTERACTIVE_DEMO_APPLICATIONS_14:
        code = item["id"]
        app = (
            await db.execute(
                select(LoanApplication).where(
                    LoanApplication.application_code == code,
                    LoanApplication.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()

        if app is not None:
            apps_existing += 1
            continue

        officer_name = item.get("assignedOfficer")
        officer_user = users_by_name.get(officer_name) if officer_name and officer_name != "Unassigned" else None
        submitted_dt = _parse_iso_utc(item["submissionDate"])

        app = LoanApplication(
            application_code=code,
            institution_id=inst.institution_id,
            created_by_user_id=officer_user.user_id if officer_user else None,
            applicant_user_id=None,
            assigned_officer_id=officer_user.user_id if officer_user else None,
            applicant_name=item["applicantName"],
            applicant_email=item["email"],
            applicant_phone=item.get("phone"),
            state_code=item["state"],
            loan_type=item["loanType"],
            requested_amount=Decimal(str(item["requestedAmount"])),
            tenure_months=int(item["tenureMonths"]),
            purpose=item["purpose"],
            status=item["status"],
            data_origin="demo_seed_stage2",
            submitted_at=submitted_dt,
            version=1,
            created_at=submitted_dt,
            updated_at=submitted_dt,
        )
        db.add(app)
        await db.flush()
        apps_created += 1

        # 1:1 Financial Profile (7 absent Stage 2 loan terms remain NULL — never fabricated)
        ap = item["applicant"]
        fin = item["financial"]
        db.add(
            ApplicantFinancialProfile(
                application_id=app.application_id,
                occupation=ap.get("occupation"),
                employer=ap.get("employer"),
                employment_length=ap.get("employmentLength"),
                annual_income=Decimal(str(ap["annualIncome"])),
                monthly_income=Decimal(str(fin["monthlyIncome"])),
                monthly_expenses=Decimal(str(fin["monthlyExpenses"])),
                existing_obligations=Decimal(str(fin["existingObligations"])),
                dti_percent=Decimal(str(fin["dtiPercent"])),
                fico_range_low=int(fin["ficoRangeLow"]),
                credit_age_years=Decimal(str(fin["creditAgeYears"])),
                open_accounts=int(fin["openAccounts"]),
                total_accounts=int(fin["totalAccounts"]),
                revolving_balance=Decimal(str(fin["revolvingBalance"])),
                revolving_util=Decimal(str(fin["revolvingUtil"])),
                delinq_2yrs=int(fin["delinq2yrs"]),
                inq_last_6mths=int(fin["inqLast6mths"]),
                home_ownership=ap.get("homeOwnership"),
                income_verification_status=ap["verificationStatus"],
                int_rate=None,
                installment=None,
                pub_rec=None,
                mort_acc=None,
                total_rev_hi_lim=None,
                application_type=None,
                sub_grade=None,
                created_at=submitted_dt,
                updated_at=submitted_dt,
            )
        )

        # Documents
        for doc in item["documents"]:
            ver_user = users_by_name.get(doc.get("updatedBy", ""))
            doc_ts = _parse_iso_utc(doc["updatedAt"])
            db.add(
                ApplicationDocument(
                    application_id=app.application_id,
                    document_name=doc["name"],
                    is_required=bool(doc["required"]),
                    verification_status=doc["status"],
                    uploaded_by_user_id=officer_user.user_id if officer_user else None,
                    verified_by_user_id=ver_user.user_id if (doc["status"] == "Verified" and ver_user) else None,
                    verified_by_label=doc.get("updatedBy"),
                    verified_at=doc_ts if doc["status"] == "Verified" else None,
                    created_at=submitted_dt,
                    updated_at=doc_ts,
                )
            )
            docs_created += 1

        # Historical Assignment record
        if officer_user is not None:
            db.add(
                ApplicationAssignment(
                    application_id=app.application_id,
                    previous_officer_id=None,
                    assigned_officer_id=officer_user.user_id,
                    assigned_by_user_id=manager_user.user_id,
                    assigned_by_label=manager_user.full_name,
                    created_at=submitted_dt,
                )
            )

        # Historical Stage 1 & Stage 2 Predictions (explicitly tagged `demo_seed_historical`)
        s1_prob = Decimal(str(fin["stage1ProxyProb"]))
        s1_class = 1 if s1_prob >= Decimal("0.80") else 0
        db.add(
            ModelPrediction(
                application_id=app.application_id,
                stage="stage1",
                prediction_origin="demo_seed_historical",
                probability=s1_prob,
                threshold=Decimal("0.80"),
                predicted_class=s1_class,
                predicted_label=fin["stage1ProxyLabel"],
                probabilities_json={
                    "rejected_0": float(Decimal("1") - s1_prob),
                    "accepted_1": float(s1_prob),
                },
                request_payload_json={
                    "loan_amount": item["requestedAmount"],
                    "dti_percent": fin["dtiPercent"],
                    "employment_length": ap.get("employmentLength"),
                    "state": item["state"],
                },
                model_note="Migrated historical demonstration proxy prediction (NOT a live ML API evaluation).",
                created_at=submitted_dt,
            )
        )
        preds_created += 1

        s2_prob = Decimal(str(fin["stage2DefaultProb"]))
        s2_class = 1 if fin["stage2RiskFlag"] else 0
        db.add(
            ModelPrediction(
                application_id=app.application_id,
                stage="stage2",
                prediction_origin="demo_seed_historical",
                probability=s2_prob,
                threshold=Decimal("0.30"),
                predicted_class=s2_class,
                predicted_label="Default risk flag (1)" if s2_class else "No default risk flag (0)",
                probabilities_json={
                    "fully_paid_0": float(Decimal("1") - s2_prob),
                    "charged_off_or_default_1": float(s2_prob),
                },
                request_payload_json={
                    "loan_amnt": item["requestedAmount"],
                    "annual_inc": ap["annualIncome"],
                    "dti": fin["dtiPercent"],
                    "fico_range_low": fin["ficoRangeLow"],
                    "revol_util": fin["revolvingUtil"],
                    "delinq_2yrs": fin["delinq2yrs"],
                    "inq_last_6mths": fin["inqLast6mths"],
                    "open_acc": fin["openAccounts"],
                    "total_acc": fin["totalAccounts"],
                    "credit_age_years": fin["creditAgeYears"],
                    "addr_state": item["state"],
                    "source_note": "7 loan/bureau fields not captured in Stage 2 frontend seed.",
                },
                model_note="Migrated historical demonstration risk score (NOT a live ML API evaluation or observed default rate).",
                created_at=submitted_dt,
            )
        )
        preds_created += 1

        # Internal Notes
        for note in item["notes"]:
            author_u = users_by_name.get(note["author"])
            note_dt = _parse_iso_utc(note["timestamp"])
            db.add(
                InternalNote(
                    application_id=app.application_id,
                    author_user_id=author_u.user_id if author_u else None,
                    author_name=note["author"],
                    author_role=note["role"],
                    note_type=note["type"],
                    note_text=note["text"],
                    created_at=note_dt,
                    updated_at=note_dt,
                )
            )
            notes_created += 1

        # Status History
        for h in item["history"]:
            actor_u = users_by_name.get(h["actor"])
            h_dt = _parse_iso_utc(h["timestamp"])
            db.add(
                ApplicationStatusHistory(
                    application_id=app.application_id,
                    previous_status=h["prev"],
                    new_status=h["next"],
                    changed_by_user_id=actor_u.user_id if actor_u else None,
                    changed_by_actor=h["actor"],
                    changed_by_role=h["role"],
                    change_action=h["action"],
                    change_reason=h["detail"],
                    created_at=h_dt,
                )
            )
            hist_created += 1

    # Isolated 148-Record Overview Illustrative Snapshot (NEVER mixed into loan_applications)
    snap_created = 0
    existing_snap = (
        await db.execute(
            select(OverviewPortfolioSnapshot).where(
                OverviewPortfolioSnapshot.institution_id == inst.institution_id,
                OverviewPortfolioSnapshot.snapshot_key == OVERVIEW_SNAPSHOT_148["snapshot_key"],
            )
        )
    ).scalar_one_or_none()
    if existing_snap is None:
        db.add(
            OverviewPortfolioSnapshot(
                institution_id=inst.institution_id,
                snapshot_key=OVERVIEW_SNAPSHOT_148["snapshot_key"],
                snapshot_label=OVERVIEW_SNAPSHOT_148["snapshot_label"],
                record_count=OVERVIEW_SNAPSHOT_148["record_count"],
                payload_json=OVERVIEW_SNAPSHOT_148["payload"],
                is_illustrative=True,
                created_at=utc_now(),
            )
        )
        snap_created = 1

    # Record idempotent migration audit event only when records were actually created
    if apps_created > 0 or snap_created > 0 or users_created > 0:
        db.add(
            AuditLog(
                institution_id=inst.institution_id,
                actor_user_id=None,
                actor_email="seed_demo_data.py",
                actor_role="system",
                event_type="DEMO_DATA_MIGRATED",
                entity_type="institution",
                entity_id=str(inst.institution_id),
                new_state_json={
                    "applications_created": apps_created,
                    "overview_snapshots_created": snap_created,
                    "users_created": users_created,
                    "demo_accounts_active": bool(activate_dev_accounts),
                },
                summary=(
                    f"Migrated {apps_created} interactive applications and "
                    f"{snap_created} illustrative 148-record Overview snapshot."
                ),
                created_at=utc_now(),
            )
        )

    await db.commit()

    return SeedSummary(
        institution_code=inst.code,
        roles_count=len(roles_by_key),
        permissions_count=perms_count,
        users_created=users_created,
        users_existing=users_existing,
        applications_created=apps_created,
        applications_existing=apps_existing,
        documents_created=docs_created,
        predictions_created=preds_created,
        notes_created=notes_created,
        status_history_created=hist_created,
        overview_snapshots_created=snap_created,
        demo_accounts_active=bool(activate_dev_accounts),
    )
