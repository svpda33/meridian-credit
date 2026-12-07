# Meridian Credit — 15–20 Minute College Demonstration Guide

Follow this structured script to demonstrate the full Meridian Credit local architecture (**Frontend + FastAPI + MySQL 8 + Render ML API**) end-to-end.

---

## Pre-Demo Preparation

1. Start local MySQL 8 (`MySQL80`), verify migrations (`alembic upgrade head`), and seed the baseline dataset (`python scripts/seed_demo_data.py --activate-dev-accounts`).
2. Start backend & frontend using `.\scripts\start_local.ps1`.
3. Open `http://localhost:5500/?backend=http://127.0.0.1:8001` in a clean browser window.
4. Keep **MySQL Workbench** open and connected to `meridian_credit_dev` for Step 8.

### Seeded vs Live Demonstration Data

- **Pre-seeded baseline:** 14 interactive application records (`MC-2026-1047` .. `MC-2026-1060`) + 1 isolated 148-record illustrative Overview snapshot (`overview_portfolio_snapshots`).
- **Created live during demo:** Any application submitted in Step 2 (e.g., `MC-2026-1069+`), uploaded files, financial edits, live ML runs, Manager decisions, and resulting `audit_logs` rows.

---

## Demonstration Accounts (Use `DEMO_SEED_PASSWORD` from `.env`)

| Role | Email | Authority Boundary |
|---|---|---|
| **System Admin** | `admin@meridiancredit.io` | User/role governance, Live MySQL Database Overview, Record Explorer, Audit Trail (no approval authority) |
| **Loan Officer** | `ananya.rao@meridiancredit.io` | Intake, financial profile & document verification, ML runs, What-If Simulator (assigned applications only) |
| **Credit Manager** | `manager@meridiancredit.io` | Review all dossiers, assign officers, Approve / Reject / Return (Maker-Checker enforced), Reports & Audit Trail |

---

## Step-by-Step Walkthrough (15–20 Minutes)

### 1. Stakeholder Entry & Live MySQL 8 Database Overview (3 min)
1. Click **Get Started** on the Landing Page -> opens compact **Select Stakeholder** screen (`#/get-started`).
2. Click **System Admin** (`admin@meridiancredit.io`) -> authenticates via `POST /api/v1/auth/demo-entry` and lands on **Audit** (`#/workspace/audit`), showing **Live DB Overview**, **Record Explorer**, **Audit Logs** (`AUTH_DEMO_ROLE_ENTRY`), and **User Governance**.
3. Highlight:
   - Live MySQL 8 server version, database name (`meridian_credit_dev`), ping latency (ms), and real row counts (`SELECT COUNT(*)`, `GROUP BY status`).
   - Open **Record Explorer** (`users`, `loan_applications`, `audit_logs`) — note password hashes and session tokens are strictly redacted and unrestricted SQL is disallowed.
4. Click **Sign Out** (returns to `#/get-started`).

### 2. Loan Officer New Loan Application Intake — Manual or Excel Upload (3 min)
1. Click **Loan Officer** (`ananya.rao@meridiancredit.io`). Note **Audit** is hidden and **New Application** (`#/workspace/applications/new`) is visible exclusively to Loan Officers.
2. Open **+ New Loan Application** (`#/workspace/applications/new`):
   - Click **Download Blank Loan Application Form (.xlsx)** (or **Blank Printable Form (PDF)**) to show the formatted `MC-APP-TEMPLATE-V1` bank template with zero fabricated defaults.
   - **Method A (Manual Entry):** Enter Applicant, Loan, Financial, and Stage 2 Credit fields with inline validation.
   - **Method B (Upload Completed Excel):** Upload a completed `.xlsx` template via **Upload Completed Loan Application**, inspect the **Extracted Form Review** banner (errors, missing required/Stage 2 fields, unknown fields), make any corrections in the form, and click **Confirm & Submit Extracted Application**.
   - On the confirmation card (and on Application Details), demonstrate **Download Completed Application — Excel** and **Download Printable Application — PDF** generated directly from MySQL 8.

