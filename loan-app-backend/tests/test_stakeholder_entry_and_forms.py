"""Tests for Stakeholder Demo Entry, Loan Officer Intake RBAC, Excel/PDF Forms & MySQL Persistence."""

from __future__ import annotations

from io import BytesIO
import secrets
import zipfile

import httpx
import openpyxl
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import get_db_session
from app.main import create_app
from app.models.applications import ApplicantFinancialProfile, LoanApplication
from app.models.governance import AuditLog
from app.services.application_form_service import (
    SHEET_NAME,
    TEMPLATE_VERSION,
    generate_blank_excel_template,
    generate_blank_pdf_template,
    parse_and_validate_excel_upload,
)
from app.services.seed_service import seed_demo_dataset


def _fill_template_bytes(values: dict[str, object], *, extra_row: tuple[str, object] | None = None) -> bytes:
    raw = generate_blank_excel_template()
    wb = openpyxl.load_workbook(BytesIO(raw))
    ws = wb[SHEET_NAME]
    for row in ws.iter_rows(min_row=6, max_row=ws.max_row, min_col=1, max_col=4):
        key_val = str(row[0].value or "").strip()
        if key_val in values:
            row[3].value = values[key_val]
    if extra_row is not None:
        r = ws.max_row + 2
        ws.cell(row=r, column=1, value=extra_row[0])
        ws.cell(row=r, column=2, value="Custom Extra Field")
        ws.cell(row=r, column=3, value="Optional")
        ws.cell(row=r, column=4, value=extra_row[1])
    out = BytesIO()
    wb.save(out)
    return out.getvalue()


def test_blank_templates_and_excel_parser_security_unit() -> None:
    """Verify blank Excel/PDF generation, zero fabrication, formula/macro rejection, and normalization."""
    xlsx_bytes = generate_blank_excel_template()
    wb = openpyxl.load_workbook(BytesIO(xlsx_bytes))
    assert SHEET_NAME in wb.sheetnames
    ws = wb[SHEET_NAME]
    assert ws["B3"].value == TEMPLATE_VERSION
    # Confirm zero fabricated values in Column D
    filled_inputs = [
        row[0].value
        for row in ws.iter_rows(min_row=6, max_row=ws.max_row, min_col=1, max_col=4)
        if row[0].value and row[3].value not in (None, "")
    ]
    assert filled_inputs == []

    pdf_bytes = generate_blank_pdf_template()
    assert pdf_bytes.startswith(b"%PDF-")
    assert len(pdf_bytes) > 1000

    # Valid normalized extraction + unknown field reporting
    completed = _fill_template_bytes(
        {
            "applicant_name": "Kavya Menon",
            "applicant_dob": "1991-04-12",
            "applicant_email": "KAVYA.MENON@EXAMPLE.COM",
            "applicant_phone": "+1-415-555-0144",
            "residential_address": "420 Market St, San Francisco, CA 94105",
            "state_code": "ca",
            "employment_status": "Full-Time Employed",
            "employer": "Sierra FinTech",
            "employment_length": "7 years",
            "occupation": "Product Engineer",
            "requested_amount": "$18,000",
            "loan_type": "Debt Consolidation",
            "tenure_months": "36 months",
            "purpose": "Consolidate two credit cards into fixed schedule",
            "application_type": "Individual",
            "int_rate": "10.75%",
            "installment": "587.15",
            "annual_income": "$110,000",
            "dti_percent": "15.5%",
            "home_ownership": "mortgage",
            "income_verification_status": "Verified",
            "fico_range_low": 745,
            "sub_grade": "b2",
            "credit_age_years": 10.5,
            "open_accounts": 9,
            "total_accounts": 20,
            "revolving_balance": 6400,
            "revolving_util": "18.2%",
            "pub_rec": 0,
            "delinq_2yrs": 0,
            "inq_last_6mths": 0,
            "mort_acc": 2,
            "total_rev_hi_lim": 40000,
        },
        extra_row=("unsupported_bonus_field", "999"),
    )
    parsed = parse_and_validate_excel_upload(completed, "kavya_application.xlsx")
    assert parsed["valid_for_submission"] is True
    assert parsed["stage2_ready"] is True
    assert parsed["extracted"]["state_code"] == "CA"
    assert parsed["extracted"]["sub_grade"] == "B2"
    assert parsed["extracted"]["requested_amount"] == 18000.0
    assert parsed["extracted"]["int_rate"] == 10.75
    assert parsed["extracted"]["tenure_months"] == 36
    assert parsed["extracted"]["applicant_dob"] == "1991-04-12"
    assert parsed["unknown_fields"] == ["unsupported_bonus_field"]
    assert any("unsupported_bonus_field" in w for w in parsed["warnings"])

    # Formula injection must be rejected with HTTP 400
    formula_bytes = _fill_template_bytes({"applicant_name": "=CMD|' /C calc'!A0"})
    with pytest.raises(Exception) as exc_formula:
        parse_and_validate_excel_upload(formula_bytes, "formula_attack.xlsx")
    assert getattr(exc_formula.value, "status_code", None) == 400

    # Macro-embedded zip must be rejected with HTTP 400
    macro_buf = BytesIO()
    with zipfile.ZipFile(macro_buf, "w") as zf:
        zf.writestr("xl/vbaProject.bin", b"fake-macro")
    with pytest.raises(Exception) as exc_macro:
        parse_and_validate_excel_upload(macro_buf.getvalue(), "macro.xlsx")
    assert getattr(exc_macro.value, "status_code", None) == 400

    # Unsupported application_type flagged as field_error (never fabricated)
    bad_app_type = _fill_template_bytes({"application_type": "Joint App"})
    parsed_bad = parse_and_validate_excel_upload(bad_app_type, "bad_app_type.xlsx")
    assert "application_type" in parsed_bad["field_errors"]
    assert parsed_bad["valid_for_submission"] is False


