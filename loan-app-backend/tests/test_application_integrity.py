"""Comprehensive Application Integrity & Anomaly Detection Tests against MySQL 8."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
import hashlib
import secrets

from fastapi import HTTPException
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import utc_now
from app.core.rbac import AuthenticatedActor
from app.core.security import hash_password
from app.models.applications import (
    ApplicantFinancialProfile,
    ApplicationDocument,
    LoanApplication,
)
from app.models.governance import AuditLog
from app.models.identity import Institution, User
from app.models.integrity import IntegrityCheck, IntegrityFinding, IntegrityReview
from app.schemas.domain import DecisionSubmitRequest
from app.schemas.integrity import (
    IntegrityResolutionRequest,
    IntegrityReviewRequest,
    IntegrityRuleConfigUpdateRequest,
)
from app.services.decision_service import submit_manager_decision
from app.services.integrity_service import (
    build_integrity_report,
    get_application_integrity_summary,
    list_integrity_rules,
    render_integrity_csv,
    reopen_integrity_finding,
    resolve_integrity_finding,
    review_integrity_finding,
    run_integrity_check,
    update_integrity_rule,
)
from app.services.seed_service import seed_roles_and_permissions


async def _setup_actors(
    db: AsyncSession,
) -> tuple[Institution, AuthenticatedActor, AuthenticatedActor, AuthenticatedActor, AuthenticatedActor]:
    roles, _ = await seed_roles_and_permissions(db)
    inst = Institution(code="INT_TEST_INST", name="Integrity Test Bank", status="Active")
    db.add(inst)
    await db.flush()

    pw = hash_password(f"IntTest!{secrets.token_hex(4)}")
    admin_u = User(
        institution_id=inst.institution_id,
        role_id=roles["admin"].role_id,
        email="admin.int@meridiancredit.io",
        password_hash=pw,
        full_name="Test Admin",
        is_active=True,
    )
    mgr_u = User(
        institution_id=inst.institution_id,
        role_id=roles["manager"].role_id,
        email="mgr.int@meridiancredit.io",
        password_hash=pw,
        full_name="Test Manager",
        is_active=True,
    )
    off1_u = User(
        institution_id=inst.institution_id,
        role_id=roles["loan_officer"].role_id,
        email="off1.int@meridiancredit.io",
        password_hash=pw,
        full_name="Officer One",
        is_active=True,
    )
    off2_u = User(
        institution_id=inst.institution_id,
        role_id=roles["loan_officer"].role_id,
        email="off2.int@meridiancredit.io",
        password_hash=pw,
        full_name="Officer Two",
        is_active=True,
    )
    db.add_all([admin_u, mgr_u, off1_u, off2_u])
    await db.flush()

    def _actor(u: User, role_key: str) -> AuthenticatedActor:
        perms = {"decision:finalize"} if role_key == "manager" else set()
        return AuthenticatedActor(
            user=u,
            role_key=role_key,
            institution_id=inst.institution_id,
            permissions=perms,
            session_id="test-session",
        )

    return (
        inst,
        _actor(admin_u, "admin"),
        _actor(mgr_u, "manager"),
        _actor(off1_u, "loan_officer"),
        _actor(off2_u, "loan_officer"),
    )


async def _make_app(
    db: AsyncSession,
    *,
    inst_id: int,
    code: str,
    officer_id: int | None,
    name: str = "Arjun Nair",
    email: str = "arjun.nair@example.com",
    phone: str = "+1 (555) 234-5678",
    dob: date | None = date(1990, 5, 14),
    address: str = "420 Market St, San Francisco, CA",
    loan_type: str = "Debt Consolidation",
    amount: Decimal = Decimal("20000.00"),
    tenure: int = 36,
    status: str = "Under Review",
    annual_income: Decimal | None = Decimal("120000.00"),
    monthly_income: Decimal | None = Decimal("10000.00"),
    monthly_debt: Decimal | None = Decimal("2000.00"),
    dti: Decimal | None = Decimal("20.00"),
    installment: Decimal | None = Decimal("645.00"),
    int_rate: Decimal | None = Decimal("10.50"),
    employer: str | None = "Pacific Grid Inc.",
    occupation: str | None = "Systems Engineer",
    emp_status: str | None = "Full-Time",
    emp_length: str | None = "6 years",
    submitted_offset_days: int = 0,
) -> LoanApplication:
    sub_at = utc_now() - timedelta(days=submitted_offset_days)
    app = LoanApplication(
        application_code=code,
        institution_id=inst_id,
        applicant_name=name,
        applicant_email=email,
        applicant_phone=phone,
        applicant_dob=dob,
        residential_address=address,
        state_code="CA",
        loan_type=loan_type,
        requested_amount=amount,
        tenure_months=tenure,
        purpose="Synthetic test loan",
        status=status,
        assigned_officer_id=officer_id,
        submitted_at=sub_at,
        created_at=sub_at,
        updated_at=sub_at,
    )
    db.add(app)
    await db.flush()

    if annual_income is not None and monthly_income is not None:
        prof = ApplicantFinancialProfile(
            application_id=app.application_id,
            annual_income=annual_income,
            monthly_income=monthly_income,
            existing_obligations=monthly_debt,
            dti_percent=dti,
            installment=installment,
            int_rate=int_rate,
            employer=employer,
            occupation=occupation,
            employment_status=emp_status,
            employment_length=emp_length,
            fico_range_low=720,
            income_verification_status="Verified",
        )
        db.add(prof)
        await db.flush()
    return app


@pytest.mark.asyncio
async def test_duplicate_applications_documents_and_patterns(db_session: AsyncSession) -> None:
    """Covers Requirements 12.1, 12.2, 12.3, 12.6, 12.8, 12.19."""
    inst, _admin, mgr, off1, _off2 = await _setup_actors(db_session)

    # App 1 & App 2: exact duplicate identity + same loan type/amount + rapid repeat
    app1 = await _make_app(db_session, inst_id=inst.institution_id, code="MC-INT-001", officer_id=off1.user.user_id)
    app2 = await _make_app(
        db_session,
        inst_id=inst.institution_id,
        code="MC-INT-002",
        officer_id=off1.user.user_id,
        email="  ARJUN.NAIR@example.com ",
        phone="15552345678",
    )
    # App 2b: same applicant email, different loan type -> triggers DUP_APP_SAME_APPLICANT
    await _make_app(
        db_session,
        inst_id=inst.institution_id,
        code="MC-INT-002B",
        officer_id=off1.user.user_id,
        loan_type="Home Improvement",
        amount=Decimal("15000.00"),
    )
    # App 3: similar profile (same applicant name/address, slightly different amount, different email & phone)
    app3 = await _make_app(
        db_session,
        inst_id=inst.institution_id,
        code="MC-INT-003",
        officer_id=off1.user.user_id,
        email="arjun.alt@example.com",
        phone="+1 (555) 333-4444",
        amount=Decimal("21000.00"),
    )
    # App 4: unrelated applicant sharing the exact same SHA-256 document checksum
    app4 = await _make_app(
        db_session,
        inst_id=inst.institution_id,
        code="MC-INT-004",
        officer_id=off1.user.user_id,
        name="Elena Vance",
        email="elena.vance@example.com",
        phone="+1 (555) 999-8888",
        address="99 Pine St, Austin, TX",
    )

    shared_sha = hashlib.sha256(b"%PDF-1.4 synthetic-identity-document-bytes").hexdigest()
    # Same-app duplicate checksum + cross-app shared checksum + metadata mismatch (.pdf with image/png)
    db_session.add_all(
        [
            ApplicationDocument(
                application_id=app2.application_id,
                document_name="Government Photo ID",
                original_filename="id_front.pdf",
                mime_type="application/pdf",
                file_size_bytes=1200,
                sha256_checksum=shared_sha,
                created_at=utc_now(),
                verification_status="Verified",
            ),
            ApplicationDocument(
                application_id=app2.application_id,
                document_name="Income Proof (W-2 / Pay Stubs)",
                original_filename="id_copy.pdf",
                mime_type="image/png",  # deliberate metadata mismatch
                file_size_bytes=1200,
                sha256_checksum=shared_sha,
                created_at=utc_now(),
                verification_status="Pending",
            ),
            ApplicationDocument(
                application_id=app4.application_id,
                document_name="Government Photo ID",
                original_filename="elena_id.pdf",
                mime_type="application/pdf",
                file_size_bytes=1200,
                sha256_checksum=shared_sha,
                created_at=utc_now(),
                verification_status="Pending",
            ),
        ]
    )
    await db_session.commit()

    # Run integrity check on app2
    res1 = await run_integrity_check(db_session, app_code=app2.application_code, actor=off1)
    assert res1["overallStatus"] == "Review Required"
    rule_ids = {f["ruleId"] for f in res1["findings"]}

    assert "DUP_APP_EXACT_IDENTITY" in rule_ids
    assert "DUP_APP_SAME_APPLICANT" in rule_ids
    assert "DUP_APP_SIMILAR_PROFILE" in rule_ids
    assert "DUP_DOC_SAME_APP_REPEAT" in rule_ids
    assert "DUP_DOC_CROSS_APP_SHARED" in rule_ids
    assert "DOC_METADATA_MISMATCH" in rule_ids
    assert "PAT_RAPID_REPEAT_SUBMISSIONS" in rule_ids
    assert "PAT_SHARED_DOC_UNRELATED_APPLICANTS" in rule_ids
    assert "PAT_CLUSTER_SHARED_CONTACT_OR_ADDRESS" in rule_ids

    # Ensure classifications never claim "proven fraud"
    for f in res1["findings"]:
        assert f["classification"] in {
            "Confirmed Data Mismatch",
            "Possible Duplicate",
            "Incomplete Record",
            "Unverified Pattern",
        }
        assert "proven fraud" not in f["explanation"].lower()

    # Resolve one finding, then re-run scan -> idempotent: no duplicate rows & Resolved status preserved
    target_f = next(f for f in res1["findings"] if f["ruleId"] == "DOC_METADATA_MISMATCH")
    await resolve_integrity_finding(
        db_session,
        finding_id=target_f["findingId"],
        payload=IntegrityResolutionRequest(
            resolution_reason="Confirmed valid PDF re-exported with wrong browser MIME header."
        ),
        actor=off1,
        as_false_positive=False,
    )

    count_before = len(res1["findings"])
    res2 = await run_integrity_check(db_session, app_code=app2.application_code, actor=mgr)
    assert len(res2["findings"]) == count_before
    re_target = next(f for f in res2["findings"] if f["findingId"] == target_f["findingId"])
    assert re_target["status"] == "Resolved"

    # Verify SQL persistence in integrity_checks & integrity_findings
    checks = (
        await db_session.execute(
            select(IntegrityCheck).where(IntegrityCheck.application_id == app2.application_id)
        )
    ).scalars().all()
    assert len(checks) == 2

    # Clean unused references
    assert app1.application_code == "MC-INT-001"
    assert app3.application_code == "MC-INT-003"


@pytest.mark.asyncio
async def test_financial_employment_normalization_and_missing_data(db_session: AsyncSession) -> None:
    """Covers Requirements 12.4, 12.5, 12.6 (financial conflicts), 12.7 (missing data)."""
    inst, _admin, _mgr, off1, _off2 = await _setup_actors(db_session)

    # Base application
    await _make_app(
        db_session,
        inst_id=inst.institution_id,
        code="MC-FIN-001",
        officer_id=off1.user.user_id,
        name="Priya Sharma",
        email="priya.sharma@example.com",
        phone="+1 555 111 2222",
        employer="Pacific Grid Inc.",
        occupation="Data Architect",
        annual_income=Decimal("120000.00"),
    )

    # Harmless capitalization / spacing / suffix variation must NOT trigger employer mismatch
    app_norm = await _make_app(
        db_session,
        inst_id=inst.institution_id,
        code="MC-FIN-002",
        officer_id=off1.user.user_id,
        name="Priya Sharma",
        email="priya.sharma@example.com",
        phone="+1 555 111 2222",
        employer="  pacific   grid  ",
        occupation="data architect",
        annual_income=Decimal("120000.00"),
    )
    await db_session.commit()
    res_norm = await run_integrity_check(db_session, app_code=app_norm.application_code, actor=off1)
    norm_rules = {f["ruleId"] for f in res_norm["findings"]}
    assert "EMP_CROSS_APP_EMPLOYER_MISMATCH" not in norm_rules
    assert "PAT_REPEATED_FINANCIAL_CONFLICTS" not in norm_rules

    # Conflicting financial, employment, age-vs-tenure, shared contact with different name, >25% income discrepancy
    app_bad = await _make_app(
        db_session,
        inst_id=inst.institution_id,
        code="MC-FIN-003",
        officer_id=off1.user.user_id,
        name="Different Person Name",
        email="priya.sharma@example.com",
        phone="+1 555 111 2222",
        dob=date(2005, 1, 1),
        amount=Decimal("20000.00"),
        tenure=36,
        annual_income=Decimal("60000.00"),  # >25% diff from 120k AND mismatches monthly_income 8000*12=96k
        monthly_income=Decimal("8000.00"),
        monthly_debt=Decimal("4000.00"),  # implied DTI 50% vs declared 15%
        dti=Decimal("15.00"),
        installment=Decimal("150.00"),  # far below principal/tenure minimum
        employer="Completely Different Corp",
        occupation="Sales Director",
        emp_status="Unemployed",
        emp_length="10+ years",
    )
    await db_session.commit()
    res_bad = await run_integrity_check(db_session, app_code=app_bad.application_code, actor=off1)
    bad_rules = {f["ruleId"] for f in res_bad["findings"]}
    assert "FIN_ANNUAL_MONTHLY_MISMATCH" in bad_rules
    assert "FIN_DTI_OBLIGATION_MISMATCH" in bad_rules
    assert "FIN_INSTALLMENT_AMOUNT_INCONSISTENT" in bad_rules
    assert "EMP_SHARED_CONTACT_DIFF_NAME" in bad_rules
    assert "EMP_CROSS_APP_EMPLOYER_MISMATCH" in bad_rules
    assert "EMP_LENGTH_CONFLICT" in bad_rules
    assert "PAT_REPEATED_FINANCIAL_CONFLICTS" in bad_rules

    # Missing data -> Informational / Incomplete Record + explicit unavailableChecks (never fabricated)
    app_missing = await _make_app(
        db_session,
        inst_id=inst.institution_id,
        code="MC-FIN-004",
        officer_id=off1.user.user_id,
        name="Incomplete Applicant",
        email="incomplete.test@example.com",
        phone="",
        dob=None,
        address="",
        annual_income=None,
        monthly_income=None,
        monthly_debt=None,
        dti=None,
        installment=None,
        employer=None,
        occupation=None,
        emp_length=None,
    )
    await db_session.commit()
    res_miss = await run_integrity_check(db_session, app_code=app_missing.application_code, actor=off1)
    assert res_miss["overallStatus"] == "Information Unavailable"
    assert len(res_miss["unavailableChecks"]) >= 1
    miss_finding = next(f for f in res_miss["findings"] if f["ruleId"] == "FIN_MANDATORY_INCOMPLETE")
    assert miss_finding["severity"] == "Informational"
    assert miss_finding["classification"] == "Incomplete Record"


@pytest.mark.asyncio
async def test_workflow_rbac_audit_acknowledgement_and_reports(db_session: AsyncSession) -> None:
    """Covers Requirements 12.9 through 12.18 (Review, Resolve, False Positive, Reopen, RBAC, Audit, Manager Ack, Reports, CSV)."""
    inst, admin, mgr, off1, off2 = await _setup_actors(db_session)

    app_a = await _make_app(
        db_session,
        inst_id=inst.institution_id,
        code="MC-GOV-001",
        officer_id=off1.user.user_id,
        name="=HYPERLINK(\"http://evil\",\"Gov Applicant\")",
        email="gov.applicant@example.com",
        annual_income=Decimal("100000.00"),
        monthly_income=Decimal("5000.00"),  # triggers High FIN_ANNUAL_MONTHLY_MISMATCH
        status="Ready for Decision Review",
    )
    await db_session.commit()

    # Unassigned officer (off2) MUST be rejected with 403
    with pytest.raises(HTTPException) as exc_off2:
        await run_integrity_check(db_session, app_code=app_a.application_code, actor=off2)
    assert exc_off2.value.status_code == 403

    # Assigned officer (off1) runs check
    summary = await run_integrity_check(db_session, app_code=app_a.application_code, actor=off1)
    assert summary["counts"]["unresolvedHighOrMedium"] >= 1
    finding = summary["findings"][0]
    fid = finding["findingId"]

    # Unassigned officer cannot read or review finding
    with pytest.raises(HTTPException) as exc_read:
        await get_application_integrity_summary(db_session, app_code=app_a.application_code, actor=off2)
    assert exc_read.value.status_code == 403

    # Officer adds review comment -> Under Review
    reviewed = await review_integrity_finding(
        db_session,
        finding_id=fid,
        payload=IntegrityReviewRequest(
            comment="Requested updated W-2 and latest two pay stubs from applicant.",
            status="Under Review",
        ),
        actor=off1,
    )
    assert reviewed["finding"]["status"] == "Under Review"
    assert len(reviewed["finding"]["reviews"]) == 1

    # Officer marks False Positive with mandatory reason
    fp = await resolve_integrity_finding(
        db_session,
        finding_id=fid,
        payload=IntegrityResolutionRequest(
            resolution_reason="Annual income includes verified annual bonus paid in Q4."
        ),
        actor=off1,
        as_false_positive=True,
    )
    assert fp["finding"]["status"] == "False Positive"

    # Loan Officer CANNOT reopen a finding (403)
    with pytest.raises(HTTPException) as exc_reopen_off:
        await reopen_integrity_finding(
            db_session,
            finding_id=fid,
            payload=IntegrityResolutionRequest(resolution_reason="Attempting unauthorized reopen."),
            actor=off1,
        )
    assert exc_reopen_off.value.status_code == 403

    # Credit Manager CAN reopen the finding
    reopened = await reopen_integrity_finding(
        db_session,
        finding_id=fid,
        payload=IntegrityResolutionRequest(resolution_reason="Reopening pending bonus verification letter."),
        actor=mgr,
    )
    assert reopened["finding"]["status"] == "Open"
    assert len(reopened["finding"]["reviews"]) == 3

    # Admin rule configuration: Officer & Manager rejected (403), Admin succeeds
    with pytest.raises(HTTPException) as exc_rule_mgr:
        await update_integrity_rule(
            db_session,
            rule_id="PAT_RAPID_REPEAT_SUBMISSIONS",
            payload=IntegrityRuleConfigUpdateRequest(window_days=14),
            actor=mgr,
        )
    assert exc_rule_mgr.value.status_code == 403

    rules_list = await list_integrity_rules(db_session, actor=admin)
    assert len(rules_list["items"]) >= 15
    updated_rule = await update_integrity_rule(
        db_session,
        rule_id="PAT_RAPID_REPEAT_SUBMISSIONS",
        payload=IntegrityRuleConfigUpdateRequest(window_days=14, is_enabled=True),
        actor=admin,
    )
    assert updated_rule["rule"]["window_days"] == 14

    # Admin CANNOT finalize lending decisions (403)
    with pytest.raises(HTTPException) as exc_admin_dec:
        await submit_manager_decision(
            db_session,
            app_code=app_a.application_code,
            payload=DecisionSubmitRequest(
                outcome="Approved",
                reason_code="Strong credit profile",
                rationale="Admin should never be allowed to finalize credit decisions.",
                warnings_acknowledged=True,
                confirmed=True,
            ),
            actor=admin,
        )
    assert exc_admin_dec.value.status_code == 403

    # Manager finalizing WITHOUT acknowledging unresolved High/Medium finding -> 422 WARNING_ACK_REQUIRED
    with pytest.raises(HTTPException) as exc_ack:
        await submit_manager_decision(
            db_session,
            app_code=app_a.application_code,
            payload=DecisionSubmitRequest(
                outcome="Approved",
                reason_code="Strong credit profile",
                rationale="Trying to approve without acknowledging open High integrity finding.",
                warnings_acknowledged=False,
                confirmed=True,
            ),
            actor=mgr,
        )
    assert exc_ack.value.status_code == 422
    assert exc_ack.value.detail["code"] == "WARNING_ACK_REQUIRED"

    # Manager finalizing WITH warnings_acknowledged=True -> succeeds & logs INTEGRITY_MANAGER_ACKNOWLEDGED
    dec_res = await submit_manager_decision(
        db_session,
        app_code=app_a.application_code,
        payload=DecisionSubmitRequest(
            outcome="Approved",
            reason_code="Strong credit profile",
            rationale="Reviewed bonus documentation and explicitly acknowledged open integrity warning.",
            warnings_acknowledged=True,
            confirmed=True,
        ),
        actor=mgr,
    )
    assert dec_res["status"] == "Approved"

    # Verify Audit Logs cover all required INTEGRITY_* events
    audit_events = set(
        (await db_session.execute(select(AuditLog.event_type))).scalars().all()
    )
    for expected_evt in [
        "INTEGRITY_CHECK_STARTED",
        "INTEGRITY_CHECK_COMPLETED",
        "INTEGRITY_FINDING_CREATED",
        "INTEGRITY_FINDING_UPDATED",
        "INTEGRITY_FINDING_FALSE_POSITIVE",
        "INTEGRITY_FINDING_REOPENED",
        "INTEGRITY_MANAGER_ACKNOWLEDGED",
        "INTEGRITY_RULE_CONFIGURED",
    ]:
        assert expected_evt in audit_events

    # Verify IntegrityReview immutable history includes MANAGER_ACKNOWLEDGED
    review_actions = set(
        (
            await db_session.execute(
                select(IntegrityReview.action).where(IntegrityReview.finding_id == fid)
            )
        ).scalars().all()
    )
    assert "MANAGER_ACKNOWLEDGED" in review_actions

    # Reports & CSV formula injection neutralization
    report = await build_integrity_report(db_session, actor=mgr, severity="High")
    assert report["summary"]["totalChecks"] == 1
    assert report["summary"]["openFindings"] >= 1
    assert report["bySeverity"]["High"] >= 1
    csv_out = render_integrity_csv(report)
    assert "'=HYPERLINK" in csv_out

    # Officer2 report is scoped to assigned only (0 findings)
    off2_report = await build_integrity_report(db_session, actor=off2)
    assert off2_report["summary"]["totalChecks"] == 0
    assert off2_report["findings"] == []
