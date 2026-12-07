# Meridian Credit — Loan Eligibility & Repayment Risk Decision Support

**Meridian Credit** is a full-stack institutional credit underwriting decision-support platform backed by **MySQL 8**, **Python 3.13 + FastAPI**, **HTML5/CSS3/Vanilla JavaScript (ES Modules)**, **Chart.js**, and server-to-server integration with an external two-stage machine learning inference API.

> **Decision-Support Boundary:** Both ML models are decision-support instruments only. Final loan approvals, rejections, and returns require authenticated **Credit Manager** human review with strict Maker-Checker separation.

---

## 1. Project Overview

Financial institutions face two distinct underwriting challenges: early eligibility screening of incoming loan requests and post-funding repayment default risk evaluation. Meridian Credit unifies structured loan intake, document verification, deterministic application integrity screening, two-stage ML inference, stateless What-If scenario testing, Maker-Checker decision governance, portfolio analytics, and immutable audit logging into a single role-scoped web application.

---

## 2. Main Features

- **Role-Scoped Clean RBAC Workspace:** Three distinct institutional personas (**Loan Officer**, **Credit Manager**, **System Administrator**) enforced authoritatively by the FastAPI backend and mirrored cleanly in the frontend navigation and controls.
- **Structured Application Intake:** Manual multi-section entry and official bank Excel template (`.xlsx`) upload with macro/formula sanitization, validation preview, and blank/completed `.xlsx` and `.pdf` exports.
- **Two-Stage ML Assessment:** Live server-to-server integration with **Stage 1 (Random Forest)** and **Stage 2 (LightGBM)** without fabricating missing required features.
- **Stateless What-If Scenario Simulator:** Side-by-side baseline vs. hypothetical sensitivity testing for both Stage 1 and Stage 2 that never modifies persisted MySQL records or lending decisions.
- **17-Rule Application Integrity & Anomaly Detection Engine:** Deterministic screening across 5 categories (`Duplicate Application`, `Duplicate Document` via SHA-256 + MIME verification, `Financial Consistency`, `Employment & Identity Consistency`, `Unusual Application Pattern`) with configurable lookback windows (`1–365` days) and Manager warning acknowledgement gates.
- **Maker-Checker Decision Review:** Mandatory written rationale (≥ 15 characters), two-step confirmation, warning acknowledgement (`HTTP 422 WARNING_ACK_REQUIRED` until explicitly acknowledged), and additive decision history.
- **Reports, Analytics & CSV Exports:** Portfolio KPIs, funnel/risk analytics, Stage 1 vs. Stage 2 evaluation matrix, officer workload, integrity summary, and formula-sanitized CSV exports.
- **System Governance & Live MySQL Telemetry:** Real-time MySQL 8 health/latency overview, 9-entity read-only Record Explorer with secret redaction, append-only Audit Logs with before/after JSON diffs, User/Role administration, and Integrity Rule configuration.

---

## 3. System Architecture

```text
[Browser: Meridian Credit SPA (HTML5 / CSS3 / ES Modules / Chart.js)]
        │  HTTPS + Bearer JWT + HttpOnly Refresh Cookie
        ▼
[FastAPI Application Backend (loan-app-backend, Async SQLAlchemy 2.x + RBAC)]
        ├──► [MySQL 8 Database (21 Normalized Alembic Tables)]
        ├──► [Persistent Document Storage (/var/data/uploads)]
        └──► [External ML Inference API (https://loan-risk-api-g7ij.onrender.com)]
                 ├── POST /predict/stage1  (Random Forest, 4 features, threshold 0.80)
                 └── POST /predict/stage2  (LightGBM, 24 features, threshold 0.30)
```

- The browser never calls the ML inference service directly; FastAPI validates inputs, enforces RBAC, calls the ML service server-to-server with retry handling, persists predictions, and logs audit events.

---

## 4. Technology Stack

