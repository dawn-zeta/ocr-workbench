"""初始表结构：单据、明细、归档设置与识别引擎

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001_initial_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NOW_SERVER_DEFAULT = sa.text("(strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))")


def upgrade() -> None:
    op.create_table(
        "documents",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("filename", sa.Text(), nullable=False, server_default=sa.text("''")),
        sa.Column("customer_name", sa.Text(), nullable=False, server_default=sa.text("''")),
        sa.Column("doc_no", sa.Text(), nullable=False, server_default=sa.text("''")),
        sa.Column("doc_date", sa.Text(), nullable=False, server_default=sa.text("''")),
        sa.Column("default_tax_rate", sa.Text(), nullable=False, server_default=sa.text("'0'")),
        sa.Column("amount_mode", sa.Text(), nullable=False, server_default=sa.text("'含税'")),
        sa.Column("status", sa.Text(), nullable=False, server_default=sa.text("'pending'")),
        sa.Column("subtotal", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("tax", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("total", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("recognized_total", sa.Integer(), nullable=True),
        sa.Column("calculated_at", sa.Text(), nullable=True),
        sa.Column("archived_at", sa.Text(), nullable=True),
        sa.Column("duplicate_ignored_with", sa.Text(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("created_at", sa.Text(), nullable=False, server_default=NOW_SERVER_DEFAULT),
        sa.Column("updated_at", sa.Text(), nullable=False, server_default=NOW_SERVER_DEFAULT),
    )
    op.create_index("idx_status", "documents", ["status"])
    op.create_index("idx_doc_date", "documents", ["doc_date"])
    op.create_index("idx_created_at", "documents", ["created_at"])
    op.create_index("idx_archived_at", "documents", ["archived_at"])

    op.create_table(
        "archive_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("enabled", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("cycle", sa.Text(), nullable=False, server_default=sa.text("'monthly'")),
        sa.Column("month", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("day", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("last_checked_at", sa.Text(), nullable=True),
        sa.Column("last_archive_at", sa.Text(), nullable=True),
        sa.Column("updated_at", sa.Text(), nullable=False, server_default=NOW_SERVER_DEFAULT),
        sa.CheckConstraint("id = 1", name="ck_archive_settings_singleton"),
    )

    op.create_table(
        "ocr_engines",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("provider", sa.String(length=16), nullable=False),
        sa.Column("endpoint", sa.Text(), nullable=False, server_default=sa.text("''")),
        sa.Column("model", sa.Text(), nullable=False, server_default=sa.text("''")),
        sa.Column("api_key", sa.Text(), nullable=False, server_default=sa.text("''")),
        sa.Column("timeout_sec", sa.Integer(), nullable=False, server_default=sa.text("60")),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("1")),
        sa.Column("builtin", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("note", sa.Text(), nullable=False, server_default=sa.text("''")),
        sa.Column("created_at", sa.Text(), nullable=False, server_default=NOW_SERVER_DEFAULT),
        sa.Column("updated_at", sa.Text(), nullable=False, server_default=NOW_SERVER_DEFAULT),
    )

    op.create_table(
        "document_items",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "document_id",
            sa.Integer(),
            sa.ForeignKey("documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.Text(), nullable=False, server_default=sa.text("''")),
        sa.Column("spec", sa.Text(), nullable=False, server_default=sa.text("''")),
        sa.Column("unit", sa.Text(), nullable=False, server_default=sa.text("''")),
        sa.Column("qty", sa.Text(), nullable=False, server_default=sa.text("'0'")),
        sa.Column("unit_price", sa.Text(), nullable=False, server_default=sa.text("'0'")),
        sa.Column("amount", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("recognized_amount", sa.Integer(), nullable=True),
        sa.Column("tax_rate", sa.Text(), nullable=False, server_default=sa.text("'0'")),
        sa.Column("diff_confirmed", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("remark", sa.Text(), nullable=False, server_default=sa.text("''")),
        sa.Column("sort", sa.Integer(), nullable=False, server_default=sa.text("0")),
    )
    op.create_index("idx_document_id", "document_items", ["document_id"])


def downgrade() -> None:
    op.drop_index("idx_document_id", table_name="document_items")
    op.drop_table("document_items")
    op.drop_table("ocr_engines")
    op.drop_table("archive_settings")
    op.drop_index("idx_archived_at", table_name="documents")
    op.drop_index("idx_created_at", table_name="documents")
    op.drop_index("idx_doc_date", table_name="documents")
    op.drop_index("idx_status", table_name="documents")
    op.drop_table("documents")