@pytest.mark.asyncio
async def test_stakeholder_demo_entry_rbac_and_full_excel_mysql_flow(
    db_session: AsyncSession, test_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify backend-controlled demo stakeholder entry, Loan Officer intake RBAC, Excel upload/export & MySQL audit."""
    dev_pw = f"StakeTest!{secrets.token_hex(6)}"
    await seed_demo_dataset(
        db_session, activate_dev_accounts=True, dev_seed_password=dev_pw, settings=test_settings
    )

    fastapi_app = create_app()

    async def _override_db():
        yield db_session

    fastapi_app.dependency_overrides[get_db_session] = _override_db
    fastapi_app.dependency_overrides[get_settings] = lambda: test_settings

    transport = httpx.ASGITransport(app=fastapi_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Stakeholder metadata lists exactly 3 roles when ALLOW_DEMO_SEED=true
        meta = await client.get("/api/v1/auth/demo-stakeholders")
        assert meta.status_code == 200
        assert meta.json()["enabled"] is True
        assert [s["role_key"] for s in meta.json()["stakeholders"]] == ["admin", "loan_officer", "manager"]

        # 2. Direct demo entry works for all 3 stakeholders & issues genuine JWT + refresh cookie
        off_entry = await client.post("/api/v1/auth/demo-entry", json={"role_key": "loan_officer"})
        assert off_entry.status_code == 200
        assert off_entry.json()["user"]["email"] == "ananya.rao@meridiancredit.io"
        assert "meridian_refresh_token" in off_entry.cookies
        off_hdrs = {"Authorization": f"Bearer {off_entry.json()['access_token']}"}

        mgr_entry = await client.post("/api/v1/auth/demo-entry", json={"role_key": "manager"})
        assert mgr_entry.status_code == 200
        assert mgr_entry.json()["user"]["email"] == "manager@meridiancredit.io"
        mgr_hdrs = {"Authorization": f"Bearer {mgr_entry.json()['access_token']}"}

        adm_entry = await client.post("/api/v1/auth/demo-entry", json={"role_key": "admin"})
        assert adm_entry.status_code == 200
        assert adm_entry.json()["user"]["email"] == "admin@meridiancredit.io"
        adm_hdrs = {"Authorization": f"Bearer {adm_entry.json()['access_token']}"}

        # 3. Verify RBAC: Admin & Manager CANNOT create applications or upload Excel intake forms
        minimal_payload = {
            "applicant_name": "Blocked Create",
            "applicant_email": "blocked@example.com",
            "state_code": "CA",
            "loan_type": "Debt Consolidation",
            "requested_amount": 12000,
            "tenure_months": 36,
            "purpose": "Testing role enforcement on creation",
            "annual_income": 80000,
            "home_ownership": "RENT",
        }
        assert (await client.post("/api/v1/applications", headers=adm_hdrs, json=minimal_payload)).status_code == 403
        assert (await client.post("/api/v1/applications", headers=mgr_hdrs, json=minimal_payload)).status_code == 403

        # 4. Loan Officer downloads blank Excel & PDF templates
        blank_x = await client.get("/api/v1/applications/templates/blank.xlsx", headers=off_hdrs)
        assert blank_x.status_code == 200
        assert blank_x.content.startswith(b"PK\x03\x04")
        blank_p = await client.get("/api/v1/applications/templates/blank.pdf", headers=off_hdrs)
        assert blank_p.status_code == 200
        assert blank_p.content.startswith(b"%PDF-")

        # 5. Loan Officer uploads completed Excel -> preview returned WITHOUT creating DB record yet
        completed_xlsx = _fill_template_bytes(
            {
                "applicant_name": "Rohan Kulkarni",
                "applicant_dob": "1989-08-22",
                "applicant_email": "rohan.kulkarni@example.com",
                "applicant_phone": "+1-206-555-0188",
                "residential_address": "1100 Pine St, Seattle, WA 98101",
                "state_code": "WA",
                "employment_status": "Full-Time Employed",
                "employer": "Cascade Systems",
                "employment_length": "6 years",
                "occupation": "Data Architect",
                "requested_amount": 20000,
                "loan_type": "Debt Consolidation",
                "tenure_months": 36,
                "purpose": "Consolidate revolving balances into single fixed payment",
                "application_type": "Individual",
                "int_rate": 10.99,
                "installment": 654.68,
                "annual_income": 115000,
                "dti_percent": 14.2,
                "home_ownership": "MORTGAGE",
                "income_verification_status": "Verified",
                "fico_range_low": 750,
                "sub_grade": "B2",
                "credit_age_years": 11.0,
                "open_accounts": 9,
                "total_accounts": 21,
                "revolving_balance": 7200,
                "revolving_util": 17.5,
                "pub_rec": 0,
                "delinq_2yrs": 0,
                "inq_last_6mths": 0,
                "mort_acc": 2,
                "total_rev_hi_lim": 41000,
            }
        )
        # Manager blocked from upload
        mgr_up = await client.post(
            "/api/v1/applications/import-excel",
            headers=mgr_hdrs,
            files={"file": ("rohan.xlsx", completed_xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )
        assert mgr_up.status_code == 403

        up_res = await client.post(
            "/api/v1/applications/import-excel",
            headers=off_hdrs,
            files={"file": ("rohan.xlsx", completed_xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )
        assert up_res.status_code == 200
        preview = up_res.json()
        assert preview["valid_for_submission"] is True
        assert preview["stage2_ready"] is True

        # Confirm preview did NOT create any LoanApplication row yet
        pre_count = (await db_session.execute(select(func.count(LoanApplication.application_id)))).scalar_one()
        assert pre_count == 14

        # 6. Loan Officer confirms & submits extracted payload -> persisted to MySQL 8
        submit_payload = {k: v for k, v in preview["extracted"].items() if v is not None}
        submit_payload["intake_source"] = "excel_upload"
        submit_payload["intake_filename"] = "rohan.xlsx"
        created = await client.post("/api/v1/applications", headers=off_hdrs, json=submit_payload)
        assert created.status_code == 201
        app_dto = created.json()["application"]
        app_code = app_dto["id"]
        assert app_dto["applicant"]["dateOfBirth"] == "1989-08-22"
        assert app_dto["applicant"]["residentialAddress"] == "1100 Pine St, Seattle, WA 98101"
        assert app_dto["applicant"]["employmentStatus"] == "Full-Time Employed"

        # 7. Export Completed Excel & Printable PDF directly from MySQL 8
        exp_x = await client.get(f"/api/v1/applications/{app_code}/export.xlsx", headers=off_hdrs)
        assert exp_x.status_code == 200
        exp_wb = openpyxl.load_workbook(BytesIO(exp_x.content))
        exp_ws = exp_wb["Completed Application"]
        exported_map = {
            str(r[0].value).strip(): r[2].value
            for r in exp_ws.iter_rows(min_row=7, max_row=exp_ws.max_row, min_col=1, max_col=3)
            if r[0].value
        }
        assert exported_map["applicant_name"] == "Rohan Kulkarni"
        assert exported_map["applicant_dob"] == "1989-08-22"
        assert exported_map["sub_grade"] == "B2"

        exp_p = await client.get(f"/api/v1/applications/{app_code}/export.pdf", headers=mgr_hdrs)
        assert exp_p.status_code == 200
        assert exp_p.content.startswith(b"%PDF-")

        # 8. Confirm audit_logs recorded demo entry, parse, create, and exports
        audit_events = set(
            (await db_session.execute(select(AuditLog.event_type))).scalars().all()
        )
        assert {
            "AUTH_DEMO_ROLE_ENTRY",
            "APPLICATION_FORM_PARSED",
            "APPLICATION_CREATED",
            "APPLICATION_EXPORTED_EXCEL",
            "APPLICATION_EXPORTED_PDF",
        }.issubset(audit_events)

    # 9. Verify demo stakeholder entry is strictly blocked when ALLOW_DEMO_SEED=false or production
    disabled_settings = test_settings.model_copy(update={"allow_demo_seed": False})
    fastapi_app.dependency_overrides[get_settings] = lambda: disabled_settings
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=fastapi_app), base_url="http://test") as client2:
        assert (await client2.get("/api/v1/auth/demo-stakeholders")).json()["enabled"] is False
        assert (await client2.post("/api/v1/auth/demo-entry", json={"role_key": "loan_officer"})).status_code == 403
