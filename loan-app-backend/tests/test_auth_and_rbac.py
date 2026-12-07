"""Argon2id Auth, Refresh Rotation, Session Revocation, RBAC & Maker-Checker Tests (Phase 5.2)."""

from __future__ import annotations

from decimal import Decimal
import secrets

from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

from app.core.config import Settings
from app.core.database import utc_now
from app.core.rbac import (
    assert_application_read_access,
    assert_application_write_access,
    enforce_maker_checker,
    get_current_actor,
)
from app.core.security import hash_password, verify_password
from app.models.applications import ApplicationDocument, LoanApplication
from app.models.identity import Institution, User
from app.services.auth_service import authenticate_user, revoke_session, rotate_refresh_session
from app.services.seed_service import seed_roles_and_permissions


def _dummy_request() -> Request:
    return Request({"type": "http", "headers": [], "method": "GET", "path": "/"})


@pytest.mark.asyncio
async def test_argon2id_hashing_login_rotation_lockout_and_logout(
    db_session: AsyncSession, test_settings: Settings
) -> None:
    roles, _ = await seed_roles_and_permissions(db_session)
    inst = Institution(code="AUTH_INST", name="Auth Institution", status="Active")
    db_session.add(inst)
    await db_session.flush()

    raw_pw = f"Mgr!{secrets.token_hex(6)}Aa"
    pw_hash = hash_password(raw_pw)
    assert pw_hash.startswith("$argon2id$")
    assert verify_password(raw_pw, pw_hash) is True
    assert verify_password("WrongPassword123", pw_hash) is False

    mgr = User(
        institution_id=inst.institution_id,
        role_id=roles["manager"].role_id,
        email="mgr.auth@meridiancredit.io",
        password_hash=pw_hash,
        full_name="Auth Manager",
        is_active=True,
    )
    db_session.add(mgr)
    await db_session.commit()

    # 1. Valid Login -> JWT access token + refresh secret
    tok_res, refresh_1 = await authenticate_user(
        db_session,
        email="mgr.auth@meridiancredit.io",
        password=raw_pw,
        ip_address="127.0.0.1",
        settings=test_settings,
    )
    assert tok_res.user.role == "manager"
    assert "decision:finalize" in tok_res.user.permissions

    actor = await get_current_actor(
        _dummy_request(),
        credentials=HTTPAuthorizationCredentials(scheme="Bearer", credentials=tok_res.access_token),
        db=db_session,
        settings=test_settings,
    )
    assert actor.user.user_id == mgr.user_id
    assert actor.role_key == "manager"

    # 2. Refresh rotation issues new session and revokes old refresh hash
    tok_res_2, refresh_2 = await rotate_refresh_session(
        db_session,
        raw_refresh_token=refresh_1,
        ip_address="127.0.0.1",
        settings=test_settings,
    )
    assert refresh_2 != refresh_1

    # Replaying refresh_1 must detect reuse and revoke active family!
    with pytest.raises(HTTPException) as replay_exc:
        await rotate_refresh_session(
            db_session,
            raw_refresh_token=refresh_1,
            ip_address="127.0.0.1",
            settings=test_settings,
        )
    assert replay_exc.value.status_code == 401

    # Because replay revoked the family, tok_res_2's session is also rejected immediately
    with pytest.raises(HTTPException) as revoked_exc:
        await get_current_actor(
            _dummy_request(),
            credentials=HTTPAuthorizationCredentials(
                scheme="Bearer", credentials=tok_res_2.access_token
            ),
            db=db_session,
            settings=test_settings,
        )
    assert revoked_exc.value.status_code == 401

    # 3. Fresh login + Logout revokes session immediately
    tok_res_3, refresh_3 = await authenticate_user(
        db_session, email="mgr.auth@meridiancredit.io", password=raw_pw, settings=test_settings
    )
    assert await revoke_session(db_session, raw_refresh_token=refresh_3) is True
    with pytest.raises(HTTPException) as after_logout:
        await get_current_actor(
            _dummy_request(),
            credentials=HTTPAuthorizationCredentials(
                scheme="Bearer", credentials=tok_res_3.access_token
            ),
            db=db_session,
            settings=test_settings,
        )
    assert after_logout.value.status_code == 401

    # 4. Failed login lockout enforcement after max_failed_login_attempts
    for _ in range(test_settings.max_failed_login_attempts):
        with pytest.raises(HTTPException) as fail_exc:
            await authenticate_user(
                db_session,
                email="mgr.auth@meridiancredit.io",
                password="BadPassword999",
                settings=test_settings,
            )
        assert fail_exc.value.status_code == 401

    # Even valid password is locked out (`403`) until locked_until expires
    with pytest.raises(HTTPException) as lock_exc:
        await authenticate_user(
            db_session,
            email="mgr.auth@meridiancredit.io",
            password=raw_pw,
            settings=test_settings,
        )
    assert lock_exc.value.status_code == 403


