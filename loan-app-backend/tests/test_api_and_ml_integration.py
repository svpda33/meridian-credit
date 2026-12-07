"""Phase 5.4–5.5 ML Payload Contract, CSV Safety, Route Coverage & MySQL Endpoint Tests."""

from __future__ import annotations

from decimal import Decimal
import secrets

from fastapi import HTTPException
from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from pydantic import ValidationError

from app.core.config import Settings
from app.core.rbac import ROLE_PERMISSION_MAP, AuthenticatedActor
from app.main import create_app
from app.models.applications import ApplicantFinancialProfile, LoanApplication
from app.models.identity import User
from app.schemas.domain import (
    CreateUserRequest,
    Stage1SimulationRequest,
    Stage2PredictionRunRequest,
    Stage2SimulationRequest,
)
from app.services import ml_client_service
from app.services.ml_client_service import (
    build_stage1_payload,
    build_stage2_payload,
    simulate_stage1_scenario,
    simulate_stage2_scenario,
)
from app.services.reports_service import get_academic_evaluation_summary, sanitize_csv_cell


def test_ml_stage1_exact_4_fields_and_stage2_strict_24_fields_without_fabrication() -> None:
    app = LoanApplication(
        application_code="MC-ML-1",
        institution_id=1,
        applicant_name="ML Test",
        applicant_email="ml@example.com",
        state_code="CA",
        loan_type="Debt Consolidation",
        requested_amount=Decimal("15000.00"),
        tenure_months=36,
        purpose="Consolidate cards",
        status="Under Review",
    )
    prof = ApplicantFinancialProfile(
        application_id=1,
        employment_length="8 years",
        annual_income=Decimal("108000.00"),
        monthly_income=Decimal("9000.00"),
        dti_percent=Decimal("16.40"),
        fico_range_low=735,
        credit_age_years=Decimal("11.40"),
        open_accounts=10,
        total_accounts=22,
        revolving_balance=Decimal("8400.00"),
        revolving_util=Decimal("21.50"),
        delinq_2yrs=0,
        inq_last_6mths=0,
        home_ownership="MORTGAGE",
        income_verification_status="Verified",
    )

    s1 = build_stage1_payload(app, prof)
    assert set(s1.keys()) == {"loan_amount", "dti_percent", "employment_length", "state"}
    assert s1 == {
        "loan_amount": 15000.0,
        "dti_percent": 16.4,
        "employment_length": "8 years",
        "state": "CA",
    }

    # Missing the 7 Stage 2 fields MUST fail cleanly with 422 STAGE2_MISSING_FEATURES (no fabrication!)
    with pytest.raises(HTTPException) as exc:
        build_stage2_payload(app, prof)
    assert exc.value.status_code == 422
    assert exc.value.detail["code"] == "STAGE2_MISSING_FEATURES"
    assert set(exc.value.detail["missing_fields"]) == {
        "int_rate",
        "installment",
        "pub_rec",
        "application_type",
        "sub_grade",
    }

    # With all required 24 features supplied explicitly, Stage 2 payload matches loan-risk-api contract exactly
    s2 = build_stage2_payload(
        app,
        prof,
        Stage2PredictionRunRequest(
            int_rate=11.49,
            installment=494.55,
            pub_rec=0,
            mort_acc=2,
            total_rev_hi_lim=39000.0,
            application_type="Individual",
            sub_grade="B3",
        ),
    )
    assert len(s2) == 24
    assert s2["term"] == "36 months"
    assert s2["purpose"] == "debt_consolidation"
    assert s2["addr_state"] == "CA"


