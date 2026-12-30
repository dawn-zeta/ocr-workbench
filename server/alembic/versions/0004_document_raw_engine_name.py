"""新增单据 OCR 识别引擎名称字段

Revision ID: 0004_document_raw_engine_name
Revises: 0003_document_company_name
Create Date: 2026-12-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004_document_raw_engine_name"
down_revision: str | None = "0003_document_company_name"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "documents",
        sa.Column("raw_engine_name", sa.Text(), nullable=False, server_default=sa.text("''")),
    )


def downgrade() -> None:
    with op.batch_alter_table("documents") as batch_op:
        batch_op.drop_column("raw_engine_name")