| Layer | Technologies |
|---|---|
| **Frontend** | HTML5, CSS3 (design tokens + responsive grid), Vanilla JavaScript (ES Modules), Chart.js 4 |
| **Backend API** | Python 3.13, FastAPI, Uvicorn, Pydantic v2, SQLAlchemy 2.x Async (`aiomysql`), Alembic |
| **Security & Auth** | Argon2id (`argon2-cffi`), HS256 JWT access tokens, SHA-256 hashed `HttpOnly` refresh cookies with rotation & reuse detection, account lockout, rate limiting |
| **Documents & Forms** | `openpyxl` (`.xlsx` generation & sanitized parsing), `reportlab` (`.pdf` generation), magic-byte MIME validation, SHA-256 checksums |
| **Database** | MySQL 8.0+ (21 normalized tables, UTC `DATETIME(6)` timestamps, generated `active_marker` uniqueness constraints) |
| **ML Inference Service** | External FastAPI service on Render (`scikit-learn` Random Forest + `LightGBM`) |
| **Testing & Deployment** | `pytest`, `pytest-asyncio`, `httpx`, Render Blueprint (`render.yaml`) |

---

## 5. Project Folder Structure

```text
.
├── frontend/                     # Static SPA (HTML, CSS, ES Modules, build.py)
│   ├── assets/images/            # Institutional imagery
│   ├── css/                      # Design tokens, base, layout, workspace & page styles
│   ├── js/
│   │   ├── components/           # Brand logo/icons, lock loader, integrity panel
│   │   ├── core/                 # API client, config, hash router, state store
│   │   ├── data/                 # Reference demo catalogs & constants
│   │   ├── services/             # Auth, applications, decisions, integrity, reports, audit
│   │   ├── views/                # Landing, Employee Login (#/login), Stakeholder Select (#/get-started)
│   │   └── workspaces/           # Overview, Applications, New App, Dossier, Decision Review, Reports, Audit
│   ├── build.py                  # Production static build script (injects MERIDIAN_BACKEND_URL)
│   ├── index.html
│   └── runtime-config.js
├── loan-app-backend/             # Authoritative FastAPI + MySQL 8 backend
│   ├── alembic/                  # Database migrations (0001 -> 0003, 21 tables)
│   ├── app/
│   │   ├── api/v1/               # FastAPI routers (auth, applications, decisions, integrity, reports, governance)
│   │   ├── core/                 # Config, async DB engine, security, RBAC, rate limiting
│   │   ├── models/               # SQLAlchemy 2.x ORM models (21 tables)
│   │   ├── schemas/              # Pydantic v2 request/response contracts
│   │   └── services/             # Domain services, ML gateway, Integrity Engine, Excel/PDF forms
│   ├── scripts/                  # Production admin bootstrap, local demo seeder, MySQL setup SQL
│   ├── tests/                    # Automated unit, RBAC, DB migration, integrity, form & ML integration tests
│   ├── .env.example              # Safe placeholder environment variable template
│   └── requirements.txt
├── notebooks/                    # ML research & evaluation notebooks
├── scripts/                      # Local Windows startup scripts (start_local.ps1, start_backend.ps1, start_frontend.ps1)
├── render.yaml                   # Render Blueprint (API web service + static frontend)
├── LOCAL_SETUP.md                # Detailed local MySQL 8 setup guide
├── DEMONSTRATION_GUIDE.md        # Guided walkthrough for local demonstrations
└── MANUAL_RUN_COMMANDS.md        # Manual terminal command reference
```

---

## 6. Three Stakeholder Roles & Permissions

| Role | Authorized Capabilities | Explicit Boundaries |
|---|---|---|
| **Loan Officer** (`loan_officer`) | Assigned Applications, New Loan Application (Manual & `.xlsx` upload), Financial Profile Editing, Document Upload & Verification, Stage 1 & Stage 2 ML Checks, What-If Simulator, Application Integrity Checks & Finding Reviews, Internal Notes, Ready for Decision Review handoff, Scoped Reports | Cannot approve/reject/return loans, cannot assign officers, cannot view unassigned/other officers' applications, cannot access Audit Logs or Admin Governance (`HTTP 403`). |
| **Credit Manager** (`manager`) | Institution-wide Portfolio Overview & Applications, Officer Assignment, Decision Review Queue & Dossier, Approve / Reject / Return (Maker-Checker), Application Integrity Oversight, Reopen Resolved Findings, Integrity Warning Acknowledgement, Institution-wide Reports & CSV Exports, Audit Logs | Cannot create loan applications, cannot manage system users/roles, cannot alter integrity rule configurations (`HTTP 403`). |
| **System Administrator** (`admin`) | User & Role Management (provision accounts, activate/deactivate), Live MySQL 8 Database Overview, 9-Entity Read-Only Record Explorer (secrets redacted), Audit Logs, 17-Rule Integrity & Lookback Window Configuration | Cannot create loan applications, cannot edit borrower financials, cannot make lending approval/rejection decisions (`HTTP 403`). |

