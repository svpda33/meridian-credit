"""
Meridian Credit — Structured Bank Loan Application Forms (Excel .xlsx & Printable PDF).

Provides:
  1. Blank Meridian Credit .xlsx application template (MC-APP-TEMPLATE-V1)
  2. Blank printable Meridian Credit .pdf application form
  3. Secure .xlsx upload validation, formula/macro protection, normalization & extraction preview
  4. Completed application export (.xlsx & .pdf) built strictly from saved MySQL 8 records
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from io import BytesIO
import re
from typing import Any
import zipfile

from fastapi import HTTPException, UploadFile, status
import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.worksheet.datavalidation import DataValidation
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import utc_now
from app.core.rbac import AuthenticatedActor
from app.models.governance import AuditLog

TEMPLATE_VERSION = "MC-APP-TEMPLATE-V1"
SHEET_NAME = "Loan Application"
MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB
MAX_UNCOMPRESSED_ZIP_BYTES = 25 * 1024 * 1024  # 25 MB zip-bomb guard

ALLOWED_LOAN_TYPES = (
    "Debt Consolidation",
    "Credit Card Refinancing",
    "Home Improvement",
    "Major Purchase",
    "Auto & Mobility",
    "Small Business",
)
ALLOWED_HOME_OWNERSHIP = ("RENT", "MORTGAGE", "OWN", "OTHER")
ALLOWED_VERIFICATION_STATUS = ("Verified", "Source Verified", "Not Verified")
ALLOWED_EMPLOYMENT_STATUS = (
    "Full-Time Employed",
    "Part-Time Employed",
    "Self-Employed",
    "Contract",
    "Retired",
    "Unemployed",
)
ALLOWED_EMPLOYMENT_LENGTHS = (
    "< 1 year",
    "1 year",
    "2 years",
    "3 years",
    "4 years",
    "5 years",
    "6 years",
    "7 years",
    "8 years",
    "9 years",
    "10+ years",
)
ALLOWED_SUB_GRADES = tuple(
    f"{grade}{num}" for grade in ("A", "B", "C", "D", "E", "F", "G") for num in range(1, 6)
)
EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
STATE_RE = re.compile(r"^[A-Z]{2}$")

# (section, field_key, label, requirement_tag, value_type, hint)
TEMPLATE_FIELD_SPECS: list[tuple[str, str, str, str, str, str]] = [
    # Section A — Applicant Information
    ("A. Applicant Information", "applicant_name", "Applicant Full Name", "Required", "str", "Full legal name (min 2 chars)"),
    ("A. Applicant Information", "applicant_dob", "Date of Birth", "Optional", "date", "YYYY-MM-DD (e.g. 1990-05-14)"),
    ("A. Applicant Information", "applicant_email", "Email Address", "Required", "email", "Valid email address"),
    ("A. Applicant Information", "applicant_phone", "Phone Number", "Optional", "str", "e.g. +1-415-555-0192"),
    ("A. Applicant Information", "residential_address", "Residential Address", "Optional", "str", "Street, City, ZIP"),
    ("A. Applicant Information", "state_code", "State (2-Letter US Code)", "Required", "state", "2-letter uppercase US state (e.g. CA, NY)"),
    ("A. Applicant Information", "employment_status", "Employment Status", "Optional", "enum_emp_status", ", ".join(ALLOWED_EMPLOYMENT_STATUS)),
    ("A. Applicant Information", "employer", "Employer Name", "Optional", "str", "Current employer or business name"),
    ("A. Applicant Information", "employment_length", "Employment Length", "Optional (Stage 1/2)", "enum_emp_len", ", ".join(ALLOWED_EMPLOYMENT_LENGTHS)),
    ("A. Applicant Information", "occupation", "Occupation / Role", "Optional", "str", "e.g. Senior Systems Engineer"),
    # Section B — Loan Information
    ("B. Loan Information", "requested_amount", "Requested Loan Amount (USD)", "Required", "pos_float", "Positive USD amount (e.g. 18000)"),
    ("B. Loan Information", "loan_type", "Loan Type", "Required", "enum_loan_type", ", ".join(ALLOWED_LOAN_TYPES)),
    ("B. Loan Information", "tenure_months", "Loan Tenure (Months)", "Required", "tenure", "36 or 60"),
    ("B. Loan Information", "purpose", "Loan Purpose Description", "Required", "str_min5", "At least 5 characters describing use of funds"),
    ("B. Loan Information", "application_type", "Application Type", "Required for Stage 2", "enum_app_type", "Individual (only category supported by trained Stage 2 model)"),
    ("B. Loan Information", "int_rate", "Interest Rate (%)", "Required for Stage 2", "pos_float", "Annual percentage rate > 0 (e.g. 11.49)"),
    ("B. Loan Information", "installment", "Scheduled Monthly Installment (USD)", "Required for Stage 2", "pos_float", "Monthly payment > 0 (e.g. 593.50)"),
    # Section C — Financial Information
    ("C. Financial Information", "annual_income", "Annual Gross Income (USD)", "Required", "pos_float", "Positive USD amount (e.g. 96000)"),
    ("C. Financial Information", "monthly_income", "Gross Monthly Income (USD)", "Optional", "nn_float", "Derived from annual/12 if left blank"),
    ("C. Financial Information", "monthly_expenses", "Estimated Monthly Expenses (USD)", "Optional", "nn_float", "Non-negative USD amount"),
    ("C. Financial Information", "existing_obligations", "Existing Monthly Debt Obligations (USD)", "Optional", "nn_float", "Non-negative USD amount"),
    ("C. Financial Information", "dti_percent", "Debt-to-Income Ratio (DTI %)", "Required for Stage 2", "nn_float", "Percentage >= 0 (e.g. 16.5)"),
    ("C. Financial Information", "home_ownership", "Home Ownership", "Required", "enum_home", ", ".join(ALLOWED_HOME_OWNERSHIP)),
    ("C. Financial Information", "income_verification_status", "Income Verification Status", "Required", "enum_ver", ", ".join(ALLOWED_VERIFICATION_STATUS)),
    # Section D — Credit Bureau & Stage 2 Risk Information
    ("D. Credit Bureau & Stage 2 Credit Information", "fico_range_low", "FICO Score Lower Bound", "Required for Stage 2", "fico", "Integer 300 to 850 (e.g. 735)"),
    ("D. Credit Bureau & Stage 2 Credit Information", "sub_grade", "Credit Sub-Grade", "Required for Stage 2", "sub_grade", "A1 through G5 (e.g. B3)"),
    ("D. Credit Bureau & Stage 2 Credit Information", "credit_age_years", "Credit History Age (Years)", "Required for Stage 2", "nn_float", "Years >= 0 (e.g. 10.5)"),
    ("D. Credit Bureau & Stage 2 Credit Information", "open_accounts", "Open Credit Lines", "Required for Stage 2", "nn_int", "Integer >= 0 (e.g. 9)"),
    ("D. Credit Bureau & Stage 2 Credit Information", "total_accounts", "Total Credit Lines", "Required for Stage 2", "nn_int", "Integer >= 0 (e.g. 20)"),
    ("D. Credit Bureau & Stage 2 Credit Information", "revolving_balance", "Revolving Balance (USD)", "Required for Stage 2", "nn_float", "USD >= 0 (e.g. 8400)"),
    ("D. Credit Bureau & Stage 2 Credit Information", "revolving_util", "Revolving Utilization (%)", "Optional (Stage 2)", "nn_float", "Percentage >= 0 (e.g. 21.5)"),
    ("D. Credit Bureau & Stage 2 Credit Information", "pub_rec", "Derogatory Public Records", "Required for Stage 2", "nn_int", "Integer >= 0 (e.g. 0)"),
    ("D. Credit Bureau & Stage 2 Credit Information", "delinq_2yrs", "Delinquencies (Past 2 Years)", "Optional (default 0)", "nn_int", "Integer >= 0 (e.g. 0)"),
    ("D. Credit Bureau & Stage 2 Credit Information", "inq_last_6mths", "Credit Inquiries (Past 6 Months)", "Optional (default 0)", "nn_int", "Integer >= 0 (e.g. 0)"),
    ("D. Credit Bureau & Stage 2 Credit Information", "mort_acc", "Mortgage Accounts", "Optional (Stage 2)", "nn_int", "Integer >= 0 (e.g. 2)"),
    ("D. Credit Bureau & Stage 2 Credit Information", "total_rev_hi_lim", "Total Revolving Credit Limit (USD)", "Optional (Stage 2)", "nn_float", "USD >= 0 (e.g. 40000)"),
]

KNOWN_FIELD_KEYS = {spec[1]: spec for spec in TEMPLATE_FIELD_SPECS}
REQUIRED_FOR_CREATE = (
    "applicant_name",
    "applicant_email",
    "state_code",
    "loan_type",
    "requested_amount",
    "tenure_months",
    "purpose",
    "annual_income",
    "home_ownership",
    "income_verification_status",
)
REQUIRED_FOR_STAGE2 = (
    "requested_amount",
    "int_rate",
    "annual_income",
    "dti_percent",
    "fico_range_low",
    "open_accounts",
    "pub_rec",
    "revolving_balance",
    "total_accounts",
    "installment",
    "credit_age_years",
    "home_ownership",
    "state_code",
    "application_type",
    "sub_grade",
)


def _safe_excel_text(value: Any) -> Any:
    """Prevent Excel formula execution on exported string cells."""
    if isinstance(value, str) and value and value[0] in ("=", "+", "-", "@", "\t", "\r"):
        return f"'{value}"
    return value


def generate_blank_excel_template() -> bytes:
    """Generate a professionally formatted, blank Meridian Credit .xlsx loan application template."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = SHEET_NAME
    ws.views.sheetView[0].showGridLines = True

    burgundy_fill = PatternFill(start_color="8B1B41", end_color="8B1B41", fill_type="solid")
    section_fill = PatternFill(start_color="F5E9EE", end_color="F5E9EE", fill_type="solid")
    header_fill = PatternFill(start_color="29222A", end_color="29222A", fill_type="solid")
    input_fill = PatternFill(start_color="FFFDFD", end_color="FFFDFD", fill_type="solid")
    muted_fill = PatternFill(start_color="F8F6F7", end_color="F8F6F7", fill_type="solid")

    thin_side = Side(style="thin", color="D8CFD4")
    input_side = Side(style="thin", color="8B1B41")
    grid_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)
    input_border = Border(left=input_side, right=input_side, top=input_side, bottom=input_side)

    # Banner
    ws.merge_cells("A1:E1")
    ws["A1"] = "MERIDIAN CREDIT — STANDARD LOAN APPLICATION FORM"
    ws["A1"].font = Font(name="Calibri", size=15, bold=True, color="FFFFFF")
    ws["A1"].fill = burgundy_fill
    ws["A1"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[1].height = 30

    ws.merge_cells("A2:E2")
    ws["A2"] = (
        "Complete Column D (Applicant Value) only. Do not alter Field Keys in Column A or enter formulas. "
        "Leave unavailable optional fields blank — Meridian Credit never fabricates missing data."
    )
    ws["A2"].font = Font(name="Calibri", size=9.5, italic=True, color="4A3D44")
    ws["A2"].fill = muted_fill
    ws["A2"].alignment = Alignment(horizontal="left", vertical="center", wrap_text=True, indent=1)
    ws.row_dimensions[2].height = 28

    ws["A3"] = "Template Version"
    ws["A3"].font = Font(name="Calibri", size=10, bold=True, color="29222A")
    ws["B3"] = TEMPLATE_VERSION
    ws["B3"].font = Font(name="Calibri", size=10, bold=True, color="8B1B41")
    ws["C3"] = "ML Contract"
    ws["C3"].font = Font(name="Calibri", size=10, bold=True, color="29222A")
    ws.merge_cells("D3:E3")
    ws["D3"] = "Stage 1 (4 features, 0.80) • Stage 2 (24 features, 0.30)"
    ws["D3"].font = Font(name="Calibri", size=9.5, color="5A4E55")
    ws.row_dimensions[3].height = 20

    # Table Header
    headers = ["Field Key (Do Not Edit)", "Field Label", "Requirement", "Applicant Value", "Format / Allowed Values"]
    ws.row_dimensions[5].height = 22
    for idx, text in enumerate(headers, start=1):
        cell = ws.cell(row=5, column=idx, value=text)
        cell.font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="left", vertical="center")
        cell.border = grid_border

    row_idx = 6
    current_section = None
    row_by_key: dict[str, int] = {}

    for section, field_key, label, req_tag, _vtype, hint in TEMPLATE_FIELD_SPECS:
        if section != current_section:
            current_section = section
            ws.merge_cells(start_row=row_idx, start_column=1, end_row=row_idx, end_column=5)
            sc = ws.cell(row=row_idx, column=1, value=section.upper())
            sc.font = Font(name="Calibri", size=10, bold=True, color="8B1B41")
            sc.fill = section_fill
            sc.alignment = Alignment(horizontal="left", vertical="center", indent=1)
            ws.row_dimensions[row_idx].height = 21
            for c in range(1, 6):
                ws.cell(row=row_idx, column=c).border = grid_border
            row_idx += 1

        c_key = ws.cell(row=row_idx, column=1, value=field_key)
        c_key.font = Font(name="Consolas", size=9.5, color="6A5E65")
        c_key.fill = muted_fill
        c_key.border = grid_border

        c_lbl = ws.cell(row=row_idx, column=2, value=label)
        c_lbl.font = Font(name="Calibri", size=10, bold=(req_tag == "Required"), color="29222A")
        c_lbl.border = grid_border

        c_req = ws.cell(row=row_idx, column=3, value=req_tag)
        c_req.font = Font(
            name="Calibri",
            size=9.5,
            bold=(req_tag == "Required"),
            color="8B1B41" if req_tag == "Required" else "5A4E55",
        )
        c_req.border = grid_border

        c_val = ws.cell(row=row_idx, column=4, value=None)
        c_val.font = Font(name="Calibri", size=10.5, color="1E181C")
        c_val.fill = input_fill
        c_val.border = input_border

        c_hint = ws.cell(row=row_idx, column=5, value=hint)
        c_hint.font = Font(name="Calibri", size=9, color="6A5E65")
        c_hint.alignment = Alignment(wrap_text=True)
        c_hint.border = grid_border

        ws.row_dimensions[row_idx].height = 20
        row_by_key[field_key] = row_idx
        row_idx += 1

    # Section E — Declaration & Signature
    row_idx += 1
    ws.merge_cells(start_row=row_idx, start_column=1, end_row=row_idx, end_column=5)
    decl_hdr = ws.cell(row=row_idx, column=1, value="E. APPLICANT DECLARATION & SIGNATURE")
    decl_hdr.font = Font(name="Calibri", size=10, bold=True, color="8B1B41")
    decl_hdr.fill = section_fill
    decl_hdr.alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[row_idx].height = 21
    row_idx += 1

    ws.merge_cells(start_row=row_idx, start_column=1, end_row=row_idx, end_column=5)
    decl_body = ws.cell(
        row=row_idx,
        column=1,
        value=(
            "I declare that the information provided in this application is accurate and complete to the best of my knowledge. "
            "I authorize Meridian Credit to verify employment, income, and credit bureau records for underwriting review."
        ),
    )
    decl_body.font = Font(name="Calibri", size=9.5, color="3F343A")
    decl_body.alignment = Alignment(wrap_text=True, vertical="center")
    ws.row_dimensions[row_idx].height = 30
    row_idx += 1

    ws.cell(row=row_idx, column=1, value="Applicant Signature").font = Font(name="Calibri", size=9.5, bold=True)
    ws.cell(row=row_idx, column=2, value="").border = input_border
    ws.cell(row=row_idx, column=3, value="Date (YYYY-MM-DD)").font = Font(name="Calibri", size=9.5, bold=True)
    ws.cell(row=row_idx, column=4, value="").border = input_border
    ws.row_dimensions[row_idx].height = 22

    # Add Excel dropdown validations on key categorical cells
    dropdowns = [
        ("loan_type", ALLOWED_LOAN_TYPES),
        ("tenure_months", ("36", "60")),
        ("application_type", ("Individual",)),
        ("home_ownership", ALLOWED_HOME_OWNERSHIP),
        ("income_verification_status", ALLOWED_VERIFICATION_STATUS),
        ("employment_status", ALLOWED_EMPLOYMENT_STATUS),
        ("employment_length", ALLOWED_EMPLOYMENT_LENGTHS),
    ]
    for fkey, opts in dropdowns:
        rnum = row_by_key.get(fkey)
        if rnum:
            dv = DataValidation(type="list", formula1=f'"{",".join(opts)}"', allow_blank=True)
            ws.add_data_validation(dv)
            dv.add(f"D{rnum}")

    ws.column_dimensions["A"].width = 28
    ws.column_dimensions["B"].width = 34
    ws.column_dimensions["C"].width = 22
    ws.column_dimensions["D"].width = 32
    ws.column_dimensions["E"].width = 48

    # Sheet 2 — Instructions & Reference
    ws2 = wb.create_sheet(title="Instructions & Reference")
    ws2["A1"] = "MERIDIAN CREDIT — APPLICATION FORM GUIDE"
    ws2["A1"].font = Font(name="Calibri", size=13, bold=True, color="8B1B41")
    guide_rows = [
        ("1. How to Complete", "Enter applicant information strictly in Column D of the 'Loan Application' sheet."),
        ("2. Required vs Optional", "Fields marked 'Required' must be provided before saving. Fields marked 'Required for Stage 2' are needed to run the Stage 2 Repayment Risk model (threshold 0.30)."),
        ("3. No Fabrication Policy", "Leave unknown optional fields blank. Never invent financial or credit bureau figures."),
        ("4. Security", "Do not insert Excel formulas (=SUM, etc.) or macros. Uploads containing formulas or macros are rejected automatically."),
        ("5. Application Type", "The trained Stage 2 repayment-risk model supports 'Individual' applications only."),
        ("6. Sub-Grade Values", "Valid sub-grades: " + ", ".join(ALLOWED_SUB_GRADES)),
    ]
    for i, (heading, body) in enumerate(guide_rows, start=3):
        ws2.cell(row=i, column=1, value=heading).font = Font(name="Calibri", size=10, bold=True)
        c2 = ws2.cell(row=i, column=2, value=body)
        c2.font = Font(name="Calibri", size=10)
        c2.alignment = Alignment(wrap_text=True)
        ws2.row_dimensions[i].height = 28
    ws2.column_dimensions["A"].width = 26
    ws2.column_dimensions["B"].width = 88

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _parse_numeric(raw: Any, *, allow_percent: bool = False) -> Decimal:
    if isinstance(raw, bool):
        raise ValueError("Boolean is not a valid number.")
    if isinstance(raw, (int, float, Decimal)):
        return Decimal(str(raw))
    text = str(raw).strip()
    text = text.replace("$", "").replace(",", "").replace(" ", "")
    if allow_percent and text.endswith("%"):
        text = text[:-1]
    if not text:
        raise ValueError("Empty value.")
    try:
        return Decimal(text)
    except InvalidOperation as exc:
        raise ValueError(f"'{raw}' is not a valid number.") from exc


