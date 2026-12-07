# Meridian Credit

**A human-governed loan underwriting workspace for eligibility screening, repayment-risk review, and auditable lending decisions.**

Meridian Credit combines a role-based web application, a FastAPI backend, MySQL persistence, and an external two-stage ML inference service. It supports loan intake, document verification, scenario analysis, application-integrity checks, and Maker-Checker decision review.

![Meridian Credit application landing page](docs/images/meridian-credit-cover.png)

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white">
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-API-009688?logo=fastapi&logoColor=white">
  <img alt="MySQL" src="https://img.shields.io/badge/MySQL-8-4479A1?logo=mysql&logoColor=white">
  <img alt="JavaScript" src="https://img.shields.io/badge/JavaScript-ES_Modules-F7DF1E?logo=javascript&logoColor=black">
  <img alt="Chart.js" src="https://img.shields.io/badge/Charts-Chart.js-FF6384?logo=chartdotjs&logoColor=white">
  <img alt="Tests" src="https://img.shields.io/badge/Tests-pytest-0A9EDC?logo=pytest&logoColor=white">
</p>

## Overview

Credit teams need a consistent way to collect loan information, identify records requiring human attention, understand model outputs, and document final decisions. Meridian Credit brings those steps into one application while keeping authority and accountability with authorized staff.

The platform has three stakeholder roles:

| Role | Main responsibilities |
|---|---|
| **Loan Officer** | Create and maintain assigned applications, review documents, run assessments, and prepare cases for decision review. |
| **Credit Manager** | Review institution-wide cases, assess findings, and record approve, reject, or return decisions. |
| **System Administrator** | Manage user access, inspect operational records, and configure integrity rules. |

![Stakeholder role selection in the actual application](docs/images/stakeholder-workspaces.png)

## Features

- **Loan intake and case management:** Manual application entry, Excel import/export, document verification, notes, assignments, and status history.
- **Two-stage ML assessment:** Existing Random Forest and LightGBM inference is called server-to-server by the backend.
- **What-If Simulator:** Compare baseline and hypothetical inputs without changing the saved application or creating a lending decision.
- **Application integrity checks:** Deterministic duplicate and consistency checks produce review findings; a finding is not treated as proof of fraud.
- **Maker-Checker workflow:** Loan Officers prepare cases; authorized Credit Managers record the final decision with a written rationale, confirmation, and applicable warning acknowledgement.
- **Audit and reporting:** Role-scoped portfolio reports, CSV exports, and audit history.

<p>
  <img src="docs/images/what-if-integrity.png" alt="What-If Simulator and application integrity panel" width="49%">
  <img src="docs/images/manager-decision-review.png" alt="Credit Manager decision review workspace" width="49%">
</p>

## Architecture

```mermaid
flowchart LR
    Browser["Browser SPA<br/>HTML · CSS · JavaScript · Chart.js"]
    API["Meridian backend<br/>FastAPI · authentication · RBAC"]
    DB[("MySQL 8<br/>application data · audit history · document blobs")]
    ML["Existing external ML API<br/>Stage 1 Random Forest<br/>Stage 2 LightGBM"]
    Browser -->|"HTTPS / JSON · authenticated requests"| API
    API <-->|"async SQLAlchemy · Alembic"| DB
    API -->|"server-to-server HTTPS"| ML
```

The browser communicates with Meridian's FastAPI backend; it does not call the ML service directly. The backend validates requests, applies authorization, persists assessment results, and records relevant workflow activity. The ML API is a separate existing service and is not part of this repository's deployment changes.

## ML pipeline and What-If analysis

| Stage | Model | Purpose | Inputs and interpretation |
|---|---|---|---|
| **1 — Eligibility screening** | Random Forest | Early screening against a historical acceptance proxy. | Four features: loan amount, DTI, employment length, and state. A 0.80 threshold is used by the integration. |
| **2 — Repayment risk** | LightGBM | Estimate repayment risk using loan and credit-profile attributes. | 24 features. A 0.30 threshold marks elevated risk for review. Incomplete required inputs are reported rather than fabricated. |

Both stages provide decision support only. The What-If Simulator submits hypothetical values for comparison; it is stateless and does not persist scenario inputs, alter the application, or make a lending decision.

> **Important:** ML scores are advisory signals for trained human reviewers. They do **not** automatically approve, reject, or return a loan. Authorized staff make and record lending decisions.

## Security and governance