---

## 7. Stage 1 — Eligibility Prediction (Random Forest)

- **Endpoint:** `POST /predict/stage1` (proxied via `POST /api/v1/applications/{app_code}/predictions/stage1`)
- **Algorithm:** Random Forest Classifier
- **Exact Input Features (4):** `loan_amount`, `dti_percent`, `employment_length`, `state`
- **Decision Threshold:** `0.80`
- **Evaluation Metrics:** ROC-AUC `0.9463` | Accuracy `94.97%`
- **Interpretation:** Predicts a historical accepted-vs-rejected screening proxy. Used strictly as an early decision-support indicator.

---

## 8. Stage 2 — Repayment Risk Prediction (LightGBM)

- **Endpoint:** `POST /predict/stage2` (proxied via `POST /api/v1/applications/{app_code}/predictions/stage2`)
- **Algorithm:** LightGBM Classifier
- **Exact Input Features (24):** `loan_amnt`, `term`, `int_rate`, `installment`, `annual_inc`, `dti`, `fico_range_low`, `open_acc`, `pub_rec`, `revol_bal`, `revol_util`, `total_acc`, `delinq_2yrs`, `inq_last_6mths`, `mort_acc`, `total_rev_hi_lim`, `credit_age_years`, `emp_length`, `home_ownership`, `verification_status`, `purpose`, `addr_state`, `application_type`, `sub_grade`
- **Decision Threshold:** `0.30` (probabilities `≥ 0.30` trigger elevated repayment-risk review)
- **Evaluation Metrics:** ROC-AUC `0.7061` | Accuracy `67.87%` | Default Recall `60.21%`
- **No-Fabrication Guarantee:** Missing required Stage 2 fields remain `NULL` in MySQL and return `HTTP 422 STAGE2_MISSING_FEATURES` with the exact list of missing fields rather than fabricating placeholder values.

---

## 9. Existing Deployed ML API Integration

- **Base URL:** `https://loan-risk-api-g7ij.onrender.com` (preserved untouched — never retrained, modified, or redeployed by this repository).
- **Gateway Module:** `loan-app-backend/app/services/ml_client_service.py` handles strict payload validation, retry/timeout resilience, upstream response schema verification, MySQL persistence (`model_predictions`), and stateless What-If comparisons (`/simulate/stage1`, `/simulate/stage2`).

---

## 10. MySQL 8 Database Structure & Setup

Meridian Credit uses **21 normalized MySQL 8 tables** managed exclusively by Alembic migrations (`0001_initial_schema` → `0002_applicant_intake_fields` → `0003_application_integrity`):

- **Identity & Security:** `institutions`, `roles`, `permissions`, `role_permissions`, `users`, `user_sessions`
- **Applications & Underwriting:** `loan_applications`, `applicant_financial_profiles`, `application_documents`, `application_assignments`, `internal_notes`, `model_predictions`, `manager_decisions`, `application_status_history`
- **Integrity & Governance:** `integrity_checks`, `integrity_findings`, `integrity_reviews`, `integrity_rule_configs`, `audit_logs`, `overview_snapshots`, `alembic_version`

Create local dev/test databases using `loan-app-backend/scripts/setup_local_mysql.sql`, then apply migrations:

```powershell
cd loan-app-backend
.\.venv\Scripts\python.exe -m alembic upgrade head
```

---

## 11. Environment Variable Reference

Copy `loan-app-backend/.env.example` to `loan-app-backend/.env` for local development (never commit `.env`):

