"""
Server-to-Server ML Integration Service (`https://loan-risk-api-g7ij.onrender.com`)

Preserves the exact Stage 1 (4 features, threshold 0.80) and Stage 2 (24 features,
threshold 0.30) request contracts of `loan-risk-api/main.py` WITHOUT fabricating
any missing fields or modifying the deployed ML service.
"""

from __future__ import annotations

import asyncio
from decimal import Decimal
import math
from time import perf_counter
from typing import Any

from fastapi import HTTPException, status
import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import utc_now
from app.core.rbac import AuthenticatedActor, assert_application_read_access, assert_application_write_access
from app.models.applications import ApplicantFinancialProfile, LoanApplication
from app.models.governance import AuditLog, ModelPrediction
from app.schemas.domain import (
    Stage1SimulationRequest,
    Stage2PredictionRunRequest,
    Stage2SimulationRequest,
)

# Canonical mapping from loan-app loan_type labels -> LendingClub `purpose` category expected by Stage 2 model
PURPOSE_CATEGORY_MAP = {
    "Debt Consolidation": "debt_consolidation",
    "Credit Card Refinancing": "credit_card",
    "Home Improvement": "home_improvement",
    "Major Purchase": "major_purchase",
    "Auto & Mobility": "car",
    "Small Business": "small_business",
}


def _validate_ml_response(data: Any, url: str) -> dict[str, Any]:
    """Reject malformed upstream prediction responses before persisting or displaying them."""
    stage = url.rstrip("/").rsplit("/", 1)[-1]
    probability_key = {
        "stage1": "accepted_1",
        "stage2": "charged_off_or_default_1",
    }.get(stage)
    if probability_key is None:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Upstream ML API response could not be validated.",
        )

    probabilities = data.get("probabilities") if isinstance(data, dict) else None
    probability = probabilities.get(probability_key) if isinstance(probabilities, dict) else None
    threshold = data.get("threshold") if isinstance(data, dict) else None
    predicted_class = data.get("predicted_class") if isinstance(data, dict) else None
    predicted_label = data.get("predicted_label") if isinstance(data, dict) else None

    valid_probability = (
        isinstance(probability, (int, float))
        and not isinstance(probability, bool)
        and math.isfinite(probability)
        and 0 <= probability <= 1
    )
    valid_threshold = (
        isinstance(threshold, (int, float))
        and not isinstance(threshold, bool)
        and math.isfinite(threshold)
        and 0 <= threshold <= 1
    )
    if (
        not isinstance(data, dict)
        or data.get("stage") != stage
        or not valid_probability
        or not valid_threshold
        or predicted_class not in (0, 1)
        or isinstance(predicted_class, bool)
        or not isinstance(predicted_label, str)
        or not predicted_label
    ):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Upstream ML API returned an invalid prediction response.",
        )
    return data


async def _post_ml_with_retry(url: str, payload: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """Call external Render ML API with bounded timeout & single cold-start retry."""
    timeout = httpx.Timeout(25.0, connect=8.0)
    last_exc: Exception | None = None

    async with httpx.AsyncClient(timeout=timeout) as client:
        for attempt in range(2):
            started = perf_counter()
            try:
                resp = await client.post(url, json=payload)
                latency_ms = int((perf_counter() - started) * 1000)

                if resp.status_code in {502, 503, 504} and attempt == 0:
                    await asyncio.sleep(1.5)
                    continue

                if resp.status_code == 422:
                    detail = resp.json().get("detail") if resp.headers.get("content-type", "").startswith("application/json") else resp.text
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                        detail={"message": "ML API rejected input payload schema.", "upstream_detail": detail},
                    )

                if not resp.is_success:
                    raise HTTPException(
                        status_code=status.HTTP_502_BAD_GATEWAY,
                        detail=f"Upstream ML API returned HTTP {resp.status_code}.",
                    )

                try:
                    data = resp.json()
                except ValueError as exc:
                    raise HTTPException(
                        status_code=status.HTTP_502_BAD_GATEWAY,
                        detail="Upstream ML API returned invalid JSON.",
                    ) from exc
                return _validate_ml_response(data, url), latency_ms
            except httpx.TimeoutException as exc:
                last_exc = exc
                if attempt == 0:
                    await asyncio.sleep(1.0)
                    continue
            except httpx.HTTPError as exc:
                last_exc = exc
                if attempt == 0:
                    await asyncio.sleep(1.0)
                    continue

    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail=f"Existing ML service at {url} is unreachable or warming up ({last_exc}).",
    )