def _parse_date(raw: Any) -> str:
    if isinstance(raw, datetime):
        return raw.date().isoformat()
    if isinstance(raw, date):
        return raw.isoformat()
    text = str(raw).strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    raise ValueError(f"'{raw}' is not a valid date (use YYYY-MM-DD).")


def parse_and_validate_excel_upload(file_bytes: bytes, filename: str) -> dict[str, Any]:
    """
    Validate, sanitize, extract, and normalize a completed Meridian Credit .xlsx template.
    Rejects malformed files, non-.xlsx files, macros, formulas, and unsupported versions.
    Reports unknown fields and per-field validation errors without fabricating missing values.
    """
    clean_name = (filename or "").strip()
    if not clean_name.lower().endswith(".xlsx"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only structured .xlsx Excel templates are supported. Download the blank Meridian Credit .xlsx template first.",
        )
    if not file_bytes:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded file is empty.")
    if len(file_bytes) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Uploaded Excel file exceeds the 5 MB size limit.",
        )
    if not file_bytes.startswith(b"PK\x03\x04"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid Excel file signature. Upload a genuine .xlsx workbook.",
        )

    # Zip-level security inspection (macros, external links, zip bombs)
    try:
        with zipfile.ZipFile(BytesIO(file_bytes), "r") as zf:
            total_uncompressed = 0
            for info in zf.infolist():
                total_uncompressed += info.file_size
                lower_member = info.filename.lower()
                if "vbaproject" in lower_member or lower_member.endswith(".bin"):
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="Macro-enabled or binary-embedded workbooks are rejected for security.",
                    )
                if "externallinks" in lower_member:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="Workbooks with external links are rejected for security.",
                    )
            if total_uncompressed > MAX_UNCOMPRESSED_ZIP_BYTES:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Workbook exceeds safe uncompressed size limits.",
                )
    except HTTPException:
        raise
    except zipfile.BadZipFile as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is corrupted or not a valid .xlsx archive.",
        ) from exc

    try:
        wb = openpyxl.load_workbook(BytesIO(file_bytes), data_only=False)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Could not read Excel workbook: {exc}",
        ) from exc

    if SHEET_NAME not in wb.sheetnames:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Missing required worksheet '{SHEET_NAME}'. Please use the official Meridian Credit blank template.",
        )

    ws = wb[SHEET_NAME]
    version_cell = str(ws["B3"].value or "").strip()
    if version_cell != TEMPLATE_VERSION:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Unsupported or modified template version '{version_cell or 'missing'}'. "
                f"Expected '{TEMPLATE_VERSION}'."
            ),
        )

    extracted: dict[str, Any] = {}
    field_errors: dict[str, str] = {}
    unknown_fields: list[str] = []
    warnings: list[str] = []

    section_titles = {s[0].upper() for s in TEMPLATE_FIELD_SPECS} | {
        "E. APPLICANT DECLARATION & SIGNATURE",
        "APPLICANT SIGNATURE",
        "FIELD KEY (DO NOT EDIT)",
        "TEMPLATE VERSION",
    }

    for row in ws.iter_rows(min_row=6, max_row=ws.max_row, min_col=1, max_col=4):
        key_cell, _lbl_cell, _req_cell, val_cell = row
        raw_key = key_cell.value
        if raw_key is None:
            continue
        key_str = str(raw_key).strip()
        if not key_str:
            continue
        if key_str.upper() in section_titles or key_str.startswith("I declare that"):
            continue

        # Reject spreadsheet formulas anywhere in value cell
        if val_cell.data_type == "f" or (
            isinstance(val_cell.value, str) and val_cell.value.lstrip().startswith("=")
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsafe spreadsheet formula detected in field '{key_str}'. Enter plain values only.",
            )

        if key_str not in KNOWN_FIELD_KEYS:
            if val_cell.value is not None and str(val_cell.value).strip() != "":
                unknown_fields.append(key_str)
            continue

        raw_val = val_cell.value
        if raw_val is None or (isinstance(raw_val, str) and raw_val.strip() == ""):
            extracted[key_str] = None
            continue

        _sec, _fkey, label, _req_tag, vtype, _hint = KNOWN_FIELD_KEYS[key_str]
        try:
            if vtype == "str":
                extracted[key_str] = str(raw_val).strip()
            elif vtype == "str_min5":
                sval = str(raw_val).strip()
                if len(sval) < 5:
                    raise ValueError("Must be at least 5 characters.")
                extracted[key_str] = sval
            elif vtype == "email":
                sval = str(raw_val).strip().lower()
                if not EMAIL_RE.match(sval):
                    raise ValueError("Invalid email address format.")
                extracted[key_str] = sval
            elif vtype == "date":
                extracted[key_str] = _parse_date(raw_val)
            elif vtype == "state":
                sval = str(raw_val).strip().upper()
                if not STATE_RE.match(sval):
                    raise ValueError("State must be a 2-letter US code (e.g. CA).")
                extracted[key_str] = sval
            elif vtype == "pos_float":
                num = _parse_numeric(raw_val, allow_percent=(key_str == "int_rate"))
                if num <= 0:
                    raise ValueError("Must be greater than 0.")
                extracted[key_str] = float(num)
            elif vtype == "nn_float":
                num = _parse_numeric(raw_val, allow_percent=(key_str in {"dti_percent", "revolving_util"}))
                if num < 0:
                    raise ValueError("Must be 0 or greater.")
                extracted[key_str] = float(num)
            elif vtype == "nn_int":
                num = _parse_numeric(raw_val)
                if num < 0 or num != int(num):
                    raise ValueError("Must be a non-negative whole number.")
                extracted[key_str] = int(num)
            elif vtype == "fico":
                num = _parse_numeric(raw_val)
                if num != int(num) or not (300 <= int(num) <= 850):
                    raise ValueError("FICO score must be an integer between 300 and 850.")
                extracted[key_str] = int(num)
            elif vtype == "tenure":
                sval = str(raw_val).strip().lower().replace("months", "").replace("month", "").strip()
                num = _parse_numeric(sval)
                if int(num) not in (36, 60):
                    raise ValueError("Loan tenure must be 36 or 60 months.")
                extracted[key_str] = int(num)
            elif vtype == "enum_loan_type":
                sval = str(raw_val).strip()
                match = next((x for x in ALLOWED_LOAN_TYPES if x.lower() == sval.lower()), None)
                if not match:
                    raise ValueError(f"Unsupported loan type '{sval}'. Allowed: {', '.join(ALLOWED_LOAN_TYPES)}.")
                extracted[key_str] = match
            elif vtype == "enum_app_type":
                sval = str(raw_val).strip()
                if sval.lower() != "individual":
                    raise ValueError("Only 'Individual' is supported by the trained Stage 2 model.")
                extracted[key_str] = "Individual"
            elif vtype == "enum_home":
                sval = str(raw_val).strip().upper()
                if sval not in ALLOWED_HOME_OWNERSHIP:
                    raise ValueError(f"Unsupported home ownership '{raw_val}'. Allowed: {', '.join(ALLOWED_HOME_OWNERSHIP)}.")
                extracted[key_str] = sval
            elif vtype == "enum_ver":
                sval = str(raw_val).strip()
                match = next((x for x in ALLOWED_VERIFICATION_STATUS if x.lower() == sval.lower()), None)
                if not match:
                    raise ValueError(f"Unsupported verification status '{sval}'.")
                extracted[key_str] = match
            elif vtype == "enum_emp_status":
                sval = str(raw_val).strip()
                match = next((x for x in ALLOWED_EMPLOYMENT_STATUS if x.lower() == sval.lower()), None)
                if not match:
                    raise ValueError(f"Unsupported employment status '{sval}'.")
                extracted[key_str] = match
            elif vtype == "enum_emp_len":
                sval = str(raw_val).strip()
                match = next((x for x in ALLOWED_EMPLOYMENT_LENGTHS if x.lower() == sval.lower()), None)
                if not match:
                    raise ValueError(f"Unsupported employment length '{sval}'.")
                extracted[key_str] = match
            elif vtype == "sub_grade":
                sval = str(raw_val).strip().upper()
                if sval not in ALLOWED_SUB_GRADES:
                    raise ValueError(f"Unsupported sub-grade '{raw_val}'. Use A1 through G5.")
                extracted[key_str] = sval
        except ValueError as err:
            field_errors[key_str] = f"{label}: {err}"
            extracted[key_str] = None

    missing_required = [
        k for k in REQUIRED_FOR_CREATE if extracted.get(k) is None and k not in field_errors
    ]
    missing_stage2 = [
        k for k in REQUIRED_FOR_STAGE2 if extracted.get(k) is None
    ]

    if unknown_fields:
        warnings.append(
            f"Unsupported or unknown field key(s) found and not imported: {', '.join(unknown_fields)}."
        )
    if missing_stage2:
        warnings.append(
            f"Stage 2 Repayment Risk requires additional verified fields before running: {', '.join(missing_stage2)}."
        )

    return {
        "template_version": version_cell,
        "filename": clean_name,
        "valid_for_submission": len(missing_required) == 0 and len(field_errors) == 0,
        "stage2_ready": len(missing_stage2) == 0 and len(field_errors) == 0,
        "extracted": extracted,
        "missing_required_fields": missing_required,
        "missing_stage2_fields": missing_stage2,
        "field_errors": field_errors,
        "unknown_fields": unknown_fields,
        "warnings": warnings,
    }


