from datetime import datetime, timezone

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


class Base(DeclarativeBase):
    pass


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (
        Index("idx_status", "status"),
        Index("idx_doc_date", "doc_date"),
        Index("idx_created_at", "created_at"),
        Index("idx_archived_at", "archived_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default=text("''"))
    filename: Mapped[str] = mapped_column(Text, nullable=False, default="")
    source_label: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default=text("''"))
    company_name: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default=text("''"))
    customer_name: Mapped[str] = mapped_column(Text, nullable=False, default="")
    doc_no: Mapped[str] = mapped_column(Text, nullable=False, default="")
    doc_date: Mapped[str] = mapped_column(Text, nullable=False, default="")
    default_tax_rate: Mapped[str] = mapped_column(Text, nullable=False, default="0.06")
    formula_id: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="standard",
        server_default=text("'standard'"),
    )
    amount_mode: Mapped[str] = mapped_column(Text, nullable=False, default="不含税")
    status: Mapped[str] = mapped_column(Text, nullable=False, default="pending")
    subtotal: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    tax: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    total: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    recognized_total: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_diff_confirmed: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    raw_output: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default=text("''"))
    raw_engine_name: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=text("''")
    )
    image_path: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default=text("''"))
    calculated_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    archived_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    duplicate_ignored_with: Mapped[str] = mapped_column(Text, nullable=False, default="[]", server_default=text("'[]'"))
    created_at: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default=utc_now_iso,
        server_default=text("(strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))"),
    )
    updated_at: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default=utc_now_iso,
        onupdate=utc_now_iso,
        server_default=text("(strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))"),
    )

    items: Mapped[list["DocumentItem"]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class DocumentItem(Base):
    __tablename__ = "document_items"
    __table_args__ = (Index("idx_document_id", "document_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    document_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(Text, nullable=False, default="")
    spec: Mapped[str] = mapped_column(Text, nullable=False, default="")
    unit: Mapped[str] = mapped_column(Text, nullable=False, default="")
    qty: Mapped[str] = mapped_column(Text, nullable=False, default="0")
    unit_price: Mapped[str] = mapped_column(Text, nullable=False, default="0")
    amount: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    recognized_amount: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tax_rate: Mapped[str] = mapped_column(Text, nullable=False, default="0.06")
    diff_confirmed: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    remark: Mapped[str] = mapped_column(Text, nullable=False, default="")
    sort: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))

    document: Mapped[Document] = relationship(back_populates="items")


class ArchiveSettings(Base):
    __tablename__ = "archive_settings"
    __table_args__ = (CheckConstraint("id = 1", name="ck_archive_settings_singleton"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    enabled: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default=text("1"))
    cycle: Mapped[str] = mapped_column(Text, nullable=False, default="monthly", server_default=text("'monthly'"))
    month: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default=text("1"))
    day: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default=text("1"))
    last_checked_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_archive_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default=utc_now_iso,
        onupdate=utc_now_iso,
        server_default=text("(strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))"),
    )


class OcrEngine(Base):
    __tablename__ = "ocr_engines"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    provider: Mapped[str] = mapped_column(String(16), nullable=False)
    endpoint: Mapped[str] = mapped_column(Text, nullable=False, default="")
    model: Mapped[str] = mapped_column(Text, nullable=False, default="")
    api_key: Mapped[str] = mapped_column(Text, nullable=False, default="")
    timeout_sec: Mapped[int] = mapped_column(Integer, nullable=False, default=60, server_default=text("60"))
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("1"))
    builtin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("0"))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("0"))
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default=utc_now_iso,
        server_default=text("(strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))"),
    )
    updated_at: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default=utc_now_iso,
        onupdate=utc_now_iso,
        server_default=text("(strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))"),
    )