async def _load_app_and_profile(
    db: AsyncSession, app_code: str
) -> tuple[LoanApplication, ApplicantFinancialProfile]:
    stmt = (
        select(LoanApplication, ApplicantFinancialProfile)
        .join(
            ApplicantFinancialProfile,
            ApplicantFinancialProfile.application_id == LoanApplication.application_id,
        )
        .where(
            LoanApplication.application_code == app_code,
            LoanApplication.deleted_at.is_(None),
        )
    )
    row = (await db.execute(stmt)).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found.")
    return row


def build_stage1_payload(app: LoanApplication, prof: ApplicantFinancialProfile) -> dict[str, Any]:
    """Build strict 4-field Stage 1 request matching `loan-risk-api/main.py` (`Stage1Request`)."""
    return {
        "loan_amount": float(app.requested_amount),
        "dti_percent": float(prof.dti_percent) if prof.dti_percent is not None else None,
        "employment_length": prof.employment_length,
        "state": app.state_code,
    }


def build_stage2_payload(
    app: LoanApplication,
    prof: ApplicantFinancialProfile,
    overrides: Stage2PredictionRunRequest | None = None,
) -> dict[str, Any]:
    """
    Build strict 24-field Stage 2 request matching `loan-risk-api/main.py` (`Stage2Request`).
    Raises HTTP 422 if any required non-null field is absent — NEVER fabricates values.
    """
    int_rate = overrides.int_rate if overrides and overrides.int_rate is not None else (
        float(prof.int_rate) if prof.int_rate is not None else None
    )
    installment = overrides.installment if overrides and overrides.installment is not None else (
        float(prof.installment) if prof.installment is not None else None
    )
    pub_rec = overrides.pub_rec if overrides and overrides.pub_rec is not None else prof.pub_rec
    mort_acc = overrides.mort_acc if overrides and overrides.mort_acc is not None else prof.mort_acc
    total_rev_hi_lim = overrides.total_rev_hi_lim if overrides and overrides.total_rev_hi_lim is not None else (
        float(prof.total_rev_hi_lim) if prof.total_rev_hi_lim is not None else None
    )
    application_type = (
        overrides.application_type if overrides and overrides.application_type is not None else prof.application_type
    )
    sub_grade = overrides.sub_grade if overrides and overrides.sub_grade is not None else prof.sub_grade

    missing_required: list[str] = []
    if app.requested_amount is None or float(app.requested_amount) <= 0:
        missing_required.append("loan_amnt")
    if int_rate is None:
        missing_required.append("int_rate")
    if prof.annual_income is None or float(prof.annual_income) <= 0:
        missing_required.append("annual_inc")
    if installment is None:
        missing_required.append("installment")
    if pub_rec is None:
        missing_required.append("pub_rec")
    if not application_type or not str(application_type).strip():
        missing_required.append("application_type")
    if not sub_grade or not str(sub_grade).strip():
        missing_required.append("sub_grade")
    if prof.dti_percent is None:
        missing_required.append("dti")
    if prof.fico_range_low is None:
        missing_required.append("fico_range_low")
    if prof.open_accounts is None:
        missing_required.append("open_acc")
    if prof.total_accounts is None:
        missing_required.append("total_acc")
    if prof.revolving_balance is None:
        missing_required.append("revol_bal")
    if prof.credit_age_years is None:
        missing_required.append("credit_age_years")
    if not prof.home_ownership or not str(prof.home_ownership).strip():
        missing_required.append("home_ownership")
    if not app.state_code or not str(app.state_code).strip():
        missing_required.append("addr_state")

    if missing_required:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "STAGE2_MISSING_FEATURES",
                "message": (
                    "Stage 2 live ML prediction requires all 24 valid features and cannot fabricate "
                    "missing loan terms. Provide verified values or rely on stored historical seed scores."
                ),
                "missing_fields": missing_required,
            },
        )

    purpose_slug = PURPOSE_CATEGORY_MAP.get(app.loan_type, app.loan_type.lower().replace(" ", "_"))
    term_str = f"{app.tenure_months} months"
    if term_str not in {"36 months", "60 months"}:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "INVALID_TERM", "message": "Stage 2 requires term to be '36 months' or '60 months'."},
        )

    return {
        "loan_amnt": float(app.requested_amount),
        "int_rate": float(int_rate),
        "annual_inc": float(prof.annual_income),
        "dti": float(prof.dti_percent),
        "delinq_2yrs": int(prof.delinq_2yrs),
        "fico_range_low": float(prof.fico_range_low),
        "inq_last_6mths": int(prof.inq_last_6mths),
        "open_acc": int(prof.open_accounts),
        "pub_rec": int(pub_rec),
        "revol_bal": float(prof.revolving_balance),
        "revol_util": float(prof.revolving_util) if prof.revolving_util is not None else None,
        "total_acc": int(prof.total_accounts),
        "installment": float(installment),
        "credit_age_years": float(prof.credit_age_years),
        "mort_acc": int(mort_acc) if mort_acc is not None else None,
        "total_rev_hi_lim": float(total_rev_hi_lim) if total_rev_hi_lim is not None else None,
        "term": term_str,
        "emp_length": (prof.employment_length.strip() or None) if prof.employment_length else None,
        "home_ownership": str(prof.home_ownership).strip(),
        "verification_status": str(prof.income_verification_status).strip(),
        "purpose": purpose_slug,
        "addr_state": str(app.state_code).strip().upper(),
        "application_type": str(application_type).strip(),
        "sub_grade": str(sub_grade).strip().upper(),
    }


