"""补充单据台账字段：批次、原图、原始输出、合计差异与核算公式标识

Revision ID: 0002_document_ledger_fields
Revises: 0001_initial_schema
Create Date: 2026-12-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_document_ledger_fields"
down_revision: str | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "documents",
        sa.Column("batch_id", sa.Text(), nullable=False, server_default=sa.text("''")),
    )
    op.add_column(
        "documents",
        sa.Column("source_label", sa.Text(), nullable=False, server_default=sa.text("''")),
    )
    op.add_column(
        "documents",
        sa.Column("formula_id", sa.Text(), nullable=False, server_default=sa.text("'standard'")),
    )
    op.add_column(
        "documents",
        sa.Column("total_diff_confirmed", sa.Integer(), nullable=False, server_default=sa.text("0")),
    )
    op.add_column(
        "documents",
        sa.Column("raw_output", sa.Text(), nullable=False, server_default=sa.text("''")),
    )
    op.add_column(
        "documents",
        sa.Column("image_path", sa.Text(), nullable=False, server_default=sa.text("''")),
    )
    op.execute("UPDATE documents SET source_label = '图' || id WHERE source_label = ''")


def downgrade() -> None:
    with op.batch_alter_table("documents") as batch_op:
        batch_op.drop_column("image_path")
        batch_op.drop_column("raw_output")
        batch_op.drop_column("total_diff_confirmed")
        batch_op.drop_column("formula_id")
        batch_op.drop_column("source_label")
        batch_op.drop_column("batch_id")