def test_csv_sanitization_and_openapi_route_surface() -> None:
    assert sanitize_csv_cell("=2+3") == "'=2+3"
    assert sanitize_csv_cell("+cmd") == "'+cmd"
    assert sanitize_csv_cell("-formula") == "'-formula"
    assert sanitize_csv_cell("@SUM(A1)") == "'@SUM(A1)"
    assert sanitize_csv_cell('a, "b"') == '"a, ""b"""'

    app = create_app()
    paths = {r.path for r in app.routes}
    expected = {
        "/health",
        "/api/v1/auth/login",
        "/api/v1/auth/refresh",
        "/api/v1/auth/logout",
        "/api/v1/auth/me",
        "/api/v1/applications",
        "/api/v1/applications/{app_code}",
        "/api/v1/applications/{app_code}/assignment",
        "/api/v1/applications/{app_code}/status",
        "/api/v1/applications/{app_code}/notes",
        "/api/v1/applications/{app_code}/financial-profile",
        "/api/v1/applications/{app_code}/documents/{document_id}/upload",
        "/api/v1/applications/{app_code}/documents/{document_id}/download",
        "/api/v1/applications/{app_code}/documents/{document_id}",
        "/api/v1/database/overview",
        "/api/v1/database/explorer/{entity}",
        "/api/v1/institutions/current",
        "/api/v1/applications/{app_code}/predictions/stage1",
        "/api/v1/applications/{app_code}/predictions/stage2",
        "/api/v1/applications/{app_code}/simulate/stage1",
        "/api/v1/applications/{app_code}/simulate/stage2",
        "/api/v1/applications/{app_code}/decisions",
        "/api/v1/decisions/queue",
        "/api/v1/overview/snapshot",
        "/api/v1/reports/academic-evaluation",
        "/api/v1/reports/snapshot",
        "/api/v1/reports/export.csv",
        "/api/v1/reports/officers.csv",
        "/api/v1/audit",
        "/api/v1/notifications",
        "/api/v1/notifications/{notification_id}/read",
        "/api/v1/notifications/read-all",
        "/api/v1/users/officers",
        "/api/v1/users",
        "/api/v1/users/{user_id}",
    }
    assert expected.issubset(paths)

    # Confirm user creation strictly accepts only the 3 primary roles
    for removed_role in ("auditor", "applicant"):
        with pytest.raises(ValidationError):
            CreateUserRequest(
                email="removed@meridiancredit.io",
                full_name="Removed Role",
                password="StrongPassword!123",
                role_key=removed_role,  # type: ignore[arg-type]
            )

    # Confirm verified notebook academic evaluation metrics are grounded & complete
    acad = get_academic_evaluation_summary()
    assert acad["isOperationalPortfolioData"] is False
    assert len(acad["tasks"]) == 2
    assert acad["tasks"][0]["rocAuc"] == 0.9463
    assert acad["tasks"][0]["selectedCost"]["totalCostInr"] == 4146000
    assert acad["tasks"][1]["rocAuc"] == 0.7061
    assert len(acad["fairnessEvaluation"]["subgroups"]) == 5