def _extract_saved_field_map(app_dto: dict[str, Any]) -> dict[str, Any]:
    """Map serialized MySQL application DTO into flat field_key -> saved value dict."""
    ap = app_dto.get("applicant") or {}
    fin = app_dto.get("financial") or {}
    return {
        "applicant_name": app_dto.get("applicantName"),
        "applicant_dob": ap.get("dateOfBirth"),
        "applicant_email": app_dto.get("email"),
        "applicant_phone": app_dto.get("phone"),
        "residential_address": ap.get("residentialAddress"),
        "state_code": app_dto.get("state"),
        "employment_status": ap.get("employmentStatus"),
        "employer": ap.get("employer"),
        "employment_length": ap.get("employmentLength"),
        "occupation": ap.get("occupation"),
        "requested_amount": app_dto.get("requestedAmount"),
        "loan_type": app_dto.get("loanType"),
        "tenure_months": app_dto.get("tenureMonths"),
        "purpose": app_dto.get("purpose"),
        "application_type": fin.get("applicationType"),
        "int_rate": fin.get("intRate"),
        "installment": fin.get("installment"),
        "annual_income": ap.get("annualIncome"),
        "monthly_income": fin.get("monthlyIncome"),
        "monthly_expenses": fin.get("monthlyExpenses"),
        "existing_obligations": fin.get("existingObligations"),
        "dti_percent": fin.get("dtiPercent"),
        "home_ownership": ap.get("homeOwnership"),
        "income_verification_status": ap.get("verificationStatus"),
        "fico_range_low": fin.get("ficoRangeLow"),
        "sub_grade": fin.get("subGrade"),
        "credit_age_years": fin.get("creditAgeYears"),
        "open_accounts": fin.get("openAccounts"),
        "total_accounts": fin.get("totalAccounts"),
        "revolving_balance": fin.get("revolvingBalance"),
        "revolving_util": fin.get("revolvingUtil"),
        "pub_rec": fin.get("pubRec"),
        "delinq_2yrs": fin.get("delinq2yrs"),
        "inq_last_6mths": fin.get("inqLast6mths"),
        "mort_acc": fin.get("mortAcc"),
        "total_rev_hi_lim": fin.get("totalRevHiLim"),
    }


