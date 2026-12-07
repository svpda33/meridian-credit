"""MySQL 8 Schema, Alembic Upgrade/Downgrade, Constraints, Soft Delete & UTC Tests (Phase 5.1)."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.database import ensure_utc, utc_now
from app.core.security import hash_password
from app.models.applications import (
    ApplicantFinancialProfile,
    ApplicationDocument,
    LoanApplication,
)
from app.models.governance import ManagerDecision
from app.models.identity import Institution, Role, User


EXPECTED_TABLES = {
    "institutions",
    "roles",
    "permissions",
    "role_permissions",
    "users",
    "user_sessions",
    "loan_applications",
    "applicant_financial_profiles",
    "application_documents",
    "application_document_blobs",
    "application_assignments",
    "internal_notes",
    "model_predictions",
    "manager_decisions",
    "application_status_history",
    "notifications",
    "audit_logs",
    "overview_portfolio_snapshots",
    "integrity_checks",
    "integrity_findings",
    "integrity_reviews",
    "integrity_rule_configs",
}


@pytest.mark.asyncio
async def test_mysql8_connection_and_exact_22_tables(db_session: AsyncSession) -> None:
    ver = str((await db_session.execute(text("SELECT VERSION()"))).scalar_one())
    assert ver.startswith("8.")

    tables = set(
        (
            await db_session.execute(
                text(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_schema = DATABASE() AND table_name <> 'alembic_version'"
                )
            )
        ).scalars().all()
    )
    assert len(tables) == 22
    assert tables == EXPECTED_TABLES


@pytest.mark.asyncio
async def test_alembic_downgrade_and_upgrade_roundtrip(
    migrated_mysql_engine: AsyncEngine, alembic_cfg: Config
) -> None:
    await migrated_mysql_engine.dispose()
    command.downgrade(alembic_cfg, "base")

    async with migrated_mysql_engine.connect() as conn:
        remaining = (
            await conn.execute(
                text(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_schema = DATABASE() AND table_name <> 'alembic_version'"
                )
            )
        ).scalars().all()
        assert remaining == []

    await migrated_mysql_engine.dispose()
    command.upgrade(alembic_cfg, "head")

    async with migrated_mysql_engine.connect() as conn:
        restored = set(
            (
                await conn.execute(
                    text(
                        "SELECT table_name FROM information_schema.tables "
                        "WHERE table_schema = DATABASE() AND table_name <> 'alembic_version'"
                    )
                )
            ).scalars().all()
        )
        assert restored == EXPECTED_TABLES


@pytest.mark.asyncio
async def test_fk_integrity_and_check_constraints(db_session: AsyncSession) -> None:
    # Orphan application referencing non-existent institution must fail FK check
    orphan = LoanApplication(
        application_code="MC-ORPHAN-1",
        institution_id=99999,
        applicant_name="Orphan Test",
        applicant_email="orphan@example.com",
        state_code="CA",
        loan_type="Debt Consolidation",
        requested_amount=Decimal("5000.00"),
        tenure_months=36,
        purpose="Test FK",
        status="Submitted",
    )
    db_session.add(orphan)
    with pytest.raises(IntegrityError):
        await db_session.flush()
    await db_session.rollback()

    # Negative loan amount must fail MySQL 8 CHECK constraint ck_loan_apps_amount_pos
    inst = Institution(code="CHK_INST", name="Check Inst", status="Active")
    db_session.add(inst)
    await db_session.flush()

    bad_amount = LoanApplication(
        application_code="MC-NEG-1",
        institution_id=inst.institution_id,
        applicant_name="Neg Amount",
        applicant_email="neg@example.com",
        state_code="CA",
        loan_type="Debt Consolidation",
        requested_amount=Decimal("-100.00"),
        tenure_months=36,
        purpose="Test CHECK",
        status="Submitted",
    )
    db_session.add(bad_amount)
    with pytest.raises((IntegrityError, OperationalError)) as exc_chk:
        await db_session.flush()
    assert "ck_loan_apps_amount_pos" in str(exc_chk.value)
    await db_session.rollback()


@pytest.mark.asyncio
async def test_document_active_uniqueness_with_nullable_deleted_at(db_session: AsyncSession) -> None:
    inst = Institution(code="DOC_INST", name="Doc Inst", status="Active")
    db_session.add(inst)
    await db_session.flush()

    app = LoanApplication(
        application_code="MC-DOC-1",
        institution_id=inst.institution_id,
        applicant_name="Doc Applicant",
        applicant_email="doc@example.com",
        state_code="TX",
        loan_type="Major Purchase",
        requested_amount=Decimal("10000.00"),
        tenure_months=36,
        purpose="Doc uniqueness test",
        status="Submitted",
    )
    db_session.add(app)
    await db_session.flush()
    app_id = app.application_id

    doc1 = ApplicationDocument(
        application_id=app_id,
        document_name="Government Photo ID",
        is_required=True,
        verification_status="Pending",
    )
    db_session.add(doc1)
    await db_session.commit()

    # Second ACTIVE document with exact same name must raise IntegrityError despite deleted_at=NULL!
    doc_dup = ApplicationDocument(
        application_id=app_id,
        document_name="Government Photo ID",
        is_required=True,
        verification_status="Verified",
    )
    db_session.add(doc_dup)
    with pytest.raises(IntegrityError):
        await db_session.flush()
    await db_session.rollback()

    # Re-fetch active doc1, soft-delete it, then create a new active replacement with the SAME name -> MUST SUCCEED
    doc1 = (
        await db_session.execute(
            select(ApplicationDocument).where(
                ApplicationDocument.application_id == app_id
            )
        )
    ).scalar_one()
    doc1.deleted_at = utc_now()
    await db_session.flush()

    doc_replacement = ApplicationDocument(
        application_id=app_id,
        document_name="Government Photo ID",
        is_required=True,
        verification_status="Verified",
    )
    db_session.add(doc_replacement)
    await db_session.flush()

    all_docs = (
        await db_session.execute(
            select(ApplicationDocument).where(
                ApplicationDocument.application_id == app_id
            )
        )
    ).scalars().all()
    assert len(all_docs) == 2
    assert sum(1 for d in all_docs if d.deleted_at is None) == 1


@pytest.mark.asyncio
async def test_utc_timestamp_and_historical_snapshot_preservation(db_session: AsyncSession) -> None:
    inst = Institution(code="SNAP_INST", name="Snapshot Inst", status="Active")
    role = Role(role_key="manager", display_name="Credit Manager")
    db_session.add_all([inst, role])
    await db_session.flush()

    mgr = User(
        institution_id=inst.institution_id,
        role_id=role.role_id,
        email="mgr.snap@meridiancredit.io",
        password_hash=hash_password("Str0ngTestPass!99"),
        full_name="Snapshot Manager",
        is_active=True,
    )
    db_session.add(mgr)
    await db_session.flush()

    submitted = datetime(2026, 12, 1, 10, 30, 15, 123456, tzinfo=timezone.utc)
    app = LoanApplication(
        application_code="MC-SNAP-1",
        institution_id=inst.institution_id,
        applicant_name="Snap User",
        applicant_email="snap@example.com",
        state_code="NY",
        loan_type="Home Improvement",
        requested_amount=Decimal("18000.00"),
        tenure_months=36,
        purpose="Snapshot test",
        status="Returned for Additional Information" if False else "Ready for Decision Review",
        submitted_at=submitted,
        created_at=submitted,
        updated_at=submitted,
    )
    db_session.add(app)
    await db_session.flush()

    profile = ApplicantFinancialProfile(
        application_id=app.application_id,
        annual_income=Decimal("80000.00"),
        monthly_income=Decimal("6667.00"),
        dti_percent=Decimal("21.00"),
        fico_range_low=710,
        income_verification_status="Source Verified",
    )
    db_session.add(profile)
    await db_session.flush()

    # Decision freezes historical profile snapshot
    dec = ManagerDecision(
        application_id=app.application_id,
        outcome="Returned for Additional Information",
        reason_code="Income clarification needed",
        rationale="Initial income $80,000 needs verified W-2.",
        previous_status="Ready for Decision Review",
        new_status="Verification Pending",
        decided_by_user_id=mgr.user_id,
        decided_by_role="manager",
        warnings_acknowledged=False,
        application_snapshot_json={
            "annual_income": "80000.00",
            "dti_percent": "21.00",
            "fico_range_low": 710,
        },
        verification_percent=75,
        decided_at=utc_now(),
    )
    db_session.add(dec)
    await db_session.flush()

    # Later edit to applicant profile must NEVER alter the earlier frozen decision snapshot
    profile.annual_income = Decimal("95000.00")
    profile.dti_percent = Decimal("17.50")
    await db_session.commit()

    stored_dec = (
        await db_session.execute(
            select(ManagerDecision).where(ManagerDecision.decision_id == dec.decision_id)
        )
    ).scalar_one()
    stored_app = (
        await db_session.execute(
            select(LoanApplication).where(LoanApplication.application_id == app.application_id)
        )
    ).scalar_one()

    assert stored_dec.application_snapshot_json["annual_income"] == "80000.00"
    assert ensure_utc(stored_app.submitted_at) == submitted
