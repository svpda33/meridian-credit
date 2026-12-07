# Meridian Credit — Loan Eligibility & Repayment Risk Decision Support

**Meridian Credit** is a full-stack credit underwriting decision-support application backed by **MySQL 8**, **Python 3.13 + FastAPI**, **HTML5/CSS3/Vanilla JavaScript ES modules**, **Chart.js**, and server-to-server integration with an external ML inference service.

> **Decision-Support Boundary:** Both ML models are decision-support tools only. Final loan approvals, rejections, and returns require authenticated **Credit Manager** human review with Maker-Checker separation.

---

## Architecture Overview

| Layer | Technology | Location |
|---|---|---|
| Frontend Web Workspace | HTML5, CSS3, Vanilla JS ES Modules, Chart.js 4 | `frontend/` |
| Main Application API | Python 3.13, FastAPI, SQLAlchemy 2.x Async (`aiomysql`), Alembic, Argon2id, JWT | `loan-app-backend/` |
| Relational Database | MySQL 8 (21 normalized tables, generated `active_marker` constraints, UTC timestamps) | Local `MySQL80` |
| External ML Inference Service | FastAPI + Scikit-learn Random Forest (Stage 1) & LightGBM (Stage 2) — untouched on Render | `https://loan-risk-api-g7ij.onrender.com` |
| ML Research & Artifacts | Research notebooks are retained; datasets and fitted models are local-only and are not needed by Meridian's external ML integration | `notebooks/` |

---

## Three Primary Stakeholders (RBAC & Local Stakeholder Entry)

Clicking **Get Started** opens the compact **Stakeholder Selection** screen (`#/get-started`), backed by `POST /api/v1/auth/demo-entry` (strictly enabled only when `ALLOW_DEMO_SEED=true` in non-production environments; issues a genuine revocable MySQL `UserSession`, `HttpOnly` refresh cookie, HS256 JWT, and `AUTH_DEMO_ROLE_ENTRY` audit log):

1. **System Admin (`admin@meridiancredit.io`)**: User/role management, system overview, live MySQL 8 database telemetry & read-only Record Explorer, and security audit ledger (no application creation or lending decision authority).
2. **Loan Officer (`ananya.rao@meridiancredit.io`)**: Exclusive new loan application intake (`#/workspace/applications/new` — manual entry or structured `.xlsx` template upload with review/confirmation), blank & completed Excel/PDF exports, financial profile & document verification, Stage 1/Stage 2 ML checks, officer recommendations, and What-If Scenario Simulator (assigned scope).
3. **Credit Manager (`manager@meridiancredit.io`)**: Institution-wide application review, officer assignment, final Approve / Reject / Return decisions (enforcing Maker-Checker separation), portfolio & academic evaluation reports, completed application exports, and authorized audit trail access.

## Application Intake & Document Export APIs

- `GET /api/v1/auth/demo-stakeholders`, `POST /api/v1/auth/demo-entry` — backend-controlled local stakeholder entry
- `GET /api/v1/applications/templates/blank.xlsx`, `GET /api/v1/applications/templates/blank.pdf` — blank Meridian Credit loan application templates (`MC-APP-TEMPLATE-V1`)
- `POST /api/v1/applications/import-excel` — Loan Officer only: validates `.xlsx` structure/size/macros/formulas, extracts & normalizes fields, reports unknown fields/errors without saving until confirmed
- `GET /api/v1/applications/{app_code}/export.xlsx`, `GET /api/v1/applications/{app_code}/export.pdf` — completed Excel & printable PDF exports generated directly from saved MySQL 8 records

## Application Integrity & Anomaly Detection Engine

Database-backed deterministic integrity engine integrated into **Application Details**, **Manager Decision Review**, **Reports & Analytics** (Section 6 + CSV export), and **Audit Logs** across 4 normalized MySQL 8 tables (`integrity_checks`, `integrity_findings`, `integrity_reviews`, `integrity_rule_configs`):