def generate_completed_excel(app_dto: dict[str, Any]) -> bytes:
    """Export a saved MySQL 8 application as a formatted Meridian Credit .xlsx document."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Completed Application"

    burgundy_fill = PatternFill(start_color="8B1B41", end_color="8B1B41", fill_type="solid")
    section_fill = PatternFill(start_color="F5E9EE", end_color="F5E9EE", fill_type="solid")
    header_fill = PatternFill(start_color="29222A", end_color="29222A", fill_type="solid")
    muted_fill = PatternFill(start_color="F8F6F7", end_color="F8F6F7", fill_type="solid")
    thin_side = Side(style="thin", color="D8CFD4")
    border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

    app_code = app_dto.get("id", "UNKNOWN")
    ws.merge_cells("A1:D1")
    ws["A1"] = f"MERIDIAN CREDIT — COMPLETED LOAN APPLICATION ({app_code})"
    ws["A1"].font = Font(name="Calibri", size=14, bold=True, color="FFFFFF")
    ws["A1"].fill = burgundy_fill
    ws["A1"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[1].height = 28

    meta_rows = [
        ("Application ID", app_code, "Operational Status", app_dto.get("status", "")),
        ("Submission Date", app_dto.get("submissionDate", ""), "Assigned Officer", app_dto.get("assignedOfficer", "Unassigned")),
        ("Data Origin", app_dto.get("dataOrigin", "live"), "Exported At (UTC)", utc_now().strftime("%Y-%m-%d %H:%M UTC")),
    ]
    for r_offset, (k1, v1, k2, v2) in enumerate(meta_rows, start=2):
        ws.cell(row=r_offset, column=1, value=k1).font = Font(name="Calibri", size=10, bold=True)
        ws.cell(row=r_offset, column=2, value=_safe_excel_text(v1)).font = Font(name="Calibri", size=10)
        ws.cell(row=r_offset, column=3, value=k2).font = Font(name="Calibri", size=10, bold=True)
        ws.cell(row=r_offset, column=4, value=_safe_excel_text(v2)).font = Font(name="Calibri", size=10)
        for col_i in range(1, 5):
            ws.cell(row=r_offset, column=col_i).fill = muted_fill
            ws.cell(row=r_offset, column=col_i).border = border
        ws.row_dimensions[r_offset].height = 19

    ws.row_dimensions[6].height = 22
    for idx, hdr in enumerate(["Field Key", "Field Label", "Saved MySQL Value", "Requirement"], start=1):
        cell = ws.cell(row=6, column=idx, value=hdr)
        cell.font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
        cell.fill = header_fill
        cell.border = border

    saved_map = _extract_saved_field_map(app_dto)
    row_idx = 7
    current_section = None
    for section, field_key, label, req_tag, _vtype, _hint in TEMPLATE_FIELD_SPECS:
        if section != current_section:
            current_section = section
            ws.merge_cells(start_row=row_idx, start_column=1, end_row=row_idx, end_column=4)
            sc = ws.cell(row=row_idx, column=1, value=section.upper())
            sc.font = Font(name="Calibri", size=10, bold=True, color="8B1B41")
            sc.fill = section_fill
            sc.alignment = Alignment(horizontal="left", vertical="center", indent=1)
            for col_i in range(1, 5):
                ws.cell(row=row_idx, column=col_i).border = border
            ws.row_dimensions[row_idx].height = 20
            row_idx += 1

        val = saved_map.get(field_key)
        display_val = "Not Provided" if val is None else _safe_excel_text(val)

        ws.cell(row=row_idx, column=1, value=field_key).font = Font(name="Consolas", size=9.5, color="6A5E65")
        ws.cell(row=row_idx, column=2, value=label).font = Font(name="Calibri", size=10, color="29222A")
        c_val = ws.cell(row=row_idx, column=3, value=display_val)
        c_val.font = Font(name="Calibri", size=10, bold=(val is not None), color="1E181C" if val is not None else "8C7F86")
        ws.cell(row=row_idx, column=4, value=req_tag).font = Font(name="Calibri", size=9, color="6A5E65")
        for col_i in range(1, 5):
            ws.cell(row=row_idx, column=col_i).border = border
        ws.row_dimensions[row_idx].height = 19
        row_idx += 1

    # Risk Assessment Summary (if persisted)
    fin = app_dto.get("financial") or {}
    row_idx += 1
    ws.merge_cells(start_row=row_idx, start_column=1, end_row=row_idx, end_column=4)
    sc = ws.cell(row=row_idx, column=1, value="E. RECORDED MODEL ASSESSMENT SUMMARY (DECISION SUPPORT ONLY)")
    sc.font = Font(name="Calibri", size=10, bold=True, color="8B1B41")
    sc.fill = section_fill
    ws.row_dimensions[row_idx].height = 20
    row_idx += 1

    s1_prob = fin.get("stage1ProxyProb")
    s2_prob = fin.get("stage2DefaultProb")
    summary_rows = [
        ("Stage 1 Eligibility Screening (0.80)", f"{s1_prob * 100:.1f}% ({fin.get('stage1ProxyLabel') or 'Recorded'})" if s1_prob is not None else "Not Evaluated"),
        ("Stage 2 Repayment Risk (0.30)", f"{s2_prob * 100:.1f}% ({'Risk Flag >= 0.30' if fin.get('stage2RiskFlag') else 'Below 0.30 Flag'})" if s2_prob is not None else "Not Evaluated"),
    ]
    for lbl, val in summary_rows:
        ws.cell(row=row_idx, column=1, value="ml_summary").font = Font(name="Consolas", size=9, color="6A5E65")
        ws.cell(row=row_idx, column=2, value=lbl).font = Font(name="Calibri", size=10, bold=True)
        ws.cell(row=row_idx, column=3, value=val).font = Font(name="Calibri", size=10)
        ws.cell(row=row_idx, column=4, value="Non-binding").font = Font(name="Calibri", size=9, color="6A5E65")
        for col_i in range(1, 5):
            ws.cell(row=row_idx, column=col_i).border = border
        ws.row_dimensions[row_idx].height = 19
        row_idx += 1

    ws.column_dimensions["A"].width = 26
    ws.column_dimensions["B"].width = 36
    ws.column_dimensions["C"].width = 34
    ws.column_dimensions["D"].width = 22

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _build_pdf_document(
    *,
    title: str,
    subtitle: str,
    meta_pairs: list[tuple[str, str]],
    value_map: dict[str, Any] | None,
    include_signature: bool,
) -> bytes:
    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=letter,
        leftMargin=0.55 * inch,
        rightMargin=0.55 * inch,
        topMargin=0.55 * inch,
        bottomMargin=0.55 * inch,
    )
    styles = getSampleStyleSheet()
    burgundy = colors.HexColor("#8B1B41")
    ink = colors.HexColor("#29222A")
    muted = colors.HexColor("#5A4E55")
    blush = colors.HexColor("#F5E9EE")
    border_col = colors.HexColor("#D8CFD4")

    h_title = ParagraphStyle("McTitle", parent=styles["Heading1"], fontSize=15, textColor=colors.white, leading=19, spaceAfter=2)
    h_sub = ParagraphStyle("McSub", parent=styles["Normal"], fontSize=8.5, textColor=colors.HexColor("#FCECF1"), leading=11)
    sec_style = ParagraphStyle("McSec", parent=styles["Heading2"], fontSize=10, textColor=burgundy, spaceBefore=8, spaceAfter=4)
    cell_lbl = ParagraphStyle("McCellLbl", parent=styles["Normal"], fontSize=8.5, textColor=ink, leading=11)
    cell_val = ParagraphStyle("McCellVal", parent=styles["Normal"], fontSize=8.5, textColor=ink, leading=11)
    cell_muted = ParagraphStyle("McCellMuted", parent=styles["Normal"], fontSize=8, textColor=muted, leading=10)

    story: list[Any] = []

    banner = Table(
        [[Paragraph(title, h_title)], [Paragraph(subtitle, h_sub)]],
        colWidths=[7.4 * inch],
    )
    banner.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), burgundy),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ("TOPPADDING", (0, 0), (-1, 0), 8),
                ("BOTTOMPADDING", (0, -1), (-1, -1), 8),
            ]
        )
    )
    story.append(banner)
    story.append(Spacer(1, 8))

    if meta_pairs:
        meta_rows = []
        for i in range(0, len(meta_pairs), 2):
            left = meta_pairs[i]
            right = meta_pairs[i + 1] if i + 1 < len(meta_pairs) else ("", "")
            meta_rows.append(
                [
                    Paragraph(f"<b>{left[0]}</b>", cell_lbl),
                    Paragraph(str(left[1]), cell_val),
                    Paragraph(f"<b>{right[0]}</b>", cell_lbl) if right[0] else "",
                    Paragraph(str(right[1]), cell_val) if right[0] else "",
                ]
            )
        mt = Table(meta_rows, colWidths=[1.35 * inch, 2.35 * inch, 1.35 * inch, 2.35 * inch])
        mt.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F8F6F7")),
                    ("GRID", (0, 0), (-1, -1), 0.5, border_col),
                    ("LEFTPADDING", (0, 0), (-1, -1), 6),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        story.append(mt)
        story.append(Spacer(1, 6))

    # Group fields by section
    grouped: dict[str, list[tuple[str, str, str, str, str, str]]] = {}
    for spec in TEMPLATE_FIELD_SPECS:
        grouped.setdefault(spec[0], []).append(spec)

    for sec_name, items in grouped.items():
        story.append(Paragraph(sec_name.upper(), sec_style))
        rows = [
            [
                Paragraph("<b>Field</b>", cell_lbl),
                Paragraph("<b>Requirement</b>", cell_lbl),
                Paragraph("<b>Value</b>" if value_map is not None else "<b>Applicant Entry</b>", cell_lbl),
            ]
        ]
        for _sec, fkey, label, req_tag, _vtype, hint in items:
            if value_map is None:
                val_text = f"<font color='#8C7F86'>[ {hint} ]</font>"
            else:
                v = value_map.get(fkey)
                val_text = "Not Provided" if v is None else str(v)
            rows.append(
                [
                    Paragraph(label, cell_lbl),
                    Paragraph(req_tag, cell_muted),
                    Paragraph(val_text, cell_val),
                ]
            )
        tbl = Table(rows, colWidths=[2.55 * inch, 1.45 * inch, 3.4 * inch], repeatRows=1)
        tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), blush),
                    ("GRID", (0, 0), (-1, -1), 0.5, border_col),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 6),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        story.append(tbl)

    if include_signature:
        story.append(Paragraph("E. APPLICANT DECLARATION & SIGNATURE", sec_style))
        story.append(
            Paragraph(
                "I certify that all information supplied in this Meridian Credit loan application is true and complete. "
                "I authorize Meridian Credit to verify employment, income, and credit bureau records for underwriting review.",
                cell_muted,
            )
        )
        story.append(Spacer(1, 10))
        sig_tbl = Table(
            [["Applicant Signature: ___________________________________", "Date (YYYY-MM-DD): __________________"]],
            colWidths=[4.5 * inch, 2.9 * inch],
        )
        sig_tbl.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 8.5), ("TEXTCOLOR", (0, 0), (-1, -1), ink)]))
        story.append(sig_tbl)

    doc.build(story)
    return buf.getvalue()


def generate_blank_pdf_template() -> bytes:
    """Generate a printable blank bank-style Meridian Credit PDF loan application form."""
    return _build_pdf_document(
        title="MERIDIAN CREDIT — BLANK LOAN APPLICATION FORM",
        subtitle=(
            f"Template {TEMPLATE_VERSION} • Structured Digital Intake (.xlsx recommended for upload) "
            "• Leave unavailable optional fields blank"
        ),
        meta_pairs=[
            ("Template ID", TEMPLATE_VERSION),
            ("ML Contracts", "Stage 1 (4 features, 0.80) / Stage 2 (24 features, 0.30)"),
        ],
        value_map=None,
        include_signature=True,
    )


def generate_completed_pdf(app_dto: dict[str, Any]) -> bytes:
    """Generate a printable Meridian Credit PDF built strictly from saved MySQL 8 application data."""
    app_code = app_dto.get("id", "UNKNOWN")
    fin = app_dto.get("financial") or {}
    s1 = fin.get("stage1ProxyProb")
    s2 = fin.get("stage2DefaultProb")
    return _build_pdf_document(
        title=f"MERIDIAN CREDIT — LOAN APPLICATION RECORD ({app_code})",
        subtitle="Official Persisted Application Export • Decision-Support Record • Human Underwriting Required",
        meta_pairs=[
            ("Application ID", app_code),
            ("Operational Status", app_dto.get("status", "")),
            ("Submission Date", app_dto.get("submissionDate", "")),
            ("Assigned Officer", app_dto.get("assignedOfficer", "Unassigned")),
            ("Stage 1 Proxy (0.80)", f"{s1 * 100:.1f}%" if s1 is not None else "Not Evaluated"),
            ("Stage 2 Risk (0.30)", f"{s2 * 100:.1f}%" if s2 is not None else "Not Evaluated"),
        ],
        value_map=_extract_saved_field_map(app_dto),
        include_signature=False,
    )


async def handle_excel_upload_preview(
    db: AsyncSession,
    *,
    file: UploadFile,
    actor: AuthenticatedActor,
) -> dict[str, Any]:
    """Loan Officer only: parse uploaded .xlsx form and record audit entry without saving application."""
    if actor.role_key != "loan_officer":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only authorized Loan Officers may upload completed application forms.",
        )

    raw_bytes = await file.read()
    result = parse_and_validate_excel_upload(raw_bytes, file.filename or "uploaded.xlsx")

    db.add(
        AuditLog(
            institution_id=actor.institution_id,
            actor_user_id=actor.user.user_id,
            actor_email=actor.user.email,
            actor_role=actor.role_key,
            event_type="APPLICATION_FORM_PARSED",
            entity_type="application_intake_form",
            entity_id=(file.filename or "uploaded.xlsx")[:64],
            new_state_json={
                "template_version": result["template_version"],
                "valid_for_submission": result["valid_for_submission"],
                "stage2_ready": result["stage2_ready"],
                "unknown_fields": result["unknown_fields"],
                "field_error_count": len(result["field_errors"]),
            },
            summary=f"Parsed Excel intake form '{result['filename']}' for review before confirmation.",
            created_at=utc_now(),
        )
    )
    await db.commit()
    return result
