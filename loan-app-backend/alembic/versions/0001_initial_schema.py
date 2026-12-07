"""Initial Meridian Credit MySQL 8 schema (17 normalized tables).

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-05 18:30:00.000000+00:00
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision: str = "0001_initial_schema"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

BIGINT_U = mysql.BIGINT(unsigned=True)


def upgrade() -> None:
    # 1. institutions
    op.create_table(
        "institutions",
        sa.Column("institution_id", BIGINT_U, autoincrement=True, nullable=False),
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column(
            "status",
            sa.Enum("Active", "Suspended", name="institution_status_enum"),
            nullable=False,
        ),
        sa.Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("updated_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("deleted_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column(
            "active_marker",
            mysql.TINYINT(),
            sa.Computed("IF(deleted_at IS NULL, 1, NULL)", persisted=True),
            nullable=True,
        ),
        sa.PrimaryKeyConstraint("institution_id"),
        sa.UniqueConstraint("code", "active_marker", name="uq_institutions_code_active"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )

    # 2. roles
    op.create_table(
        "roles",
        sa.Column("role_id", sa.SmallInteger(), autoincrement=True, nullable=False),
        sa.Column(
            "role_key",
            sa.Enum(
                "admin", "manager", "loan_officer", "auditor", "applicant", name="role_key_enum"
            ),
            nullable=False,
        ),
        sa.Column("display_name", sa.String(length=64), nullable=False),
        sa.Column("description", sa.String(length=255), nullable=True),
        sa.Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.PrimaryKeyConstraint("role_id"),
        sa.UniqueConstraint("role_key"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )

    # 3. permissions
    op.create_table(
        "permissions",
        sa.Column("permission_id", sa.SmallInteger(), autoincrement=True, nullable=False),
        sa.Column("perm_key", sa.String(length=64), nullable=False),
        sa.Column("description", sa.String(length=255), nullable=True),
        sa.Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.PrimaryKeyConstraint("permission_id"),
        sa.UniqueConstraint("perm_key"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )

    # 4. role_permissions
    op.create_table(
        "role_permissions",
        sa.Column("role_id", sa.SmallInteger(), nullable=False),
        sa.Column("permission_id", sa.SmallInteger(), nullable=False),
        sa.ForeignKeyConstraint(["permission_id"], ["permissions.permission_id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["role_id"], ["roles.role_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("role_id", "permission_id"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )

    # 5. users
    op.create_table(
        "users",
        sa.Column("user_id", BIGINT_U, autoincrement=True, nullable=False),
        sa.Column("institution_id", BIGINT_U, nullable=False),
        sa.Column("role_id", sa.SmallInteger(), nullable=False),
        sa.Column("email", sa.String(length=191), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("full_name", sa.String(length=120), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("failed_login_attempts", sa.SmallInteger(), nullable=False),
        sa.Column("locked_until", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("last_login_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("updated_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("deleted_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column(
            "active_marker",
            mysql.TINYINT(),
            sa.Computed("IF(deleted_at IS NULL, 1, NULL)", persisted=True),
            nullable=True,
        ),
        sa.ForeignKeyConstraint(
            ["institution_id"], ["institutions.institution_id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["role_id"], ["roles.role_id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("user_id"),
        sa.UniqueConstraint("email", "active_marker", name="uq_users_email_active"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index("ix_users_inst_role_active", "users", ["institution_id", "role_id", "is_active"])

    # 6. user_sessions
    op.create_table(
        "user_sessions",
        sa.Column("session_id", sa.CHAR(length=36), nullable=False),
        sa.Column("user_id", BIGINT_U, nullable=False),
        sa.Column("refresh_token_hash", sa.CHAR(length=64), nullable=False),
        sa.Column("user_agent", sa.String(length=255), nullable=True),
        sa.Column("ip_address", sa.String(length=45), nullable=True),
        sa.Column("expires_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("revoked_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.user_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("session_id"),
        sa.UniqueConstraint("refresh_token_hash"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index("ix_user_sessions_user_exp", "user_sessions", ["user_id", "expires_at"])

    # 7. loan_applications
    op.create_table(
        "loan_applications",
        sa.Column("application_id", BIGINT_U, autoincrement=True, nullable=False),
        sa.Column("application_code", sa.String(length=32), nullable=False),
        sa.Column("institution_id", BIGINT_U, nullable=False),
        sa.Column("created_by_user_id", BIGINT_U, nullable=True),
        sa.Column("applicant_user_id", BIGINT_U, nullable=True),
        sa.Column("assigned_officer_id", BIGINT_U, nullable=True),
        sa.Column("applicant_name", sa.String(length=120), nullable=False),
        sa.Column("applicant_email", sa.String(length=191), nullable=False),
        sa.Column("applicant_phone", sa.String(length=32), nullable=True),
        sa.Column("state_code", sa.CHAR(length=2), nullable=False),
        sa.Column("loan_type", sa.String(length=80), nullable=False),
        sa.Column("requested_amount", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("tenure_months", sa.SmallInteger(), nullable=False),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "Submitted",
                "Under Review",
                "Verification Pending",
                "Ready for Decision Review",
                "Escalated for Manager Review",
                "Approved",
                "Rejected",
                name="application_status_enum",
            ),
            nullable=False,
        ),
        sa.Column(
            "data_origin",
            sa.Enum("live", "demo_seed_stage2", name="application_origin_enum"),
            nullable=False,
        ),
        sa.Column("submitted_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("updated_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("deleted_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column(
            "active_marker",
            mysql.TINYINT(),
            sa.Computed("IF(deleted_at IS NULL, 1, NULL)", persisted=True),
            nullable=True,
        ),
        sa.CheckConstraint("requested_amount > 0", name="ck_loan_apps_amount_pos"),
        sa.CheckConstraint("tenure_months IN (36, 60)", name="ck_loan_apps_tenure"),
        sa.CheckConstraint("version >= 1", name="ck_loan_apps_version_pos"),
        sa.ForeignKeyConstraint(["applicant_user_id"], ["users.user_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["assigned_officer_id"], ["users.user_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.user_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["institution_id"], ["institutions.institution_id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("application_id"),
        sa.UniqueConstraint("application_code", "active_marker", name="uq_loan_apps_code_active"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index("ix_loan_apps_applicant_sub", "loan_applications", ["applicant_user_id", "submitted_at"])
    op.create_index(
        "ix_loan_apps_inst_officer_status",
        "loan_applications",
        ["institution_id", "assigned_officer_id", "status"],
    )
    op.create_index(
        "ix_loan_apps_inst_status_sub",
        "loan_applications",
        ["institution_id", "status", "submitted_at"],
    )
    op.create_index("ix_loan_apps_type_state", "loan_applications", ["loan_type", "state_code"])

    # 8. applicant_financial_profiles
    op.create_table(
        "applicant_financial_profiles",
        sa.Column("profile_id", BIGINT_U, autoincrement=True, nullable=False),
        sa.Column("application_id", BIGINT_U, nullable=False),
        sa.Column("occupation", sa.String(length=120), nullable=True),
        sa.Column("employer", sa.String(length=160), nullable=True),
        sa.Column("employment_length", sa.String(length=32), nullable=True),
        sa.Column("annual_income", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("monthly_income", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("monthly_expenses", sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column("existing_obligations", sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column("dti_percent", sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column("fico_range_low", sa.SmallInteger(), nullable=True),
        sa.Column("credit_age_years", sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column("open_accounts", sa.SmallInteger(), nullable=True),
        sa.Column("total_accounts", sa.SmallInteger(), nullable=True),
        sa.Column("revolving_balance", sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column("revolving_util", sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column("delinq_2yrs", sa.SmallInteger(), nullable=False),
        sa.Column("inq_last_6mths", sa.SmallInteger(), nullable=False),
        sa.Column("home_ownership", sa.String(length=32), nullable=True),
        sa.Column(
            "income_verification_status",
            sa.Enum("Verified", "Source Verified", "Not Verified", name="income_verification_enum"),
            nullable=False,
        ),
        sa.Column("int_rate", sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column("installment", sa.Numeric(precision=10, scale=2), nullable=True),
        sa.Column("pub_rec", sa.SmallInteger(), nullable=True),
        sa.Column("mort_acc", sa.SmallInteger(), nullable=True),
        sa.Column("total_rev_hi_lim", sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column("application_type", sa.String(length=32), nullable=True),
        sa.Column("sub_grade", sa.String(length=8), nullable=True),
        sa.Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("updated_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.CheckConstraint("annual_income > 0", name="ck_fin_annual_income_pos"),
        sa.CheckConstraint("monthly_income >= 0", name="ck_fin_monthly_income_nn"),
        sa.CheckConstraint("dti_percent IS NULL OR dti_percent >= 0", name="ck_fin_dti_nn"),
        sa.CheckConstraint(
            "fico_range_low IS NULL OR (fico_range_low BETWEEN 300 AND 850)",
            name="ck_fin_fico_bounds",
        ),
        sa.CheckConstraint(
            "credit_age_years IS NULL OR credit_age_years >= 0", name="ck_fin_credit_age_nn"
        ),
        sa.CheckConstraint(
            "revolving_util IS NULL OR revolving_util >= 0", name="ck_fin_revol_util_nn"
        ),
        sa.ForeignKeyConstraint(
            ["application_id"], ["loan_applications.application_id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("profile_id"),
        sa.UniqueConstraint("application_id"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )

    # 9. application_documents (generated active_marker enforces active-row uniqueness safely)
    op.create_table(
        "application_documents",
        sa.Column("document_id", BIGINT_U, autoincrement=True, nullable=False),
        sa.Column("application_id", BIGINT_U, nullable=False),
        sa.Column("document_name", sa.String(length=120), nullable=False),
        sa.Column("is_required", sa.Boolean(), nullable=False),
        sa.Column(
            "verification_status",
            sa.Enum("Verified", "Pending", "Missing", name="doc_verification_enum"),
            nullable=False,
        ),
        sa.Column("storage_key", sa.String(length=255), nullable=True),
        sa.Column("original_filename", sa.String(length=255), nullable=True),
        sa.Column("mime_type", sa.String(length=100), nullable=True),
        sa.Column("file_size_bytes", BIGINT_U, nullable=True),
        sa.Column("sha256_checksum", sa.CHAR(length=64), nullable=True),
        sa.Column("uploaded_by_user_id", BIGINT_U, nullable=True),
        sa.Column("verified_by_user_id", BIGINT_U, nullable=True),
        sa.Column("verified_by_label", sa.String(length=120), nullable=True),
        sa.Column("verified_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("updated_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("deleted_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column(
            "active_marker",
            mysql.TINYINT(),
            sa.Computed("IF(deleted_at IS NULL, 1, NULL)", persisted=True),
            nullable=True,
        ),
        sa.ForeignKeyConstraint(
            ["application_id"], ["loan_applications.application_id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["uploaded_by_user_id"], ["users.user_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["verified_by_user_id"], ["users.user_id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("document_id"),
        sa.UniqueConstraint(
            "application_id",
            "document_name",
            "active_marker",
            name="uq_app_documents_name_active",
        ),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index("ix_app_docs_app_status", "application_documents", ["application_id", "verification_status"])

    # 10. application_assignments (append-only)
    op.create_table(
        "application_assignments",
        sa.Column("assignment_id", BIGINT_U, autoincrement=True, nullable=False),
        sa.Column("application_id", BIGINT_U, nullable=False),
        sa.Column("previous_officer_id", BIGINT_U, nullable=True),
        sa.Column("assigned_officer_id", BIGINT_U, nullable=True),
        sa.Column("assigned_by_user_id", BIGINT_U, nullable=True),
        sa.Column("assigned_by_label", sa.String(length=120), nullable=False),
        sa.Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.ForeignKeyConstraint(
            ["application_id"], ["loan_applications.application_id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["assigned_by_user_id"], ["users.user_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["assigned_officer_id"], ["users.user_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["previous_officer_id"], ["users.user_id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("assignment_id"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index("ix_app_assign_app_created", "application_assignments", ["application_id", "created_at"])

    # 11. internal_notes
    op.create_table(
        "internal_notes",
        sa.Column("note_id", BIGINT_U, autoincrement=True, nullable=False),
        sa.Column("application_id", BIGINT_U, nullable=False),
        sa.Column("author_user_id", BIGINT_U, nullable=True),
        sa.Column("author_name", sa.String(length=120), nullable=False),
        sa.Column("author_role", sa.String(length=32), nullable=False),
        sa.Column(
            "note_type",
            sa.Enum(
                "Internal Note",
                "Officer Recommendation",
                "Supervisory Note",
                name="internal_note_type_enum",
            ),
            nullable=False,
        ),
        sa.Column("note_text", sa.Text(), nullable=False),
        sa.Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("updated_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("deleted_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.ForeignKeyConstraint(
            ["application_id"], ["loan_applications.application_id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["author_user_id"], ["users.user_id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("note_id"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index("ix_notes_app_created", "internal_notes", ["application_id", "created_at"])

    # 12. model_predictions (append-only)
    op.create_table(
        "model_predictions",
        sa.Column("prediction_id", BIGINT_U, autoincrement=True, nullable=False),
        sa.Column("application_id", BIGINT_U, nullable=False),
        sa.Column("stage", sa.Enum("stage1", "stage2", name="ml_stage_enum"), nullable=False),
        sa.Column(
            "prediction_origin",
            sa.Enum("live_ml_api", "demo_seed_historical", name="prediction_origin_enum"),
            nullable=False,
        ),
        sa.Column("probability", sa.Numeric(precision=6, scale=5), nullable=False),
        sa.Column("threshold", sa.Numeric(precision=4, scale=2), nullable=False),
        sa.Column("predicted_class", mysql.TINYINT(), nullable=False),
        sa.Column("predicted_label", sa.String(length=80), nullable=False),
        sa.Column("probabilities_json", sa.JSON(), nullable=False),
        sa.Column("request_payload_json", sa.JSON(), nullable=False),
        sa.Column("model_note", sa.String(length=255), nullable=True),
        sa.Column("ml_api_latency_ms", sa.Integer(), nullable=True),
        sa.Column("requested_by_user_id", BIGINT_U, nullable=True),
        sa.Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.CheckConstraint("probability >= 0 AND probability <= 1", name="ck_pred_prob_range"),
        sa.CheckConstraint("predicted_class IN (0, 1)", name="ck_pred_class_bin"),
        sa.ForeignKeyConstraint(
            ["application_id"], ["loan_applications.application_id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["requested_by_user_id"], ["users.user_id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("prediction_id"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index("ix_pred_app_stage_created", "model_predictions", ["application_id", "stage", "created_at"])

    # 13. manager_decisions (append-only, preserves point-in-time application_snapshot_json)
    op.create_table(
        "manager_decisions",
        sa.Column("decision_id", BIGINT_U, autoincrement=True, nullable=False),
        sa.Column("application_id", BIGINT_U, nullable=False),
        sa.Column(
            "outcome",
            sa.Enum(
                "Approved",
                "Rejected",
                "Returned for Additional Information",
                name="decision_outcome_enum",
            ),
            nullable=False,
        ),
        sa.Column("reason_code", sa.String(length=160), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=False),
        sa.Column("previous_status", sa.String(length=48), nullable=False),
        sa.Column("new_status", sa.String(length=48), nullable=False),
        sa.Column("decided_by_user_id", BIGINT_U, nullable=False),
        sa.Column("decided_by_role", sa.String(length=32), nullable=False),
        sa.Column("warnings_acknowledged", sa.Boolean(), nullable=False),
        sa.Column("acknowledged_warnings_json", sa.JSON(), nullable=True),
        sa.Column("stage1_prediction_id", BIGINT_U, nullable=True),
        sa.Column("stage2_prediction_id", BIGINT_U, nullable=True),
        sa.Column("application_snapshot_json", sa.JSON(), nullable=False),
        sa.Column("verification_percent", mysql.TINYINT(), nullable=False),
        sa.Column("decided_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.CheckConstraint(
            "verification_percent BETWEEN 0 AND 100", name="ck_decision_verif_pct_range"
        ),
        sa.ForeignKeyConstraint(
            ["application_id"], ["loan_applications.application_id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["decided_by_user_id"], ["users.user_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["stage1_prediction_id"], ["model_predictions.prediction_id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["stage2_prediction_id"], ["model_predictions.prediction_id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("decision_id"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index("ix_decisions_actor_decided", "manager_decisions", ["decided_by_user_id", "decided_at"])
    op.create_index("ix_decisions_app_decided", "manager_decisions", ["application_id", "decided_at"])

    # 14. application_status_history (append-only)
    op.create_table(
        "application_status_history",
        sa.Column("status_history_id", BIGINT_U, autoincrement=True, nullable=False),
        sa.Column("application_id", BIGINT_U, nullable=False),
        sa.Column("previous_status", sa.String(length=48), nullable=True),
        sa.Column("new_status", sa.String(length=48), nullable=False),
        sa.Column("changed_by_user_id", BIGINT_U, nullable=True),
        sa.Column("changed_by_actor", sa.String(length=120), nullable=False),
        sa.Column("changed_by_role", sa.String(length=32), nullable=False),
        sa.Column("change_action", sa.String(length=80), nullable=False),
        sa.Column("change_reason", sa.String(length=500), nullable=True),
        sa.Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.ForeignKeyConstraint(
            ["application_id"], ["loan_applications.application_id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["changed_by_user_id"], ["users.user_id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("status_history_id"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index("ix_status_hist_app_created", "application_status_history", ["application_id", "created_at"])

    # 15. notifications
    op.create_table(
        "notifications",
        sa.Column("notification_id", BIGINT_U, autoincrement=True, nullable=False),
        sa.Column("institution_id", BIGINT_U, nullable=False),
        sa.Column("recipient_user_id", BIGINT_U, nullable=False),
        sa.Column("application_id", BIGINT_U, nullable=True),
        sa.Column("title", sa.String(length=160), nullable=False),
        sa.Column("body", sa.String(length=500), nullable=False),
        sa.Column(
            "severity",
            sa.Enum("info", "warning", "action_required", name="notification_severity_enum"),
            nullable=False,
        ),
        sa.Column("is_read", sa.Boolean(), nullable=False),
        sa.Column("read_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.ForeignKeyConstraint(
            ["application_id"], ["loan_applications.application_id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["institution_id"], ["institutions.institution_id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["recipient_user_id"], ["users.user_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("notification_id"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index("ix_notif_user_read_created", "notifications", ["recipient_user_id", "is_read", "created_at"])

    # 16. audit_logs (append-only)
    op.create_table(
        "audit_logs",
        sa.Column("audit_id", BIGINT_U, autoincrement=True, nullable=False),
        sa.Column("institution_id", BIGINT_U, nullable=True),
        sa.Column("actor_user_id", BIGINT_U, nullable=True),
        sa.Column("actor_email", sa.String(length=191), nullable=True),
        sa.Column("actor_role", sa.String(length=32), nullable=True),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("entity_type", sa.String(length=48), nullable=False),
        sa.Column("entity_id", sa.String(length=64), nullable=False),
        sa.Column("request_id", sa.CHAR(length=36), nullable=True),
        sa.Column("ip_address", sa.String(length=45), nullable=True),
        sa.Column("previous_state_json", sa.JSON(), nullable=True),
        sa.Column("new_state_json", sa.JSON(), nullable=True),
        sa.Column("summary", sa.String(length=255), nullable=False),
        sa.Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.user_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["institution_id"], ["institutions.institution_id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("audit_id"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index("ix_audit_actor_created", "audit_logs", ["actor_user_id", "created_at"])
    op.create_index("ix_audit_entity_created", "audit_logs", ["entity_type", "entity_id", "created_at"])
    op.create_index("ix_audit_inst_created", "audit_logs", ["institution_id", "created_at"])

    # 17. overview_portfolio_snapshots
    op.create_table(
        "overview_portfolio_snapshots",
        sa.Column("snapshot_id", BIGINT_U, autoincrement=True, nullable=False),
        sa.Column("institution_id", BIGINT_U, nullable=False),
        sa.Column("snapshot_key", sa.String(length=64), nullable=False),
        sa.Column("snapshot_label", sa.String(length=120), nullable=False),
        sa.Column("record_count", sa.Integer(), nullable=False),
        sa.Column("payload_json", sa.JSON(), nullable=False),
        sa.Column("is_illustrative", sa.Boolean(), nullable=False),
        sa.Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.ForeignKeyConstraint(
            ["institution_id"], ["institutions.institution_id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("snapshot_id"),
        sa.UniqueConstraint("institution_id", "snapshot_key", name="uq_overview_snapshot_key"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )


def downgrade() -> None:
    # In MySQL 8 InnoDB, DROP TABLE removes the table's indexes and FK constraints cleanly
    # in reverse dependency order without hitting error 1553 on FK-backing secondary indexes.
    op.drop_table("overview_portfolio_snapshots")
    op.drop_table("audit_logs")
    op.drop_table("notifications")
    op.drop_table("application_status_history")
    op.drop_table("manager_decisions")
    op.drop_table("model_predictions")
    op.drop_table("internal_notes")
    op.drop_table("application_assignments")
    op.drop_table("application_documents")
    op.drop_table("applicant_financial_profiles")
    op.drop_table("loan_applications")
    op.drop_table("user_sessions")
    op.drop_table("users")
    op.drop_table("role_permissions")
    op.drop_table("permissions")
    op.drop_table("roles")
    op.drop_table("institutions")
