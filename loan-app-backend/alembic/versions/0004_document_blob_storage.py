"""Add application_document_blobs LONGBLOB table for Render Free persistent document storage.

Revision ID: 0004_document_blob_storage
Revises: 0003_application_integrity
Create Date: 2026-12-08 01:25:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = "0004_document_blob_storage"
down_revision = "0003_application_integrity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "application_document_blobs",
        sa.Column("document_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("content_bytes", mysql.LONGBLOB(), nullable=False),
        sa.Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("updated_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["application_documents.document_id"],
            name="fk_app_doc_blobs_document_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("document_id"),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
    )


def downgrade() -> None:
    op.drop_table("application_document_blobs")
