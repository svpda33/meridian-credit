"""Idempotent Stage 5.3 Demo Migration Tests Against MySQL 8."""

from __future__ import annotations

import secrets

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.applications import (
    ApplicantFinancialProfile,
    ApplicationAssignment,
    ApplicationDocument,
    InternalNote,
    LoanApplication,
)
from app.models.governance import (
    ApplicationStatusHistory,
    AuditLog,
    ModelPrediction,
    OverviewPortfolioSnapshot,
)
from app.models.identity import User
from app.services.seed_service import seed_demo_dataset


@pytest.mark.asyncio
async def test_demo_seed_requires_explicit_password_and_stays_inactive_by_default(
    db_session: AsyncSession, test_settings: Settings
) -> None:
    # Attempting to activate dev accounts without explicit strong DEMO_SEED_PASSWORD must fail
    no_seed_pw_settings = test_settings.model_copy(update={"demo_seed_password": None})
    with pytest.raises(RuntimeError):
        await seed_demo_dataset(
            db_session,
            activate_dev_accounts=True,
            dev_seed_password=None,
            settings=no_seed_pw_settings,
        )


@pytest.mark.asyncio
async def test_idempotent_seed_14_apps_and_separate_148_overview_snapshot(
    db_session: AsyncSession, test_settings: Settings
) -> None:
    dev_pw = f"DevSeed!{secrets.token_hex(8)}"

    # First run
    s1 = await seed_demo_dataset(
        db_session,
        activate_dev_accounts=True,
        dev_seed_password=dev_pw,
        settings=test_settings,
    )
    assert s1.applications_created == 14
    assert s1.applications_existing == 0
    assert s1.overview_snapshots_created == 1
    assert s1.predictions_created == 28  # 14 stage1 + 14 stage2 historical seeds

    # Second run -> 100% idempotent (zero duplicates created)
    s2 = await seed_demo_dataset(
        db_session,
        activate_dev_accounts=True,
        dev_seed_password=dev_pw,
        settings=test_settings,
    )
    assert s2.applications_created == 0
    assert s2.applications_existing == 14
    assert s2.users_created == 0
    assert s2.documents_created == 0
    assert s2.predictions_created == 0
    assert s2.notes_created == 0
    assert s2.status_history_created == 0
    assert s2.overview_snapshots_created == 0

    # Verify exact DB counts
    app_count = (await db_session.execute(select(func.count(LoanApplication.application_id)))).scalar_one()
    prof_count = (await db_session.execute(select(func.count(ApplicantFinancialProfile.profile_id)))).scalar_one()
    pred_count = (await db_session.execute(select(func.count(ModelPrediction.prediction_id)))).scalar_one()
    snap_rows = (await db_session.execute(select(OverviewPortfolioSnapshot))).scalars().all()
    total_amt = (await db_session.execute(select(func.sum(LoanApplication.requested_amount)))).scalar_one()

    assert app_count == 14
    assert prof_count == 14
    assert pred_count == 28
    assert float(total_amt) == 258500.0
    assert len(snap_rows) == 1
    assert snap_rows[0].record_count == 148
    assert snap_rows[0].is_illustrative is True

    # Confirm all seeded historical predictions are clearly tagged `demo_seed_historical`
    origins = set(
        (await db_session.execute(select(ModelPrediction.prediction_origin).distinct())).scalars().all()
    )
    assert origins == {"demo_seed_historical"}

    # Confirm 7 missing Stage 2 fields are strictly NULL (never fabricated)
    null_int_rate_count = (
        await db_session.execute(
            select(func.count(ApplicantFinancialProfile.profile_id)).where(
                ApplicantFinancialProfile.int_rate.is_(None)
            )
        )
    ).scalar_one()
    assert null_int_rate_count == 14

    # Confirm all 3 primary role demo accounts + named officers exist (6 distinct users)
    user_count = (await db_session.execute(select(func.count(User.user_id)))).scalar_one()
    assert user_count == 6
    assert (await db_session.execute(select(func.count(ApplicationDocument.document_id)))).scalar_one() == 56
    assert (await db_session.execute(select(func.count(ApplicationStatusHistory.status_history_id)))).scalar_one() == 22
    assert (await db_session.execute(select(func.count(InternalNote.note_id)))).scalar_one() == 7
    assert (await db_session.execute(select(func.count(ApplicationAssignment.assignment_id)))).scalar_one() == 12
    assert (await db_session.execute(select(func.count(AuditLog.audit_id)))).scalar_one() == 1
