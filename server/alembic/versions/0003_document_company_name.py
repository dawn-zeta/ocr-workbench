"""新增单据公司名称字段，并按历史单据原始输出首行公司抬头回填

Revision ID: 0003_document_company_name
Revises: 0002_document_ledger_fields
Create Date: 2026-12-30
"""

import re
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_document_company_name"
down_revision: str | None = "0002_document_ledger_fields"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

BUYER_LABEL_RE = re.compile(
    r"^(?:购买方|购方|购货单位|客户|买方|甲方)(?:信息|名称)?\s*[:：]"
)
SELLER_LABEL_RE = re.compile(
    r"^(?:销售方名称|销方名称|销货单位名称|销售方|销方|销货单位|卖方|公司名称)\s*[:：]\s*"
)
COMPANY_LINE_RE = re.compile(
    r"^([\u4e00-\u9fffA-Za-z0-9（）()·\-\s]{2,40}?"
    r"(?:有限责任公司|股份有限公司|有限公司|公司|集团|厂|商行|商贸|经营部|商店|店|中心|工作室|合作社|事务所|医院|学校|银行|酒店|超市))"
    r"(?=$|[\s|｜,，;；:：]|销售单|送货单|收据|发票|出库单|入库单)"
)


def _derive_company_name(customer_name: str, raw_output: str) -> str:
    fallback = (customer_name or "").strip()
    first_line = ""
    for line in (raw_output or "").splitlines():
        candidate = line.strip()
        if not candidate:
            continue
        first_line = candidate
        break
    if not first_line:
        return fallback

    candidate = re.sub(r"^#+\s*", "", first_line).replace("**", "").strip()
    if not candidate or candidate.startswith("|") or candidate.startswith("<"):
        return fallback
    if BUYER_LABEL_RE.match(candidate):
        return fallback
    candidate = SELLER_LABEL_RE.sub("", candidate).strip()
    match = COMPANY_LINE_RE.match(candidate)
    if not match:
        return fallback
    return match.group(1).strip() or fallback


def upgrade() -> None:
    op.add_column(
        "documents",
        sa.Column("company_name", sa.Text(), nullable=False, server_default=sa.text("''")),
    )
    connection = op.get_bind()
    rows = connection.execute(
        sa.text("SELECT id, customer_name, raw_output FROM documents")
    ).mappings().all()
    for row in rows:
        company_name = _derive_company_name(
            row["customer_name"] or "",
            row["raw_output"] or "",
        )
        connection.execute(
            sa.text("UPDATE documents SET company_name = :company_name WHERE id = :id"),
            {"company_name": company_name, "id": row["id"]},
        )


def downgrade() -> None:
    with op.batch_alter_table("documents") as batch_op:
        batch_op.drop_column("company_name")