async def run_stage1_prediction(
    db: AsyncSession,
    *,
    app_code: str,
    actor: AuthenticatedActor,
    persist: bool = True,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Execute Stage 1 eligibility proxy prediction via external ML API (never mutates application status)."""
    cfg = settings or get_settings()
    app, prof = await _load_app_and_profile(db, app_code)
    assert_application_read_access(actor, app)
    assert_application_write_access(actor, app, allowed_roles={"manager", "loan_officer"})

    payload = build_stage1_payload(app, prof)
    endpoint = f"{cfg.ml_api_base_url.rstrip('/')}/predict/stage1"
    ml_data, latency_ms = await _post_ml_with_retry(endpoint, payload)

    accepted_prob = Decimal(str(round(float(ml_data["probabilities"]["accepted_1"]), 5)))
    now = utc_now()
    prediction_id = None

    if persist:
        pred = ModelPrediction(
            application_id=app.application_id,
            stage="stage1",
            prediction_origin="live_ml_api",
            probability=accepted_prob,
            threshold=Decimal(str(ml_data["threshold"])),
            predicted_class=int(ml_data["predicted_class"]),
            predicted_label=str(ml_data["predicted_label"]),
            probabilities_json=ml_data["probabilities"],
            request_payload_json=payload,
            model_note=str(ml_data.get("note", ""))[:255],
            ml_api_latency_ms=latency_ms,
            requested_by_user_id=actor.user.user_id,
            created_at=now,
        )
        db.add(pred)
        await db.flush()
        prediction_id = pred.prediction_id

        db.add(
            AuditLog(
                institution_id=actor.institution_id,
                actor_user_id=actor.user.user_id,
                actor_email=actor.user.email,
                actor_role=actor.role_key,
                event_type="ML_STAGE1_EVALUATED",
                entity_type="loan_application",
                entity_id=app.application_code,
                new_state_json={"prediction_id": prediction_id, "accepted_1": float(accepted_prob)},
                summary=f"Server-to-server Stage 1 proxy run persisted ({float(accepted_prob)*100:.1f}%).",
                created_at=now,
            )
        )
        await db.commit()

    return {
        "application_id": app.application_code,
        "prediction_id": prediction_id,
        "persisted": persist,
        "prediction_origin": "live_ml_api",
        "latency_ms": latency_ms,
        "checked_at": now.isoformat(),
        "endpoint": endpoint,
        "ml_response": ml_data,
    }


async def run_stage2_prediction(
    db: AsyncSession,
    *,
    app_code: str,
    actor: AuthenticatedActor,
    req: Stage2PredictionRunRequest,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Execute Stage 2 repayment risk assessment via external ML API (never auto-rejects loans)."""
    cfg = settings or get_settings()
    app, prof = await _load_app_and_profile(db, app_code)
    assert_application_read_access(actor, app)
    assert_application_write_access(actor, app, allowed_roles={"manager", "loan_officer"})

    payload = build_stage2_payload(app, prof, req)
    endpoint = f"{cfg.ml_api_base_url.rstrip('/')}/predict/stage2"
    ml_data, latency_ms = await _post_ml_with_retry(endpoint, payload)

    default_prob = Decimal(str(round(float(ml_data["probabilities"]["charged_off_or_default_1"]), 5)))
    now = utc_now()
    prediction_id = None

    if req.persist:
        pred = ModelPrediction(
            application_id=app.application_id,
            stage="stage2",
            prediction_origin="live_ml_api",
            probability=default_prob,
            threshold=Decimal(str(ml_data["threshold"])),
            predicted_class=int(ml_data["predicted_class"]),
            predicted_label=str(ml_data["predicted_label"]),
            probabilities_json=ml_data["probabilities"],
            request_payload_json=payload,
            model_note=str(ml_data.get("note", ""))[:255],
            ml_api_latency_ms=latency_ms,
            requested_by_user_id=actor.user.user_id,
            created_at=now,
        )
        db.add(pred)
        await db.flush()
        prediction_id = pred.prediction_id

        db.add(
            AuditLog(
                institution_id=actor.institution_id,
                actor_user_id=actor.user.user_id,
                actor_email=actor.user.email,
                actor_role=actor.role_key,
                event_type="ML_STAGE2_EVALUATED",
                entity_type="loan_application",
                entity_id=app.application_code,
                new_state_json={
                    "prediction_id": prediction_id,
                    "default_prob": float(default_prob),
                    "predicted_class": int(ml_data["predicted_class"]),
                },
                summary=f"Server-to-server Stage 2 repayment risk run persisted ({float(default_prob)*100:.1f}%).",
                created_at=now,
            )
        )
        await db.commit()

    return {
        "application_id": app.application_code,
        "prediction_id": prediction_id,
        "persisted": req.persist,
        "prediction_origin": "live_ml_api",
        "latency_ms": latency_ms,
        "checked_at": now.isoformat(),
        "endpoint": endpoint,
        "ml_response": ml_data,
    }


async def simulate_stage1_scenario(
    db: AsyncSession,
    *,
    app_code: str,
    actor: AuthenticatedActor,
    req: Stage1SimulationRequest,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """
    Stateless What-If Simulator for Stage 1 (4 features, threshold 0.80).
    Reads baseline from MySQL without mutating applications, predictions, decisions, or audit logs.
    """
    cfg = settings or get_settings()
    app, prof = await _load_app_and_profile(db, app_code)
    assert_application_read_access(actor, app)
    assert_application_write_access(actor, app, allowed_roles={"loan_officer", "manager"})

    baseline_inputs = build_stage1_payload(app, prof)
    hypothetical_inputs = dict(baseline_inputs)
    changed_fields: list[str] = []

    for field in ("loan_amount", "dti_percent", "employment_length", "state"):
        if field in req.model_fields_set:
            val = getattr(req, field)
            if field == "loan_amount" and val is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Simulated loan_amount must be a positive number.",
                )
            if field == "state" and val is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Simulated state must be a valid 2-letter US state code.",
                )
            hypothetical_inputs[field] = val
            if hypothetical_inputs[field] != baseline_inputs[field]:
                changed_fields.append(field)

    endpoint = f"{cfg.ml_api_base_url.rstrip('/')}/predict/stage1"
    (base_ml, base_latency), (hypo_ml, hypo_latency) = await asyncio.gather(
        _post_ml_with_retry(endpoint, baseline_inputs),
        _post_ml_with_retry(endpoint, hypothetical_inputs),
    )

    base_prob = round(float(base_ml["probabilities"]["accepted_1"]), 5)
    hypo_prob = round(float(hypo_ml["probabilities"]["accepted_1"]), 5)

    return {
        "stage": "stage1",
        "is_hypothetical": True,
        "persisted": False,
        "application_id": app.application_code,
        "endpoint": endpoint,
        "threshold": 0.80,
        "baseline": {
            "inputs": baseline_inputs,
            "probability": base_prob,
            "predicted_class": int(base_ml["predicted_class"]),
            "predicted_label": str(base_ml["predicted_label"]),
            "probabilities": base_ml["probabilities"],
        },
        "hypothetical": {
            "inputs": hypothetical_inputs,
            "probability": hypo_prob,
            "predicted_class": int(hypo_ml["predicted_class"]),
            "predicted_label": str(hypo_ml["predicted_label"]),
            "probabilities": hypo_ml["probabilities"],
        },
        "probability_delta": round(hypo_prob - base_prob, 5),
        "changed_fields": changed_fields,
        "latency_ms": max(base_latency, hypo_latency),
        "checked_at": utc_now().isoformat(),
        "safeguard_notice": (
            "Hypothetical Stage 1 simulation only (historical acceptance proxy). "
            "Original application records, saved predictions, and lending decisions were not modified; "
            "changing an input does not guarantee loan approval."
        ),
    }