@pytest.mark.asyncio
async def test_stateless_what_if_simulator_safeguards_and_rbac(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify What-If Simulator never mutates records, rejects incomplete Stage 2, and enforces 3-role RBAC."""
    app = LoanApplication(
        application_code="MC-SIM-1",
        institution_id=1,
        assigned_officer_id=12,
        applicant_name="Sim Borrower",
        applicant_email="sim@example.com",
        state_code="CA",
        loan_type="Debt Consolidation",
        requested_amount=Decimal("15000.00"),
        tenure_months=36,
        purpose="Test simulation",
        status="Under Review",
    )
    prof = ApplicantFinancialProfile(
        application_id=1,
        employment_length="5 years",
        annual_income=Decimal("90000.00"),
        monthly_income=Decimal("7500.00"),
        dti_percent=Decimal("18.00"),
        fico_range_low=720,
        credit_age_years=Decimal("8.00"),
        open_accounts=8,
        total_accounts=16,
        revolving_balance=Decimal("5200.00"),
        revolving_util=Decimal("24.00"),
        delinq_2yrs=0,
        inq_last_6mths=0,
        home_ownership="RENT",
        income_verification_status="Verified",
    )

    class _ReadOnlySession:
        def add(self, *_a, **_k):  # pragma: no cover - must never be called
            raise AssertionError("Simulator must NEVER write rows to DB session")

        async def commit(self):  # pragma: no cover
            raise AssertionError("Simulator must NEVER commit to DB")

    async def _fake_load(_db, _code):
        return app, prof

    async def _fake_post(_url, payload):
        # Deterministic probability reflecting lower DTI -> higher acceptance proxy
        if "dti_percent" in payload:
            prob = 0.85 if float(payload["dti_percent"] or 0) <= 12.0 else 0.72
            return {
                "stage": "stage1",
                "predicted_class": 1 if prob >= 0.80 else 0,
                "predicted_label": "Accepted Proxy (>=0.80)" if prob >= 0.80 else "Below Threshold",
                "probabilities": {"accepted_1": prob, "rejected_0": round(1 - prob, 4)},
                "threshold": 0.80,
            }, 42
        return {
            "stage": "stage2",
            "predicted_class": 0,
            "predicted_label": "Low Default Risk",
            "probabilities": {"charged_off_or_default_1": 0.19, "fully_paid_0": 0.81},
            "threshold": 0.30,
        }, 55

    monkeypatch.setattr(ml_client_service, "_load_app_and_profile", _fake_load)
    monkeypatch.setattr(ml_client_service, "_post_ml_with_retry", _fake_post)

    def _actor(uid: int, role: str) -> AuthenticatedActor:
        return AuthenticatedActor(
            user=User(user_id=uid, institution_id=1, role_id=1, email=f"{role}@m.io", password_hash="h", full_name=role),
            role_key=role,
            institution_id=1,
            session_id="s",
            permissions=frozenset(ROLE_PERMISSION_MAP[role]),
        )

    db_ro = _ReadOnlySession()  # type: ignore[assignment]
    # Admin cannot run simulations
    with pytest.raises(HTTPException) as exc_admin:
        await simulate_stage1_scenario(db_ro, app_code="MC-SIM-1", actor=_actor(99, "admin"), req=Stage1SimulationRequest(dti_percent=10.0))
    assert exc_admin.value.status_code == 403

    # Unassigned officer blocked
    with pytest.raises(HTTPException) as exc_unassigned:
        await simulate_stage1_scenario(db_ro, app_code="MC-SIM-1", actor=_actor(98, "loan_officer"), req=Stage1SimulationRequest(dti_percent=10.0))
    assert exc_unassigned.value.status_code == 403

    # Assigned loan officer succeeds statelessly
    res1 = await simulate_stage1_scenario(
        db_ro,
        app_code="MC-SIM-1",
        actor=_actor(12, "loan_officer"),
        req=Stage1SimulationRequest(dti_percent=10.0),
    )
    assert res1["is_hypothetical"] is True
    assert res1["persisted"] is False
    assert res1["baseline"]["probability"] == 0.72
    assert res1["hypothetical"]["probability"] == 0.85
    assert res1["probability_delta"] == 0.13
    assert res1["changed_fields"] == ["dti_percent"]
    assert float(prof.dti_percent) == 18.0  # Baseline unchanged!

    # Stage 2 simulation refuses cleanly when 24 required inputs are incomplete
    with pytest.raises(HTTPException) as exc_s2:
        await simulate_stage2_scenario(db_ro, app_code="MC-SIM-1", actor=_actor(12, "loan_officer"), req=Stage2SimulationRequest(dti=12.0))
    assert exc_s2.value.status_code == 422
    assert exc_s2.value.detail["code"] == "STAGE2_MISSING_FEATURES"


@pytest.mark.asyncio
async def test_live_render_ml_api_contract_preserved() -> None:
    """Verify existing Render ML service contract without modifying or redeploying it."""
    url = "https://loan-risk-api-g7ij.onrender.com"
    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            health = await client.get(f"{url}/health")
            if health.status_code != 200:
                pytest.skip(f"Render ML service returned HTTP {health.status_code}")
            data = health.json()
            assert data.get("status") == "ok"
            s1 = await client.post(
                f"{url}/predict/stage1",
                json={
                    "loan_amount": 15000.0,
                    "dti_percent": 16.4,
                    "employment_length": "8 years",
                    "state": "CA",
                },
            )
            assert s1.status_code == 200
            body = s1.json()
            assert body["stage"] == "stage1"
            assert body["threshold"] == 0.80

            # Live Stage 2 check with genuine complete 24-feature valid payload
            s2_valid = await client.post(
                f"{url}/predict/stage2",
                json={
                    "loan_amnt": 15000.0,
                    "int_rate": 11.49,
                    "annual_inc": 108000.0,
                    "dti": 16.4,
                    "delinq_2yrs": 0,
                    "fico_range_low": 735.0,
                    "inq_last_6mths": 0,
                    "open_acc": 10,
                    "pub_rec": 0,
                    "revol_bal": 8400.0,
                    "revol_util": 21.5,
                    "total_acc": 22,
                    "installment": 494.55,
                    "credit_age_years": 11.4,
                    "mort_acc": 2,
                    "total_rev_hi_lim": 39000.0,
                    "term": "36 months",
                    "emp_length": "8 years",
                    "home_ownership": "MORTGAGE",
                    "verification_status": "Verified",
                    "purpose": "debt_consolidation",
                    "addr_state": "CA",
                    "application_type": "Individual",
                    "sub_grade": "B3",
                },
            )
            assert s2_valid.status_code == 200
            s2_body = s2_valid.json()
            assert s2_body["stage"] == "stage2"
            assert s2_body["threshold"] == 0.30

            # Invalid extra/missing field check on Stage 2 returns strict HTTP 422
            s2_invalid = await client.post(
                f"{url}/predict/stage2",
                json={"loan_amnt": 15000.0},
            )
            assert s2_invalid.status_code == 422
    except httpx.HTTPError as exc:
        pytest.skip(f"Render ML service unreachable in offline/sandbox run: {exc}")


@pytest.mark.asyncio
async def test_end_to_end_mysql_api_workflow(
    db_session: AsyncSession, test_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Full HTTP integration test across Auth, Applications, Docs, Decisions & Reports against live MySQL 8."""
    from app.services.seed_service import seed_demo_dataset

    dev_pw = f"E2ETest!{secrets.token_hex(6)}"
    await seed_demo_dataset(
        db_session, activate_dev_accounts=True, dev_seed_password=dev_pw, settings=test_settings
    )

    monkeypatch.setenv("DATABASE_URL", test_settings.require_database_url())
    monkeypatch.setenv("JWT_SECRET_KEY", test_settings.require_jwt_secret())
    monkeypatch.setenv("COOKIE_SECURE", "false")
    from app.core.config import get_settings

    get_settings.cache_clear()
    fastapi_app = create_app()

    with TestClient(fastapi_app) as client:
        # 1. Manager logs in
        login_res = client.post(
            "/api/v1/auth/login",
            json={"email": "manager@meridiancredit.io", "password": dev_pw},
        )
        assert login_res.status_code == 200
        mgr_hdrs = {"Authorization": f"Bearer {login_res.json()['access_token']}"}

        # 2. Reports snapshot matches 14 seeded records
        rep = client.get("/api/v1/reports/snapshot", headers=mgr_hdrs)
        assert rep.status_code == 200
        assert rep.json()["portfolio"]["totalApplications"] == 14

        # 3. Stage 2 ML prediction & Stage 2 simulation without 24 features both return 422 STAGE2_MISSING_FEATURES
        s2_fail = client.post(
            "/api/v1/applications/MC-2026-1047/predictions/stage2",
            headers=mgr_hdrs,
            json={"persist": False},
        )
        assert s2_fail.status_code == 422
        assert s2_fail.json()["detail"]["code"] == "STAGE2_MISSING_FEATURES"
        assert s2_fail.json()["detail"]["missing_fields"] == [
            "int_rate",
            "installment",
            "pub_rec",
            "application_type",
            "sub_grade",
        ]

        sim2_fail = client.post(
            "/api/v1/applications/MC-2026-1047/simulate/stage2",
            headers=mgr_hdrs,
            json={"dti": 15.0},
        )
        assert sim2_fail.status_code == 422
        assert sim2_fail.json()["detail"]["code"] == "STAGE2_MISSING_FEATURES"
        assert sim2_fail.json()["detail"]["missing_fields"] == [
            "int_rate",
            "installment",
            "pub_rec",
            "application_type",
            "sub_grade",
        ]

        # 4. Manager approves MC-2026-1047 (verified by Ananya Rao, created by Applicant)
        dec = client.post(
            "/api/v1/applications/MC-2026-1047/decisions",
            headers=mgr_hdrs,
            json={
                "outcome": "Approved",
                "reason_code": "Strong Repayment Capacity & Clean Credit Profile",
                "rationale": "Verified docs and clean DTI/FICO profile approved in integration test.",
                "confirmed": True,
                "warnings_acknowledged": False,
                "expected_version": 1,
            },
        )
        assert dec.status_code == 200
        assert dec.json()["application"]["status"] == "Approved"

        # 5. CSV export reflects updated 14 rows & Loan Officer vs Manager RBAC
        csv_res = client.get("/api/v1/reports/export.csv", headers=mgr_hdrs)
        assert csv_res.status_code == 200
        assert len(csv_res.text.splitlines()) == 15  # 1 header + 14 rows

        off_login = client.post(
            "/api/v1/auth/login",
            json={"email": "ananya.rao@meridiancredit.io", "password": dev_pw},
        )
        off_user = off_login.json()["user"]
        off_hdrs = {"Authorization": f"Bearer {off_login.json()['access_token']}"}
        assert client.get("/api/v1/database/overview", headers=off_hdrs).status_code == 403
        assert client.get("/api/v1/database/overview", headers=mgr_hdrs).status_code == 403
        assert client.get("/api/v1/audit", headers=mgr_hdrs).status_code == 200
        assert client.get("/api/v1/audit", headers=off_hdrs).status_code == 403

        # 6. Full Live DB Demonstration operations (CREATE -> ASSIGN -> UPDATE -> VERIFY -> SIMULATE -> AUDIT)
        create_res = client.post(
            "/api/v1/applications",
            headers=off_hdrs,
            json={
                "applicant_name": "Nikhil Sharma",
                "applicant_email": "nikhil.sharma@example.com",
                "state_code": "CA",
                "loan_type": "Home Improvement",
                "requested_amount": 18000,
                "tenure_months": 36,
                "purpose": "Solar roof panel and electrical upgrade",
                "annual_income": 108000,
                "dti_percent": 18.0,
                "fico_range_low": 735,
            },
        )
        assert create_res.status_code == 201
        new_app = create_res.json()["application"]
        new_code = new_app["id"]
        doc_id = new_app["documents"][0]["documentId"]

        # Officer updates financial & all 5 Stage 2 terms (lower-case sub_grade normalized) & verifies persistence on GET
        fin_res = client.patch(
            f"/api/v1/applications/{new_code}/financial-profile",
            headers=off_hdrs,
            json={
                "dti_percent": 17.5,
                "credit_age_years": 9.5,
                "open_accounts": 8,
                "total_accounts": 19,
                "revolving_balance": 6200,
                "revolving_util": 18.0,
                "int_rate": 11.49,
                "installment": 593.50,
                "pub_rec": 0,
                "application_type": "Individual",
                "sub_grade": "b3",
            },
        )
        assert fin_res.status_code == 200
        reopened = client.get(f"/api/v1/applications/{new_code}", headers=off_hdrs)
        assert reopened.status_code == 200
        fin_obj = reopened.json()["application"]["financial"]
        assert fin_obj["intRate"] == 11.49
        assert fin_obj["installment"] == 593.5
        assert fin_obj["pubRec"] == 0
        assert fin_obj["applicationType"] == "Individual"
        assert fin_obj["subGrade"] == "B3"

        # Test Stage 2 prediction & stateless Stage 2 What-If Simulation with exact 24 Render features
        from app.services import ml_client_service
        captured_payloads: list[dict[str, object]] = []

        async def _fake_stage2_post(_url: str, payload: dict[str, object]) -> tuple[dict[str, object], int]:
            captured_payloads.append(dict(payload))
            is_hypo = payload.get("sub_grade") == "A2"
            return {
                "stage": "stage2",
                "task": "repayment_risk",
                "predicted_class": 0,
                "predicted_label": "No default risk flag",
                "probabilities": {
                    "charged_off_or_default_1": 0.11 if is_hypo else 0.19,
                    "fully_paid_0": 0.89 if is_hypo else 0.81,
                },
                "threshold": 0.30,
                "note": "Mocked Stage 2 check.",
            }, 42

        monkeypatch.setattr(ml_client_service, "_post_ml_with_retry", _fake_stage2_post)
        s2_pred = client.post(
            f"/api/v1/applications/{new_code}/predictions/stage2",
            headers=off_hdrs,
            json={"persist": True},
        )
        assert s2_pred.status_code == 200
        assert len(captured_payloads[-1]) == 24

        s2_sim = client.post(
            f"/api/v1/applications/{new_code}/simulate/stage2",
            headers=off_hdrs,
            json={"int_rate": 7.99, "pub_rec": 1, "application_type": "Individual", "sub_grade": "a2"},
        )
        assert s2_sim.status_code == 200
        sim_body = s2_sim.json()
        assert sim_body["is_hypothetical"] is True
        assert sim_body["persisted"] is False
        assert sim_body["baseline"]["probability"] == 0.19
        assert sim_body["hypothetical"]["probability"] == 0.11
        assert len(sim_body["hypothetical"]["inputs"]) == 24
        assert sim_body["hypothetical"]["inputs"]["sub_grade"] == "A2"

        # Confirm simulation did NOT mutate saved DB values, predictions count, or decisions
        after_sim = client.get(f"/api/v1/applications/{new_code}", headers=off_hdrs).json()["application"]
        assert after_sim["financial"]["intRate"] == 11.49
        assert after_sim["financial"]["pubRec"] == 0
        assert after_sim["financial"]["applicationType"] == "Individual"
        assert after_sim["financial"]["subGrade"] == "B3"
        assert len(after_sim["decisions"]) == 0
        assert after_sim["financial"]["stage2DefaultProb"] == 0.19

        ver_res = client.patch(
            f"/api/v1/applications/{new_code}/documents/{doc_id}",
            headers=off_hdrs,
            json={"verification_status": "Verified"},
        )
        assert ver_res.status_code == 200

        # Admin inspects Live DB Overview & Explorer (read-only, no password_hash exposed)
        adm_login = client.post(
            "/api/v1/auth/login",
            json={"email": "admin@meridiancredit.io", "password": dev_pw},
        )
        adm_hdrs = {"Authorization": f"Bearer {adm_login.json()['access_token']}"}
        db_ov = client.get("/api/v1/database/overview", headers=adm_hdrs)
        assert db_ov.status_code == 200
        ov_data = db_ov.json()
        assert ov_data["counts"]["totalApplications"] == 15
        ops = {ev["operationType"] for ev in ov_data["recentActivity"]}
        assert {"CREATE", "UPDATE", "VERIFY", "DECISION"}.issubset(ops)

        users_exp = client.get("/api/v1/database/explorer/users", headers=adm_hdrs)
        assert users_exp.status_code == 200
        assert "password_hash" not in users_exp.json()["columns"]