@pytest.mark.asyncio
async def test_three_roles_institution_isolation_and_strict_maker_checker(
    db_session: AsyncSession, test_settings: Settings
) -> None:
    roles, _ = await seed_roles_and_permissions(db_session)
    inst_a = Institution(code="INST_A", name="Meridian North", status="Active")
    inst_b = Institution(code="INST_B", name="Other Bank", status="Active")
    db_session.add_all([inst_a, inst_b])
    await db_session.flush()

    pw = hash_password(f"RoleTest!{secrets.token_hex(6)}")
    users_a = {
        rk: User(
            institution_id=inst_a.institution_id,
            role_id=roles[rk].role_id,
            email=f"{rk}.a@meridiancredit.io",
            password_hash=pw,
            full_name=f"{rk} A",
            is_active=True,
        )
        for rk in ["admin", "manager", "loan_officer"]
    }
    manager_2 = User(
        institution_id=inst_a.institution_id,
        role_id=roles["manager"].role_id,
        email="manager2.a@meridiancredit.io",
        password_hash=pw,
        full_name="Second Manager A",
        is_active=True,
    )
    other_officer = User(
        institution_id=inst_a.institution_id,
        role_id=roles["loan_officer"].role_id,
        email="officer2.a@meridiancredit.io",
        password_hash=pw,
        full_name="Officer Two A",
        is_active=True,
    )
    inst_b_mgr = User(
        institution_id=inst_b.institution_id,
        role_id=roles["manager"].role_id,
        email="mgr.b@otherbank.io",
        password_hash=pw,
        full_name="Manager B",
        is_active=True,
    )
    db_session.add_all([*users_a.values(), manager_2, other_officer, inst_b_mgr])
    await db_session.commit()

    raw_pw = f"RbacCheck!{secrets.token_hex(6)}"
    shared_hash = hash_password(raw_pw)
    for u in [*users_a.values(), manager_2, other_officer, inst_b_mgr]:
        u.password_hash = shared_hash
    await db_session.commit()

    actors = {}
    for key, u in {**users_a, "manager_2": manager_2, "other_officer": other_officer, "inst_b_mgr": inst_b_mgr}.items():
        tok, _ = await authenticate_user(db_session, email=u.email, password=raw_pw, settings=test_settings)
        actors[key] = await get_current_actor(
            _dummy_request(),
            credentials=HTTPAuthorizationCredentials(scheme="Bearer", credentials=tok.access_token),
            db=db_session,
            settings=test_settings,
        )

    # Application created by manager_1 (NOT officer!), assigned to loan_officer A,
    # with doc verified by manager_2 (NOT loan_officer A!)
    app = LoanApplication(
        application_code="MC-RBAC-100",
        institution_id=inst_a.institution_id,
        created_by_user_id=users_a["manager"].user_id,
        applicant_user_id=None,
        assigned_officer_id=users_a["loan_officer"].user_id,
        applicant_name="Borrower A",
        applicant_email="borrower.a@example.com",
        state_code="CA",
        loan_type="Debt Consolidation",
        requested_amount=Decimal("15000.00"),
        tenure_months=36,
        purpose="RBAC & Maker-Checker test",
        status="Ready for Decision Review",
    )
    db_session.add(app)
    await db_session.flush()

    doc_verified_by_mgr2 = ApplicationDocument(
        application_id=app.application_id,
        document_name="Government Photo ID",
        is_required=True,
        verification_status="Verified",
        verified_by_user_id=manager_2.user_id,
        verified_at=utc_now(),
    )
    db_session.add(doc_verified_by_mgr2)
    await db_session.commit()

    # Read access checks across all 3 primary roles + cross-tenant
    assert_application_read_access(actors["admin"], app)
    assert_application_read_access(actors["manager"], app)
    assert_application_read_access(actors["loan_officer"], app)  # assigned

    with pytest.raises(HTTPException) as exc_other_off:
        assert_application_read_access(actors["other_officer"], app)
    assert exc_other_off.value.status_code == 403

    with pytest.raises(HTTPException) as exc_cross_inst:
        assert_application_read_access(actors["inst_b_mgr"], app)
    assert exc_cross_inst.value.status_code == 404

    # Admin write/decision must fail cleanly
    with pytest.raises(HTTPException) as exc_admin_write:
        assert_application_write_access(actors["admin"], app, allowed_roles={"manager", "loan_officer"})
    assert exc_admin_write.value.status_code == 403

    # Admin and Loan Officer must NEVER finalize decisions
    for forbidden in ("admin", "loan_officer"):
        with pytest.raises(HTTPException) as exc_role:
            enforce_maker_checker(actors[forbidden], app, [doc_verified_by_mgr2])
        assert exc_role.value.status_code == 403

    # Maker-Checker Case 1: manager_1 was actual CREATOR (`created_by_user_id`), even though assigned_officer is loan_officer -> BLOCKED!
    with pytest.raises(HTTPException) as exc_creator:
        enforce_maker_checker(actors["manager"], app, [doc_verified_by_mgr2])
    assert "creator" in exc_creator.value.detail.lower()

    # Maker-Checker Case 2: manager_2 actually VERIFIED a document (`verified_by_user_id`), even though assigned_officer is loan_officer -> BLOCKED!
    with pytest.raises(HTTPException) as exc_verifier:
        enforce_maker_checker(actors["manager_2"], app, [doc_verified_by_mgr2])
    assert "verified" in exc_verifier.value.detail.lower()

    # Maker-Checker Case 3: Clean independent manager_2 succeeds when documents were verified by loan_officer!
    doc_verified_by_mgr2.verified_by_user_id = users_a["loan_officer"].user_id
    enforce_maker_checker(actors["manager_2"], app, [doc_verified_by_mgr2])