- **5 Deterministic Rule Categories:** Duplicate Applications, Duplicate Documents (SHA-256 checksum & metadata consistency), Financial Information Consistency, Employment & Identity Consistency (with casing/spacing/suffix normalization), and Unusual Application Patterns.
- **Human-in-the-Loop Governance:** Findings use structured non-accusatory classifications (`Confirmed Data Mismatch`, `Possible Duplicate`, `Incomplete Record`, `Unverified Pattern`), support idempotent re-scans, preserve immutable review history, and require explicit Credit Manager warning acknowledgement for unresolved `High`/`Medium` findings without auto-rejecting or auto-approving.
- **Endpoints:** `POST /api/v1/applications/{app_code}/integrity-checks`, `GET /api/v1/applications/{app_code}/integrity-findings`, `GET /api/v1/integrity-findings/{finding_id}`, `PATCH /api/v1/integrity-findings/{finding_id}/review`, `POST /api/v1/integrity-findings/{finding_id}/resolve`, `POST /api/v1/integrity-findings/{finding_id}/false-positive`, `POST /api/v1/integrity-findings/{finding_id}/reopen`, `GET/PATCH /api/v1/integrity/rules`, `GET /api/v1/reports/integrity`, and `GET /api/v1/reports/integrity.csv`.

---

## Two-Stage ML Contracts (Preserved Unchanged)

- **Stage 1 (`POST /predict/stage1`, Threshold `0.80`):** Historical accepted-vs-rejected proxy using Random Forest across exactly 4 inputs (`loan_amount`, `dti_percent`, `employment_length`, `state`).
- **Stage 2 (`POST /predict/stage2`, Threshold `0.30`):** Future repayment-risk flag using LightGBM across strictly 24 validated inputs. Missing loan terms stay `NULL` and are never fabricated.

---

## Quick Local Startup (Windows)

See [LOCAL_SETUP.md](./LOCAL_SETUP.md) for MySQL 8 setup and [DEMONSTRATION_GUIDE.md](./DEMONSTRATION_GUIDE.md) for the step-by-step walkthrough.

```powershell
# Start Backend + Frontend locally:
.\scripts\start_local.ps1
```

Open: `http://localhost:5500/?backend=http://127.0.0.1:8001`

---

## Render Deployment

The root [`render.yaml`](./render.yaml) Blueprint defines a static frontend and a separate FastAPI backend. The backend runs Alembic `upgrade head` before Uvicorn starts, binds to Render's `$PORT`, checks `/health`, and stores uploaded documents on a persistent disk. The frontend build injects the API URL from Render's `RENDER_EXTERNAL_URL`; the existing ML service remains an external dependency and is not included in this deployment.

Meridian Credit requires an **external MySQL 8 database**; Render Blueprint databases are PostgreSQL and are not compatible with this application. Before syncing the Blueprint, provide:

- `DATABASE_URL`: `mysql+aiomysql://USER:PASSWORD@HOST:PORT/DATABASE` for an externally hosted MySQL 8 database. Create the database and least-privilege application user first, enable network access from Render, and URL-encode reserved characters in credentials.
- `CORS_ALLOWED_ORIGINS`: the exact HTTPS origin of the deployed Meridian Credit frontend (no path or trailing slash).

Render generates `JWT_SECRET_KEY`. The Blueprint sets production cookies to `Secure`, disables demo seeding, and mounts persistent document storage at `/var/data`. Do not deploy until the external database is provisioned and both required values are configured. Apply the existing Alembic migrations; do not run the demo seeder against production.

The production schema does not contain a default administrator. After the first API deploy has applied migrations, temporarily set `BOOTSTRAP_ADMIN_EMAIL`, `BOOTSTRAP_ADMIN_FULL_NAME`, and `BOOTSTRAP_ADMIN_PASSWORD` in the API environment, then run `python scripts/bootstrap_admin.py` from the backend service shell. The production-only command validates the password, serializes concurrent runs, refuses to proceed if any admin already exists, and creates only role/permission metadata, the initial admin, and its audit event. Remove the temporary bootstrap variables after it succeeds; never activate demo accounts in production.
