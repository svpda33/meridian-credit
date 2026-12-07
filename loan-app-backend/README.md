# Meridian Credit — Main Application FastAPI Backend (`loan-app-backend`)

Authoritative MySQL 8 + FastAPI + Production RBAC backend implementing **Stage 5 Phases 5.1–5.3**:
- **Phase 5.1:** Normalized 17-table MySQL 8 schema, async SQLAlchemy 2.x ORM models, and async Alembic migrations (`0001_initial_schema`).
- **Phase 5.2:** Argon2id password hashing, short-lived JWT access tokens, revocable HttpOnly refresh-token sessions, login lockout, institution scoping, ownership/assignment enforcement, and strict creator + verifier Maker-Checker governance.
- **Phase 5.3:** Idempotent migration of the 14 interactive application records and separate 148-record Overview illustrative snapshot without merging datasets or exposing predictable public credentials.

## Environment & Credential Setup

1. Ensure MySQL 8 is installed and running (`MySQL80` or equivalent).
2. Create dedicated development and test databases with `utf8mb4`:

```sql
CREATE DATABASE meridian_credit_dev CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE DATABASE meridian_credit_test CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
```

3. Create a least-privilege MySQL user (recommended over `root`) and grant privileges on those two databases only.
4. Copy `.env.example` to `.env` and populate `DATABASE_URL`, `TEST_DATABASE_URL`, and a cryptographically random 64-char `JWT_SECRET_KEY`:

```powershell
python -c "import secrets; print(secrets.token_hex(32))"
```

## Alembic Migrations

```powershell
alembic upgrade head
alembic downgrade base
alembic upgrade head
```

## Safe Development Demo Seeding (Opt-In Only)

Seeded accounts are **inactive with randomized placeholder credentials by default** so no predictable demo passwords exist. For isolated local development testing only:

1. Set `ENVIRONMENT=development`, `ALLOW_DEMO_SEED=true`, and a strong non-predictable `DEMO_SEED_PASSWORD` (`>= 12` chars) in `.env`.
2. Run:

```powershell
python scripts/seed_demo_data.py --activate-dev-accounts
```

Re-running the script is idempotent and creates zero duplicate records.

## Running Verification Tests Against MySQL 8

```powershell
python -m pip install -r requirements-dev.txt
pytest -v
```

## Render Production Configuration

The root `render.yaml` deploys this API as a Python web service and runs `alembic upgrade head` before starting Uvicorn on Render's `$PORT`. The `/health` endpoint verifies a live MySQL connection. Existing Alembic migrations are applied with `upgrade head`; startup does not seed or reset production data.

Provide a production MySQL 8 database hosted outside Render and configure `DATABASE_URL` as `mysql+aiomysql://USER:PASSWORD@HOST:PORT/DATABASE`. The MySQL server must accept connections from Render and the app user should have only the required application and migration privileges. URL-encode reserved characters in the username or password.

Set `CORS_ALLOWED_ORIGINS` to the exact HTTPS origin of the deployed frontend. Render generates `JWT_SECRET_KEY`; production cookies are secure. Uploaded applicant documents require the Blueprint's persistent disk mounted at `/var/data/uploads`. Render's managed Blueprint database resource is PostgreSQL and cannot replace this MySQL database.

### One-Time Initial Admin Provisioning

Migrations intentionally create schema only. After the first API deploy completes, temporarily configure `BOOTSTRAP_ADMIN_EMAIL`, `BOOTSTRAP_ADMIN_FULL_NAME`, and `BOOTSTRAP_ADMIN_PASSWORD` on the API service, then run `python scripts/bootstrap_admin.py` from its shell. The password must be 12–128 characters. This production-only command uses a MySQL advisory lock, refuses to run if any admin already exists, and transactionally provisions only required role/permission metadata, the initial admin, and an audit event; it does not seed demo accounts or applications. Remove the temporary bootstrap variables immediately after success. Do not use the demo seeder in production.