| Variable | Required | Description |
|---|---|---|
| `ENVIRONMENT` | Yes | `development`, `test`, `staging`, or `production` |
| `DATABASE_URL` | Yes | Async MySQL 8 URL: `mysql+aiomysql://USER:PASS@HOST:3306/DB` |
| `TEST_DATABASE_URL` | Tests | Dedicated MySQL 8 test database URL (`mysql+aiomysql://...`) |
| `JWT_SECRET_KEY` | Yes | Random secret (minimum 32 chars; auto-generated on Render) |
| `COOKIE_SECURE` | Yes | `false` locally over HTTP; `true` in production HTTPS |
| `COOKIE_SAMESITE` | Yes | `lax` locally; `none` in cross-origin Render production |
| `CORS_ALLOWED_ORIGINS` | Yes | Comma-separated exact frontend origins (no trailing slash) |
| `ML_API_BASE_URL` | Yes | `https://loan-risk-api-g7ij.onrender.com` |
| `UPLOAD_STORAGE_DIR` | Yes | `./var/uploads` locally; `/var/data/uploads` on Render |
| `ALLOW_DEMO_SEED` | No | `false` in production; `true` locally to enable demo seeding & `#/get-started` |
| `DEMO_SEED_PASSWORD` | Local Seed | Explicit password used only when running `scripts/seed_demo_data.py` locally |

---

## 12. Local Installation & Execution

See [LOCAL_SETUP.md](./LOCAL_SETUP.md) and [MANUAL_RUN_COMMANDS.md](./MANUAL_RUN_COMMANDS.md) for complete setup details.

```powershell
# 1. Backend virtual environment & dependencies
cd loan-app-backend
python -m venv .venv
.\.venv\Scripts\pip.exe install -r requirements.txt -r requirements-dev.txt
.\.venv\Scripts\python.exe -m alembic upgrade head

# 2. (Optional local dev only) Seed demo data with ALLOW_DEMO_SEED=true
.\.venv\Scripts\python.exe scripts/seed_demo_data.py

# 3. Start Backend (:8001) + Frontend (:5500)
cd ..
.\scripts\start_local.ps1
```

Open `http://127.0.0.1:5500/?backend=http://127.0.0.1:8001` in your browser.

---

## 13. API Documentation & Key Endpoints

When running locally, interactive OpenAPI / Swagger docs are available at `http://127.0.0.1:8001/docs`.

- **Health:** `GET /health`
- **Auth:** `POST /api/v1/auth/login`, `POST /api/v1/auth/refresh`, `POST /api/v1/auth/logout`, `GET /api/v1/auth/me`, `GET /api/v1/auth/demo-stakeholders`, `POST /api/v1/auth/demo-entry`
- **Applications & Intake:** `GET/POST /api/v1/applications`, `GET /api/v1/applications/{code}`, `PATCH /api/v1/applications/{code}/financial-profile`, `PATCH /api/v1/applications/{code}/status`, `POST /api/v1/applications/{code}/assign`, `GET /api/v1/applications/templates/blank.xlsx`, `POST /api/v1/applications/import-excel`, `GET /api/v1/applications/{code}/export.xlsx`
- **Documents:** `POST /api/v1/applications/{code}/documents/{doc_id}/upload`, `PATCH /api/v1/applications/{code}/documents/{doc_id}`, `GET /api/v1/applications/{code}/documents/{doc_id}/download`
- **ML & What-If Simulator:** `POST /api/v1/applications/{code}/predictions/stage1`, `POST /api/v1/applications/{code}/predictions/stage2`, `POST /api/v1/applications/{code}/simulate/stage1`, `POST /api/v1/applications/{code}/simulate/stage2`
- **Application Integrity:** `POST /api/v1/applications/{code}/integrity-checks`, `GET /api/v1/applications/{code}/integrity-findings`, `PATCH /api/v1/integrity-findings/{id}/review`, `POST /api/v1/integrity-findings/{id}/resolve`, `POST /api/v1/integrity-findings/{id}/reopen`, `GET/PATCH /api/v1/integrity/rules`
- **Decisions, Reports & Governance:** `GET /api/v1/decisions/queue`, `POST /api/v1/applications/{code}/decisions`, `GET /api/v1/reports/summary`, `GET /api/v1/reports/integrity`, `GET /api/v1/reports/*.csv`, `GET /api/v1/audit-logs`, `GET /api/v1/database/overview`, `GET /api/v1/database/explorer/{entity}`, `GET/POST/PATCH /api/v1/admin/users`

