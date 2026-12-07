# Meridian Credit — Local Windows Setup & Startup Guide

Run the complete **Meridian Credit** system (`HTML5/CSS3/Vanilla JS` frontend + `FastAPI` backend + local `MySQL 8`) on Windows without deploying anything.

> **External ML Dependency:** The existing ML prediction service remains untouched on Render at `https://loan-risk-api-g7ij.onrender.com`. The local FastAPI backend (`loan-app-backend`) calls it server-to-server for live assessments and What-If simulations.

---

## 1. Prerequisites

- **MySQL 8** installed locally (`MySQL80` Windows service running on `127.0.0.1:3306`)
- **Python 3.13** virtual environment already configured in `loan-app-backend\.venv`
- PowerShell terminal

Check MySQL service status:

```powershell
Get-Service MySQL80
```

---

## 2. Create Dedicated MySQL 8 Databases & Least-Privilege User

Edit the password placeholder in `loan-app-backend\scripts\setup_local_mysql.sql` (replace `CHANGE_THIS_LOCAL_DEV_PASSWORD`), then execute as a privileged MySQL user (MySQL CLI or MySQL Workbench):

```powershell
mysql -u root -p < "loan-app-backend\scripts\setup_local_mysql.sql"
```

If `mysql` is not on your Windows `PATH`, invoke it using the default MySQL 8.0 installation path:

```powershell
cmd /c "`"C:\Program Files\MySQL\MySQL Server 8.0\bin\mysql.exe`" -u root -p < `"loan-app-backend\scripts\setup_local_mysql.sql`""
```

This safely creates `meridian_credit_dev`, `meridian_credit_test`, and user `meridian_app` without dropping or modifying existing databases.

---

## 3. Configure `loan-app-backend\.env`

```powershell
cd loan-app-backend
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_hex(32))"
```

Edit `loan-app-backend\.env` with your local values:
- `DATABASE_URL=mysql+aiomysql://meridian_app:<your-password>@127.0.0.1:3306/meridian_credit_dev`
- `TEST_DATABASE_URL=mysql+aiomysql://meridian_app:<your-password>@127.0.0.1:3306/meridian_credit_test`
- `JWT_SECRET_KEY=<generated-64-char-hex-secret>`
- `CORS_ALLOWED_ORIGINS=http://localhost:5500,http://127.0.0.1:5500`
- `ML_API_BASE_URL=https://loan-risk-api-g7ij.onrender.com`
- `ALLOW_DEMO_SEED=true`
- `DEMO_SEED_PASSWORD=<your-strong-dev-password-min-12-chars>`

---

## 4. Run Alembic Migrations & Idempotent Seed

From `loan-app-backend\`:

```powershell
# Apply all Alembic migrations (0001_initial_schema -> 0003_application_integrity, 21 tables)
.\.venv\Scripts\alembic.exe upgrade head

# Seed 14 interactive applications, isolated 148-record Overview snapshot, and 3 primary role accounts
.\.venv\Scripts\python.exe scripts\seed_demo_data.py --activate-dev-accounts
```

### Seeded Three-Role Demonstration Accounts & Stakeholder Entry

With `ALLOW_DEMO_SEED=true` (non-production local mode), clicking **Get Started** opens `#/get-started` where each stakeholder starts a real JWT + MySQL session via `POST /api/v1/auth/demo-entry`:
- **System Admin:** `admin@meridiancredit.io` (`Kiran Deshmukh`)
- **Loan Officer:** `ananya.rao@meridiancredit.io` (`Ananya Rao`)
- **Credit Manager:** `manager@meridiancredit.io` (`Shiva Prasad`)
- Additional seeded Loan Officers: `vikram.mehta@meridiancredit.io`, `claire.bennett@meridiancredit.io`, `david.chen@meridiancredit.io` (standard `POST /api/v1/auth/login` remains intact using `DEMO_SEED_PASSWORD`).

---

## 5. Start Local Servers

Option A — One-command launcher from repo root:

```powershell
.\scripts\start_local.ps1
```

Option B — Two separate PowerShell terminals:

- **Terminal 1 (FastAPI Backend — `http://127.0.0.1:8001`):**
  ```powershell
  .\scripts\start_backend.ps1
  ```
- **Terminal 2 (Frontend — `http://localhost:5500`):**
  ```powershell
  .\scripts\start_frontend.ps1
  ```

### Local URLs

- **Meridian Credit App (Live MySQL 8 Mode):** `http://localhost:5500/?backend=http://127.0.0.1:8001`
- **Backend Health Check:** `http://127.0.0.1:8001/health`
- **FastAPI Swagger UI:** `http://127.0.0.1:8001/docs`

---

## 6. Run Full Test Suite (Unit + ML + Live MySQL 8 Integration)

From `loan-app-backend\`:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -v
```

With local MySQL 8 (`meridian_credit_test`) configured in `loan-app-backend\.env` and internet access to the untouched Render ML service, all **23 tests** (`23 passed, 0 skipped`) run and verify schema/migrations (`0001`–`0003`, 21 tables), constraints, security/RBAC, backend-controlled demo stakeholder entry, Excel/PDF template generation/parsing/export, Application Integrity & Anomaly Detection (all 5 categories, SHA-256 duplicates, normalization, RBAC, Manager acknowledgement, audit logs, reports & CSV sanitization), idempotent seeding, stateless What-If simulations, and end-to-end API + ML contracts.
