"""Offline unit checks (Argon2id, JWT signatures, Config driver validation, RBAC & Seed Catalog integrity)."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import secrets

from fastapi import HTTPException
import pytest

from app.core.config import Settings
from app.core.database import ensure_utc
from app.core.rbac import (
    ROLE_PERMISSION_MAP,
    AuthenticatedActor,
    assert_application_read_access,
    enforce_maker_checker,
)
from app.core.security import (
    create_access_token,
    decode_access_token,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    verify_password,
)
from app.models.applications import ApplicationDocument, LoanApplication
from app.models.identity import User
from app.services.demo_seed_catalog import (
    INTERACTIVE_DEMO_APPLICATIONS_14,
    OVERVIEW_SNAPSHOT_148,
)
from app.services.admin_bootstrap_service import build_initial_admin_payload
from app.services.ml_client_service import _validate_ml_response


def _settings() -> Settings:
    return Settings(
        environment="test",
        JWT_SECRET_KEY=secrets.token_hex(32),
        DATABASE_URL="mysql+aiomysql://u:p@127.0.0.1:3306/meridian_credit_dev",
    )


def test_driver_enforcement_rejects_sync_pymysql_url() -> None:
    with pytest.raises(ValueError, match="aiomysql"):
        Settings(
            environment="test",
            DATABASE_URL="mysql+pymysql://u:p@127.0.0.1:3306/meridian_credit_dev",
        )


def test_argon2id_jwt_and_refresh_hash_unit() -> None:
    cfg = _settings()
    pw = f"Sec!{secrets.token_hex(6)}"
    hashed = hash_password(pw)
    assert hashed.startswith("$argon2id$")
    assert verify_password(pw, hashed) is True
    assert verify_password("wrong", hashed) is False

    tok, ttl = create_access_token(
        user_id=7, institution_id=1, role_key="manager", session_id="sid-1", settings=cfg
    )
    assert ttl == 900
    claims = decode_access_token(tok, cfg)
    assert claims["sub"] == "7"
    assert claims["role"] == "manager"
    assert claims["typ"] == "access"

    r1 = generate_refresh_token()
    assert len(hash_refresh_token(r1)) == 64


def test_maker_checker_unit_creator_and_verifier() -> None:
    def make_actor(uid: int, role: str) -> AuthenticatedActor:
        return AuthenticatedActor(
            user=User(user_id=uid, institution_id=1, role_id=1, email="x@y.io", password_hash="h", full_name="X"),
            role_key=role,
            institution_id=1,
            session_id="s1",
            permissions=frozenset(ROLE_PERMISSION_MAP[role]),
        )

    app = LoanApplication(
        application_id=1,
        application_code="MC-U-1",
        institution_id=1,
        created_by_user_id=10,
        applicant_user_id=50,
        assigned_officer_id=30,
        applicant_name="Applicant",
        applicant_email="a@b.io",
        state_code="CA",
        loan_type="Major Purchase",
        requested_amount=Decimal("5000.00"),
        tenure_months=36,
        purpose="Test",
        status="Ready for Decision Review",
    )
    doc = ApplicationDocument(
        application_id=1,
        document_name="ID",
        is_required=True,
        verification_status="Verified",
        verified_by_user_id=20,
    )

    # Admin blocked
    with pytest.raises(HTTPException):
        enforce_maker_checker(make_actor(99, "admin"), app, [doc])
    # Loan Officer blocked
    with pytest.raises(HTTPException):
        enforce_maker_checker(make_actor(30, "loan_officer"), app, [doc])
    # Creator Manager (10) blocked despite assigned_officer_id=30
    with pytest.raises(HTTPException):
        enforce_maker_checker(make_actor(10, "manager"), app, [doc])
    # Verifier Manager (20) blocked despite assigned_officer_id=30
    with pytest.raises(HTTPException):
        enforce_maker_checker(make_actor(20, "manager"), app, [doc])
    # Independent Manager (40) permitted
    enforce_maker_checker(make_actor(40, "manager"), app, [doc])
    # Only the three operational roles exist in ROLE_PERMISSION_MAP
    assert set(ROLE_PERMISSION_MAP.keys()) == {"admin", "manager", "loan_officer"}
    # Loan Officer isolation: assigned officer (30) allowed, unassigned officer (31) blocked
    assert_application_read_access(make_actor(30, "loan_officer"), app)
    with pytest.raises(HTTPException):
        assert_application_read_access(make_actor(31, "loan_officer"), app)


def test_demo_catalog_separation_and_utc_helper() -> None:
    assert len(INTERACTIVE_DEMO_APPLICATIONS_14) == 14
    assert sum(a["requestedAmount"] for a in INTERACTIVE_DEMO_APPLICATIONS_14) == 258500
    assert OVERVIEW_SNAPSHOT_148["record_count"] == 148
    assert ensure_utc(datetime(2026, 12, 5, 12, 0, 0)) == datetime(
        2026, 12, 5, 12, 0, 0, tzinfo=timezone.utc
    )


@pytest.mark.parametrize(
    ("url", "response"),
    [
        (
            "https://ml.example/predict/stage1",
            {
                "stage": "stage1",
                "threshold": 0.8,
                "predicted_class": 1,
                "predicted_label": "Accepted proxy (1)",
                "probabilities": {"accepted_1": 0.7},
            },
        ),
        (
            "https://ml.example/predict/stage2",
            {
                "stage": "stage2",
                "threshold": 0.3,
                "predicted_class": 0,
                "predicted_label": "No default risk flag (0)",
                "probabilities": {"charged_off_or_default_1": 0.2},
            },
        ),
    ],
)
def test_ml_response_validation_preserves_both_stage_contracts(url: str, response: dict) -> None:
    assert _validate_ml_response(response, url) is response


def test_ml_response_validation_rejects_malformed_upstream_data() -> None:
    with pytest.raises(HTTPException) as exc:
        _validate_ml_response(
            {
                "stage": "stage1",
                "threshold": 0.8,
                "predicted_class": 1,
                "predicted_label": "Accepted proxy (1)",
                "probabilities": {"accepted_1": float("nan")},
            },
            "https://ml.example/predict/stage1",
        )
    assert exc.value.status_code == 502


def test_initial_admin_bootstrap_is_production_only_and_validates_temporary_inputs() -> None:
    env = {
        "BOOTSTRAP_ADMIN_EMAIL": "  FIRST.ADMIN@EXAMPLE.COM ",
        "BOOTSTRAP_ADMIN_FULL_NAME": " First Admin ",
        "BOOTSTRAP_ADMIN_PASSWORD": "A-safe-temporary-password",
    }
    with pytest.raises(RuntimeError, match="only allowed in production"):
        build_initial_admin_payload(_settings(), env)

    production_settings = Settings(
        environment="production",
        JWT_SECRET_KEY=secrets.token_hex(32),
        DATABASE_URL="mysql+aiomysql://u:p@127.0.0.1:3306/meridian_credit_dev",
    )
    payload = build_initial_admin_payload(production_settings, env)
    assert str(payload.email) == "first.admin@example.com"
    assert payload.full_name == "First Admin"
    assert payload.role_key == "admin"


def test_initial_admin_bootstrap_rejects_short_password_without_echoing_it() -> None:
    with pytest.raises(RuntimeError) as exc:
        build_initial_admin_payload(
            Settings(
                environment="production",
                JWT_SECRET_KEY=secrets.token_hex(32),
                DATABASE_URL="mysql+aiomysql://u:p@127.0.0.1:3306/meridian_credit_dev",
            ),
            {
                "BOOTSTRAP_ADMIN_EMAIL": "first.admin@example.com",
                "BOOTSTRAP_ADMIN_FULL_NAME": "First Admin",
                "BOOTSTRAP_ADMIN_PASSWORD": "short-pass",
            },
        )
    assert "short-pass" not in str(exc.value)


def test_db_tls_connect_args_and_conservative_pool_defaults() -> None:
    import ssl
    from app.core.database import build_db_connect_args

    local_cfg = Settings(
        JWT_SECRET_KEY=secrets.token_hex(32),
        DATABASE_URL="mysql+aiomysql://u:p@127.0.0.1:3306/meridian_credit_dev",
        DB_SSL_MODE="disabled",
    )
    assert local_cfg.db_pool_size == 3
    assert local_cfg.db_max_overflow == 2
    assert build_db_connect_args(local_cfg) == {}

    prod_cfg = Settings(
        environment="production",
        JWT_SECRET_KEY=secrets.token_hex(32),
        DATABASE_URL="mysql+aiomysql://u:p@example.db.enzonic.com:3306/main",
        DB_SSL_MODE="required",
    )
    connect_args = build_db_connect_args(prod_cfg)
    assert "ssl" in connect_args
    ctx = connect_args["ssl"]
    assert isinstance(ctx, ssl.SSLContext)
    assert ctx.check_hostname is True
    assert ctx.verify_mode == ssl.CERT_REQUIRED
