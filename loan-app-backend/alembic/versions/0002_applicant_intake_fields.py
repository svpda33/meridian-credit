"""Add optional applicant intake fields (applicant_dob, residential_address, employment_status).

Revision ID: 0002_applicant_intake_fields
Revises: 0001_initial_schema
Create Date: 2026-12-06
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0002_applicant_intake_fields"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("loan_applications", sa.Column("applicant_dob", sa.Date(), nullable=True))
    op.add_column(
        "loan_applications",
        sa.Column("residential_address", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "applicant_financial_profiles",
        sa.Column("employment_status", sa.String(length=48), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("applicant_financial_profiles", "employment_status")
    op.drop_column("loan_applications", "residential_address")
    op.drop_column("loan_applications", "applicant_dob")