async def simulate_stage2_scenario(
    db: AsyncSession,
    *,
    app_code: str,
    actor: AuthenticatedActor,
    req: Stage2SimulationRequest,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """
    Stateless What-If Simulator for Stage 2 (strict 24 features, threshold 0.30).
    Refuses simulation with HTTP 422 STAGE2_MISSING_FEATURES when any required feature is unavailable.
    Never writes hypothetical predictions, decisions, or applicant profile edits.
    """
    cfg = settings or get_settings()
    app, prof = await _load_app_and_profile(db, app_code)
    assert_application_read_access(actor, app)
    assert_application_write_access(actor, app, allowed_roles={"loan_officer", "manager"})

    baseline_inputs = build_stage2_payload(app, prof)
    hypothetical_inputs = dict(baseline_inputs)
    changed_fields: list[str] = []

    nullable_stage2_fields = {"revol_util", "emp_length", "mort_acc", "total_rev_hi_lim"}
    for field in Stage2SimulationRequest.model_fields:
        if field in req.model_fields_set:
            val = getattr(req, field)
            if val is None and field not in nullable_stage2_fields:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Stage 2 required feature '{field}' cannot be null.",
                )
            hypothetical_inputs[field] = val
            if hypothetical_inputs[field] != baseline_inputs[field]:
                changed_fields.append(field)

    endpoint = f"{cfg.ml_api_base_url.rstrip('/')}/predict/stage2"
    (base_ml, base_latency), (hypo_ml, hypo_latency) = await asyncio.gather(
        _post_ml_with_retry(endpoint, baseline_inputs),
        _post_ml_with_retry(endpoint, hypothetical_inputs),
    )

    base_prob = round(float(base_ml["probabilities"]["charged_off_or_default_1"]), 5)
    hypo_prob = round(float(hypo_ml["probabilities"]["charged_off_or_default_1"]), 5)

    return {
        "stage": "stage2",
        "is_hypothetical": True,
        "persisted": False,
        "application_id": app.application_code,
        "endpoint": endpoint,
        "threshold": 0.30,
        "baseline": {
            "inputs": baseline_inputs,
            "probability": base_prob,
            "predicted_class": int(base_ml["predicted_class"]),
            "predicted_label": str(base_ml["predicted_label"]),
            "probabilities": base_ml["probabilities"],
        },
        "hypothetical": {
            "inputs": hypothetical_inputs,
            "probability": hypo_prob,
            "predicted_class": int(hypo_ml["predicted_class"]),
            "predicted_label": str(hypo_ml["predicted_label"]),
            "probabilities": hypo_ml["probabilities"],
        },
        "probability_delta": round(hypo_prob - base_prob, 5),
        "changed_fields": changed_fields,
        "latency_ms": max(base_latency, hypo_latency),
        "checked_at": utc_now().isoformat(),
        "safeguard_notice": (
            "Hypothetical Stage 2 repayment-risk simulation only. "
            "Original application records, saved predictions, and lending decisions were not modified; "
            "risk probabilities do not automatically approve or reject loans."
        ),
    }