- Backend-enforced role-based access control and institution-scoped access.
- Password hashing, signed access tokens, revocable/rotating refresh sessions, secure cookie settings, and login protections.
- Uploaded documents are type-checked and SHA-256 hashed; migration `0004` adds a separate MySQL `LONGBLOB` table for document bytes.
- Audit events and decision history support review of changes and actions.
- Maker-Checker separation prevents Loan Officers and System Administrators from making lending decisions.
- Integrity findings require human review; manager acknowledgement is part of the governed decision flow where warnings apply.

## Database and document storage

MySQL 8 stores identity, applications, financial profiles, document metadata, predictions, decisions, workflow history, integrity findings, and audit records. Alembic manages schema changes.

The existing schema contains 21 tables. Alembic revision `0004_document_blob_storage` adds `application_document_blobs` as a separate table for uploaded file bytes; after applying that revision, the schema contains 22 tables. This README update does not run migrations or change any database.

## Technology

| Area | Stack |
|---|---|
| Frontend | HTML5, CSS3, JavaScript ES modules, Chart.js |
| Backend | Python 3.13, FastAPI, Pydantic, Uvicorn |
| Persistence | MySQL 8, SQLAlchemy async, Alembic |
| Documents | `openpyxl`, `reportlab`, MIME validation, SHA-256 |
| Inference | External FastAPI service: Random Forest and LightGBM |
| Tests | `pytest`, `pytest-asyncio`, `httpx` |

## API and project layout

The versioned API is under `/api/v1`; local interactive OpenAPI documentation is available at `http://127.0.0.1:8001/docs`. Main route groups cover authentication, applications, documents, predictions and simulation, decisions, integrity, reports, audit, and administration. The health endpoint is `/health`.

```text
frontend/                      Static SPA and production build script
loan-app-backend/
  app/api/v1/                  Versioned API routers
  app/core/                    Settings, database, security, and authorization
  app/models/                  SQLAlchemy models
  app/services/                Application, document, integrity, and ML services
  alembic/versions/             Database migration history
  tests/                       Backend unit and integration tests
docs/images/                   README cover and actual UI screenshots
scripts/                       Local Windows startup helpers
render.yaml                    Render Blueprint configuration
LOCAL_SETUP.md                 Detailed Windows/MySQL setup guide
```

## Run locally

Prerequisites: Windows PowerShell, Python 3.13, and MySQL 8. Use a dedicated local development database and a separate test database. Do not use production credentials or databases for local testing.

```powershell
# Configure a local environment; keep .env out of Git.
cd loan-app-backend
Copy-Item .env.example .env
```

Set placeholders in `loan-app-backend\.env` for `DATABASE_URL`, `TEST_DATABASE_URL`, a randomly generated `JWT_SECRET_KEY`, `CORS_ALLOWED_ORIGINS`, and `DEMO_SEED_PASSWORD`. Keep the existing ML service URL unless you have an authorized alternative. Set demo seeding on only for local development.

```powershell
# From loan-app-backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-dev.txt
.\.venv\Scripts\python.exe -m alembic upgrade head

# From the repository root, start the local backend and frontend.
cd ..
.\scripts\start_local.ps1
```

Use the detailed [local setup guide](LOCAL_SETUP.md) for MySQL database creation and optional demo data setup. The local app is served at `http://localhost:5500`; the backend is at `http://127.0.0.1:8001`.

## Tests

From `loan-app-backend`, run the suite against the dedicated local `TEST_DATABASE_URL`:

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

Integration tests require a configured test database. Optional live ML contract tests may require network access. Never point tests at a production database.

## Deployment status

The repository includes a Render Blueprint for Meridian's web API and static frontend. No deployment was performed as part of this README/review task. Before a future release, review the pending Alembic revision, configure the external MySQL connection and frontend CORS origin, and follow the project's deployment approval process. Do not apply production migrations as part of local setup.

## Screenshots

These are screenshots of the application UI already present in the repository; they are not mockups:

<p>
  <img src="docs/images/admin-governance.png" alt="System Administrator integrity-rule configuration" width="49%">
  <img src="docs/images/what-if-integrity.png" alt="Loan Officer What-If Simulator and integrity review" width="49%">
</p>

## Disclaimer

Meridian Credit is a decision-support application, not an automated lender. Model outputs and integrity findings are informational inputs for authorized human review. They must not be used as the sole basis for a credit decision.
