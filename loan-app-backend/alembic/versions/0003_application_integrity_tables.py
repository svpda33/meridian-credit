"""Create Application Integrity & Anomaly Detection tables (integrity_checks, integrity_findings, integrity_reviews, integrity_rule_configs).

Revision ID: 0003_application_integrity
Revises: 0002_applicant_intake_fields
Create Date: 2026-12-06
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql


revision = "0003_application_integrity"
down_revision = "0002_applicant_intake_fields"
branch_labels = None
depends_on = None

BIGINT_U = mysql.BIGINT(unsigned=True)


def upgrade() -> None:
    op.create_table(
        "integrity_checks",
        sa.Column("check_id", BIGINT_U, autoincrement=True, nullable=False),
        sa.Column("application_id", BIGINT_U, nullable=False),
        sa.Column("institution_id", BIGINT_U, nullable=False),
        sa.Column("triggered_by_user_id", BIGINT_U, nullable=True),
        sa.Column("triggered_by_role", sa.String(length=32), nullable=False),
        sa.Column(
            "overall_status",
            sa.Enum(
                "No Issue Detected",
                "Review Required",
                "Information Unavailable",
                name="integrity_overall_status_enum",
            ),
            nullable=False,
        ),
        sa.Column("open_findings_count", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("high_count", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("medium_count", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("low_count", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("informational_count", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("rules_evaluated_count", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("unavailable_checks_json", sa.JSON(), nullable=False),
        sa.Column("started_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("completed_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.ForeignKeyConstraint(["application_id"], ["loan_applications.application_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["institution_id"], ["institutions.institution_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["triggered_by_user_id"], ["users.user_id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("check_id"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index("ix_int_checks_app_completed", "integrity_checks", ["application_id", "completed_at"])
    op.create_index("ix_int_checks_inst_completed", "integrity_checks", ["institution_id", "completed_at"])

    op.create_table(
        "integrity_findings",
        sa.Column("finding_id", BIGINT_U, autoincrement=True, nullable=False),
        sa.Column("finding_code", sa.String(length=32), nullable=False),
        sa.Column("application_id", BIGINT_U, nullable=False),
        sa.Column("institution_id", BIGINT_U, nullable=False),
        sa.Column("last_check_id", BIGINT_U, nullable=True),
        sa.Column(
            "category",
            sa.Enum(
                "Duplicate Application",
                "Duplicate Document",
                "Financial Consistency",
                "Employment & Identity Consistency",
                "Unusual Application Pattern",
                name="integrity_category_enum",
            ),
            nullable=False,
        ),
        sa.Column("rule_id", sa.String(length=64), nullable=False),
        sa.Column("dedup_key", sa.String(length=160), nullable=False),
        sa.Column(
            "classification",
            sa.Enum(
                "Confirmed Data Mismatch",
                "Possible Duplicate",
                "Incomplete Record",
                "Unverified Pattern",
                name="integrity_classification_enum",
            ),
            nullable=False,
        ),
        sa.Column(
            "severity",
            sa.Enum("Informational", "Low", "Medium", "High", name="integrity_severity_enum"),
            nullable=False,
        ),
        sa.Column("title", sa.String(length=180), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("evidence_json", sa.JSON(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "Open",
                "Under Review",
                "Resolved",
                "False Positive",
                "Unable to Verify",
                name="integrity_finding_status_enum",
            ),
            nullable=False,
            server_default="Open",
        ),
        sa.Column("assigned_reviewer_user_id", BIGINT_U, nullable=True),
        sa.Column("reviewer_comments", sa.Text(), nullable=True),
        sa.Column("resolution_reason", sa.Text(), nullable=True),
        sa.Column("resolved_by_user_id", BIGINT_U, nullable=True),
        sa.Column("resolved_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("detected_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("last_detected_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("updated_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.ForeignKeyConstraint(["application_id"], ["loan_applications.application_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["institution_id"], ["institutions.institution_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["last_check_id"], ["integrity_checks.check_id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["assigned_reviewer_user_id"], ["users.user_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["resolved_by_user_id"], ["users.user_id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("finding_id"),
        sa.UniqueConstraint("finding_code", name="uq_integrity_finding_code"),
        sa.UniqueConstraint("application_id", "dedup_key", name="uq_integrity_finding_app_dedup"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index("ix_int_findings_app_status", "integrity_findings", ["application_id", "status"])
    op.create_index("ix_int_findings_inst_sev_status", "integrity_findings", ["institution_id", "severity", "status"])
    op.create_index("ix_int_findings_inst_cat_det", "integrity_findings", ["institution_id", "category", "detected_at"])

    op.create_table(
        "integrity_reviews",
        sa.Column("review_id", BIGINT_U, autoincrement=True, nullable=False),
        sa.Column("finding_id", BIGINT_U, nullable=False),
        sa.Column("application_id", BIGINT_U, nullable=False),
        sa.Column(
            "action",
            sa.Enum(
                "REVIEW_COMMENT",
                "STATUS_UNDER_REVIEW",
                "RESOLVED",
                "FALSE_POSITIVE",
                "UNABLE_TO_VERIFY",
                "REOPENED",
                "MANAGER_ACKNOWLEDGED",
                name="integrity_review_action_enum",
            ),
            nullable=False,
        ),
        sa.Column("previous_status", sa.String(length=32), nullable=True),
        sa.Column("new_status", sa.String(length=32), nullable=False),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("resolution_reason", sa.Text(), nullable=True),
        sa.Column("actor_user_id", BIGINT_U, nullable=False),
        sa.Column("actor_name", sa.String(length=120), nullable=False),
        sa.Column("actor_role", sa.String(length=32), nullable=False),
        sa.Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.ForeignKeyConstraint(["finding_id"], ["integrity_findings.finding_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["application_id"], ["loan_applications.application_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.user_id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("review_id"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index("ix_int_reviews_finding_created", "integrity_reviews", ["finding_id", "created_at"])
    op.create_index("ix_int_reviews_app_created", "integrity_reviews", ["application_id", "created_at"])

    op.create_table(
        "integrity_rule_configs",
        sa.Column("config_id", BIGINT_U, autoincrement=True, nullable=False),
        sa.Column("institution_id", BIGINT_U, nullable=False),
        sa.Column("rule_id", sa.String(length=64), nullable=False),
        sa.Column("is_enabled", sa.Boolean(), nullable=False, server_default=sa.text("1")),
        sa.Column("window_days", sa.Integer(), nullable=False, server_default="30"),
        sa.Column("updated_by_user_id", BIGINT_U, nullable=True),
        sa.Column("updated_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.ForeignKeyConstraint(["institution_id"], ["institutions.institution_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["updated_by_user_id"], ["users.user_id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("config_id"),
        sa.UniqueConstraint("institution_id", "rule_id", name="uq_integrity_rule_inst"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )


def downgrade() -> None:
    op.drop_table("integrity_rule_configs")
    op.drop_table("integrity_reviews")
    op.drop_table("integrity_findings")
    op.drop_table("integrity_checks")