### 3. Financial Profile, Document Verification & Application Integrity Check (4 min)
1. On the newly created Application Details page, click **Edit Financial / Stage 2 Terms** to inspect/save bureau fields and the 7 credit-offer terms (`int_rate`, `installment`, `pub_rec`, `mort_acc`, `total_rev_hi_lim`, `application_type`, `sub_grade`).
2. Upload a verification document (PDF/PNG/JPEG) and update required checklist items to `Verified`.
3. **Application Integrity Demonstration (Synthetic Test Case):**
   - Create two clearly labelled synthetic test applications (`[Synthetic Test] Arjun Nair` #1 & #2) with matching email/phone, upload the same test PDF to both, and enter a deliberate financial mismatch on #2 (e.g., Annual Income `$120,000` vs Monthly Income `$6,000`).
   - Scroll to **Application Integrity & Anomaly Review** (`#sec-integrity`) on #2 and click **Run Integrity Check**.
   - Show the deterministic findings: Duplicate Application (`DUP_APP_EXACT_IDENTITY`), Duplicate Document SHA-256 (`DUP_DOC_CROSS_APP_SHARED`), Financial Mismatch (`FIN_ANNUAL_MONTHLY_MISMATCH`), and Rapid Repeat Submission (`PAT_RAPID_REPEAT_SUBMISSIONS`).
   - Add a review comment and resolve one finding with a documented reason while leaving at least one `High`/`Medium` finding `Open`.
4. Add an `Officer Recommendation` note and advance workflow status to `Ready for Decision Review`.

### 4. Stage 1 & Stage 2 ML Assessments (2 min)
1. Click **Run Stage 1 (0.80)** -> FastAPI calls `https://loan-risk-api-g7ij.onrender.com/predict/stage1` with exact 4 fields and saves the live prediction row.
2. Click **Run Stage 2 (0.30)** -> FastAPI validates all 24 fields (never fabricating missing inputs) and calls `/predict/stage2`.

### 5. What-If Loan Scenario Simulator (3 min)
1. Scroll to **What-If Scenario Simulator** on the same Application Details page and click **Open Simulator**.
2. Adjust hypothetical **DTI (%)** or **Loan Amount** under Stage 1 (and optionally switch to Stage 2 if all 24 terms were entered) and click **Run Simulation**.
3. Show the **Original Baseline** vs **Hypothetical Scenario** side-by-side probabilities and percentage-point delta.
4. Emphasize safeguards: labeled hypothetical, never alters the application record, never creates predictions/decisions. Click **Reset Scenario**.

### 6. Manager Decision Review & Maker-Checker Safeguard (3 min)
1. Sign out and sign in as **Credit Manager** (`manager@meridiancredit.io`).
2. Open **Decision Review** (`#/workspace/decision-review`), verify strict separation between `Ready for Decision Review` and `Escalated for Manager Review`.
3. Open the newly submitted dossier, review Risk Assessment, Checklist, and Officer Recommendation.
4. Enter a >=15 character written rationale, select a Reason Category, click **Approve**, verify that unresolved `High`/`Medium` integrity findings require checking the warnings acknowledgement box (logging `INTEGRITY_MANAGER_ACKNOWLEDGED`), and confirm.
5. Open **Reports** (`#/workspace/reports`) and show Section 5 (**Validated Model Evaluation & Governance**) and Section 6 (**Application Integrity & Anomaly Analytics** with Severity/Category/Status filters and **Export Integrity CSV**).

### 7. Audit Dashboard Verification (2 min)
1. Open **Audit** (`#/workspace/audit`) as Manager or re-login as Admin -> **Audit Logs**.
2. Filter by the newly created application code (e.g., `MC-2026-1069`) to show every timestamped action (`APPLICATION_CREATED`, `DOCUMENT_UPLOADED`, `DOCUMENT_VERIFICATION_UPDATED`, `ML_STAGE1_EVALUATED`, `DECISION_APPROVED`) with actor, role, and JSON before/after states.

### 8. Independent MySQL Workbench Verification (2 min)
Run these read-only verification queries in **MySQL Workbench** (`USE meridian_credit_dev;`):

```sql
-- 1. Confirm newly created live application & final status
SELECT application_id, application_code, applicant_name, status, data_origin, updated_at
FROM loan_applications
ORDER BY application_id DESC
LIMIT 5;

-- 2. Confirm additive manager decision + frozen JSON evidence snapshot
SELECT decision_id, application_id, outcome, reason_code, decided_by_user_id, decided_by_role, decided_at
FROM manager_decisions
ORDER BY decision_id DESC
LIMIT 5;

-- 3. Confirm live ML predictions saved separately from hypothetical What-If simulations
SELECT prediction_id, application_id, stage, prediction_origin, probability, threshold, created_at
FROM model_predictions
ORDER BY prediction_id DESC
LIMIT 5;

-- 4. Confirm append-only audit trail persisted in MySQL 8
SELECT audit_id, event_type, entity_id, actor_email, actor_role, summary, created_at
FROM audit_logs
ORDER BY audit_id DESC
LIMIT 12;

-- 5. Confirm Application Integrity scans, findings & immutable review trail
SELECT finding_code, rule_id, severity, classification, status, detected_at
FROM integrity_findings
ORDER BY finding_id DESC
LIMIT 10;

SELECT review_id, finding_id, action, previous_status, new_status, actor_role, created_at
FROM integrity_reviews
ORDER BY review_id DESC
LIMIT 10;
```