---

## 14. Testing Instructions

```powershell
# Backend test suite (against dedicated TEST_DATABASE_URL in MySQL 8)
cd loan-app-backend
.\.venv\Scripts\python.exe -m pytest -v

# Include live external Render ML API contract verification
$env:RUN_LIVE_ML_TEST = "1"
.\.venv\Scripts\python.exe -m pytest -v

# Frontend JavaScript syntax check (all ES modules)
cd ..
Get-ChildItem frontend\js -Recurse -Filter *.js | ForEach-Object { node --check $_.FullName }

# Production frontend static build check
$env:MERIDIAN_BACKEND_URL = "https://meridian-credit-api.onrender.com"
python frontend/build.py
```

---

## 15. Render Deployment Instructions

The root [`render.yaml`](./render.yaml) Blueprint defines two services:

1. **`meridian-credit-api` (Python Web Service, `rootDir: loan-app-backend`):**
   - Build: `pip install -r requirements.txt`
   - Start: `alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT`
   - Health Check: `/health`
   - Persistent Disk: `/var/data` (`UPLOAD_STORAGE_DIR=/var/data/uploads`)
   - Cross-Origin Cookies: `COOKIE_SECURE=true`, `COOKIE_SAMESITE=none`
   - Demo Seeding: `ALLOW_DEMO_SEED=false` (automatically redirects `#/get-started` to `#/login` in production)
2. **`meridian-credit-frontend` (Static Site, `rootDir: frontend`):**
   - Build: `python build.py` (writes `dist/runtime-config.js` from `MERIDIAN_BACKEND_URL`)
   - Publish Path: `dist`

### Required Manual Values Before Syncing the Blueprint
Meridian Credit requires an **external MySQL 8 database** (Render's managed database is PostgreSQL and not compatible):

1. **`DATABASE_URL`**: `mysql+aiomysql://USER:PASSWORD@HOST:PORT/DATABASE` (provision an external MySQL 8 instance such as Aiven, PlanetScale/AWS RDS/Azure/DigitalOcean MySQL 8, allow Render egress, and URL-encode special characters).
2. **`CORS_ALLOWED_ORIGINS`**: Exact HTTPS origin of the deployed static site (e.g., `https://meridian-credit-frontend.onrender.com`, no trailing slash).

### Provisioning the First Production System Administrator
After the first API deploy succeeds and applies Alembic migrations:
1. Temporarily set `BOOTSTRAP_ADMIN_EMAIL`, `BOOTSTRAP_ADMIN_FULL_NAME`, and `BOOTSTRAP_ADMIN_PASSWORD` (12+ characters) in the `meridian-credit-api` environment.
2. Open the Render Shell for `meridian-credit-api` and run:
   ```bash
   python scripts/bootstrap_admin.py
   ```
3. Immediately remove the three temporary `BOOTSTRAP_ADMIN_*` environment variables.
4. Sign in at `https://<your-frontend-url>/#/login` as System Admin and provision Loan Officer and Credit Manager accounts via **System Governance → User & Role Management**.

---

## 16. Known Limitations & Troubleshooting

- **External ML Cold Starts:** The hosted ML API (`https://loan-risk-api-g7ij.onrender.com`) runs on Render and may take 15–35 seconds to respond on the first request after inactivity. Both the FastAPI gateway and frontend timeout (`45s`) accommodate this automatically.
- **Stage 2 Missing Features (`HTTP 422`):** By design, Stage 2 blocks inference if any of the 24 required credit-bureau/loan-term fields is missing (`NULL`). Complete those fields in the **Financial Profile Editor** before running Stage 2.
- **Cross-Origin Refresh Cookies in Production:** Ensure `COOKIE_SECURE=true`, `COOKIE_SAMESITE=none`, and `CORS_ALLOWED_ORIGINS` matches the exact deployed frontend HTTPS origin (no trailing slash).
- **MySQL Driver Requirement:** `DATABASE_URL` must start with `mysql+aiomysql://`; synchronous `pymysql` URLs are rejected on startup by configuration validation.
