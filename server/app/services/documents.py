import base64
import binascii
import json
import re
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.config import settings
from app.db_models import Document, DocumentItem, utc_now_iso
from app.schemas import (
    AmountMode,
    DocumentItemOut,
    DocumentItemPayload,
    DocumentListResponse,
    DocumentOut,
    DocumentPayload,
    DocumentStatus,
)
from app.services.accounting import (
    DEFAULT_FORMULA_ID,
    FormulaNotFoundError,
    LineInput,
    calculate_document,
    get_formula,
)

MAX_IMAGE_BYTES = 10 * 1024 * 1024
IMAGE_DATA_URL_RE = re.compile(
    r"^data:(image/(?:png|jpeg|jpg|webp|gif|bmp));base64,(.+)$",
    re.IGNORECASE | re.DOTALL,
)
IMAGE_EXT_BY_MIME = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/jpg": "jpg",
    "image/webp": "webp",
    "image/gif": "gif",
    "image/bmp": "bmp",
}


class DocumentError(Exception):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _to_db_amount_mode(mode: AmountMode) -> str:
    return "不含税" if mode == "exclusive" else "含税"


def _from_db_amount_mode(mode: str | None) -> AmountMode:
    return "exclusive" if mode == "不含税" else "inclusive"


def _parse_doc_id(doc_id: str) -> int:
    try:
        value = int(str(doc_id).strip())
    except ValueError as exc:
        raise DocumentError("未找到指定的单据", 404) from exc
    if value <= 0:
        raise DocumentError("未找到指定的单据", 404)
    return value


def _decode_json_list(raw: str | None) -> list[str]:
    try:
        parsed = json.loads(raw or "[]")
    except (TypeError, ValueError):
        return []
    if not isinstance(parsed, list):
        return []
    return [item for item in parsed if isinstance(item, str)]


def _normalize_duplicate_ids(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        text = str(value).strip()
        if text and text not in seen:
            seen.add(text)
            result.append(text)
    return result


def _normalize_formula_id(raw: str | None) -> str:
    key = (raw or "").strip() or DEFAULT_FORMULA_ID
    try:
        get_formula(key)
    except FormulaNotFoundError as exc:
        raise DocumentError(str(exc), 422) from exc
    return key


def _line_inputs(items: list[DocumentItemPayload]) -> list[LineInput]:
    return [
        LineInput(
            name=item.name,
            qty=item.qty,
            unit_price=item.unit_price,
            tax_rate=item.tax_rate,
            recognized_amount=item.recognized_amount,
            diff_confirmed=item.diff_confirmed,
        )
        for item in items
    ]


def _calculate_payload(payload: DocumentPayload, formula_id: str):
    try:
        return calculate_document(
            _line_inputs(payload.items),
            payload.amount_mode,
            payload.recognized_total,
            payload.total_diff_confirmed,
            formula_id,
        )
    except FormulaNotFoundError as exc:
        raise DocumentError(str(exc), 422) from exc


def _assert_calculable(calc) -> None:
    if calc.issue_count == 0:
        return
    detail = calc.issue_summary() or f"{calc.issue_count} 项校验未通过"
    raise DocumentError(f"无法保存核算：{detail}", 422)


def _decode_image_data_url(data_url: str) -> tuple[bytes, str]:
    match = IMAGE_DATA_URL_RE.match(data_url.strip())
    if match is None:
        raise DocumentError("原图格式不支持，请上传 PNG / JPG / WebP / GIF / BMP 图片", 422)
    mime = match.group(1).lower()
    raw = re.sub(r"\s+", "", match.group(2))
    try:
        content = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise DocumentError("原图数据解码失败，请重新上传", 422) from exc
    if not content:
        raise DocumentError("原图数据为空，请重新上传", 422)
    if len(content) > MAX_IMAGE_BYTES:
        raise DocumentError("图片不能超过 10MB", 413)
    return content, IMAGE_EXT_BY_MIME.get(mime.replace("image/jpg", "image/jpeg"), "png")


def _write_upload(content: bytes, ext: str) -> str:
    settings.uploads_path.mkdir(parents=True, exist_ok=True)
    filename = f"{uuid4().hex}.{ext}"
    (settings.uploads_path / filename).write_bytes(content)
    return f"uploads/{filename}"


def _resolve_upload_path(stored: str | None) -> Path | None:
    if not stored or not stored.strip():
        return None
    filename = Path(stored.replace("\\", "/")).name
    if not filename or filename in {".", ".."}:
        return None
    return settings.uploads_path / filename


def _remove_upload_file(stored: str | None) -> None:
    path = _resolve_upload_path(stored)
    if path is None:
        return
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def _get_document(db: Session, doc_id: str) -> Document:
    numeric_id = _parse_doc_id(doc_id)
    doc = db.scalar(
        select(Document)
        .options(selectinload(Document.items))
        .where(Document.id == numeric_id)
    )
    if doc is None:
        raise DocumentError("未找到指定的单据", 404)
    return doc


def _serialize_item(item: DocumentItem) -> DocumentItemOut:
    return DocumentItemOut(
        id=str(item.id),
        name=item.name,
        spec=item.spec,
        unit=item.unit,
        qty=item.qty,
        unit_price=item.unit_price,
        amount=item.amount,
        recognized_amount=item.recognized_amount,
        tax_rate=item.tax_rate,
        diff_confirmed=bool(item.diff_confirmed),
        remark=item.remark,
    )


def _serialize_document(doc: Document) -> DocumentOut:
    items = sorted(doc.items, key=lambda item: (item.sort, item.id or 0))
    image_url = ""
    if doc.image_path:
        stem = Path(doc.image_path).stem
        image_url = f"/api/documents/{doc.id}/image?v={stem}"
    status: DocumentStatus = "calculated" if doc.status == "calculated" else "pending"
    return DocumentOut(
        id=str(doc.id),
        batch_id=doc.batch_id or "",
        filename=doc.filename or "",
        source_label=(doc.source_label or "").strip() or f"图{doc.id}",
        image_url=image_url,
        company_name=doc.company_name or "",
        customer_name=doc.customer_name or "",
        doc_no=doc.doc_no or "",
        doc_date=doc.doc_date or "",
        default_tax_rate=doc.default_tax_rate or "",
        formula_id=doc.formula_id or DEFAULT_FORMULA_ID,
        amount_mode=_from_db_amount_mode(doc.amount_mode),
        status=status,
        subtotal=int(doc.subtotal or 0),
        tax=int(doc.tax or 0),
        total=int(doc.total or 0),
        recognized_total=doc.recognized_total,
        total_diff_confirmed=bool(doc.total_diff_confirmed),
        raw_output=doc.raw_output or "",
        raw_engine_name=doc.raw_engine_name or "",
        calculated_at=doc.calculated_at,
        archived_at=doc.archived_at,
        duplicate_ignored_with=_decode_json_list(doc.duplicate_ignored_with),
        created_at=doc.created_at,
        updated_at=doc.updated_at,
        items=[_serialize_item(item) for item in items],
    )


def build_documents_response(db: Session) -> DocumentListResponse:
    rows = db.scalars(
        select(Document).options(selectinload(Document.items)).order_by(Document.id.asc())
    ).all()
    return DocumentListResponse(documents=[_serialize_document(row) for row in rows])


def _replace_items(
    doc: Document,
    payload_items: list[DocumentItemPayload],
    amount_lines: list[int | None],
) -> None:
    doc.items.clear()
    for index, item in enumerate(payload_items):
        doc.items.append(
            DocumentItem(
                name=item.name,
                spec=item.spec,
                unit=item.unit,
                qty=item.qty,
                unit_price=item.unit_price,
                amount=amount_lines[index] if index < len(amount_lines) and amount_lines[index] is not None else 0,
                recognized_amount=item.recognized_amount,
                tax_rate=item.tax_rate,
                diff_confirmed=1 if item.diff_confirmed else 0,
                remark=item.remark,
                sort=index,
            )
        )


def create_document(db: Session, payload: DocumentPayload) -> DocumentOut:
    formula_id = _normalize_formula_id(payload.formula_id)
    calc = _calculate_payload(payload, formula_id)
    if payload.status == "calculated":
        _assert_calculable(calc)

    saved_file: Path | None = None
    try:
        new_image_path = ""
        if payload.image_data_url and payload.image_data_url.strip():
            content, ext = _decode_image_data_url(payload.image_data_url)
            new_image_path = _write_upload(content, ext)
            saved_file = _resolve_upload_path(new_image_path)

        now = utc_now_iso()
        default_tax_rate = (payload.default_tax_rate or "").strip() or settings.default_tax_rate
        doc = Document(
            batch_id=payload.batch_id.strip(),
            filename=payload.filename.strip(),
            source_label=payload.source_label.strip(),
            company_name=payload.company_name.strip(),
            customer_name=payload.customer_name.strip(),
            doc_no=payload.doc_no.strip(),
            doc_date=payload.doc_date.strip(),
            default_tax_rate=default_tax_rate,
            formula_id=formula_id,
            amount_mode=_to_db_amount_mode(payload.amount_mode),
            status=payload.status,
            subtotal=calc.subtotal_cents,
            tax=calc.tax_cents,
            total=calc.total_cents,
            recognized_total=payload.recognized_total,
            total_diff_confirmed=1 if payload.total_diff_confirmed else 0,
            raw_output=payload.raw_output,
            raw_engine_name=payload.raw_engine_name.strip(),
            image_path=new_image_path,
            calculated_at=now if payload.status == "calculated" else None,
            archived_at=None,
            duplicate_ignored_with=json.dumps(_normalize_duplicate_ids(payload.duplicate_ignored_with), ensure_ascii=False),
            created_at=now,
            updated_at=now,
        )
        _replace_items(doc, payload.items, [line.amount_cents for line in calc.lines])
        db.add(doc)
        db.flush()
        if not doc.source_label:
            doc.source_label = f"图{doc.id}"
        db.commit()
        return _serialize_document(doc)
    except Exception:
        db.rollback()
        if saved_file is not None:
            try:
                saved_file.unlink(missing_ok=True)
            except OSError:
                pass
        raise


def update_document(db: Session, doc_id: str, payload: DocumentPayload) -> DocumentOut:
    doc = _get_document(db, doc_id)
    if doc.archived_at:
        raise DocumentError("已归档单据不可修改，请先撤销归档", 409)

    old_image_path = doc.image_path
    saved_file: Path | None = None
    try:
        formula_id = _normalize_formula_id(payload.formula_id)
        calc = _calculate_payload(payload, formula_id)
        if payload.status == "calculated":
            _assert_calculable(calc)

        new_image_path = doc.image_path
        if payload.image_data_url and payload.image_data_url.strip():
            content, ext = _decode_image_data_url(payload.image_data_url)
            new_image_path = _write_upload(content, ext)
            saved_file = _resolve_upload_path(new_image_path)

        now = utc_now_iso()
        doc.batch_id = payload.batch_id.strip()
        doc.filename = payload.filename.strip()
        doc.source_label = payload.source_label.strip() or doc.source_label or f"图{doc.id}"
        doc.company_name = payload.company_name.strip()
        doc.customer_name = payload.customer_name.strip()
        doc.doc_no = payload.doc_no.strip()
        doc.doc_date = payload.doc_date.strip()
        doc.default_tax_rate = (
            payload.default_tax_rate.strip()
            if payload.default_tax_rate is not None
            else doc.default_tax_rate
        )
        doc.formula_id = formula_id
        doc.amount_mode = _to_db_amount_mode(payload.amount_mode)
        doc.status = payload.status
        doc.subtotal = calc.subtotal_cents
        doc.tax = calc.tax_cents
        doc.total = calc.total_cents
        doc.recognized_total = payload.recognized_total
        doc.total_diff_confirmed = 1 if payload.total_diff_confirmed else 0
        doc.raw_output = payload.raw_output
        doc.raw_engine_name = payload.raw_engine_name.strip()
        doc.image_path = new_image_path
        doc.calculated_at = now if payload.status == "calculated" else None
        doc.duplicate_ignored_with = json.dumps(
            _normalize_duplicate_ids(payload.duplicate_ignored_with),
            ensure_ascii=False,
        )
        doc.updated_at = now
        _replace_items(doc, payload.items, [line.amount_cents for line in calc.lines])
        db.commit()
        if old_image_path and old_image_path != new_image_path:
            _remove_upload_file(old_image_path)
        return _serialize_document(doc)
    except Exception:
        db.rollback()
        if saved_file is not None:
            try:
                saved_file.unlink(missing_ok=True)
            except OSError:
                pass
        raise


def delete_document(db: Session, doc_id: str) -> None:
    doc = _get_document(db, doc_id)
    image_path = doc.image_path
    db.delete(doc)
    db.commit()
    if image_path:
        _remove_upload_file(image_path)


def restore_document(db: Session, doc_id: str) -> DocumentOut:
    doc = _get_document(db, doc_id)
    if doc.archived_at is not None:
        now = utc_now_iso()
        doc.archived_at = None
        doc.status = "calculated"
        if not doc.calculated_at:
            doc.calculated_at = now
        doc.updated_at = now
        db.commit()
    return _serialize_document(doc)


def get_document_image_path(db: Session, doc_id: str) -> Path:
    doc = _get_document(db, doc_id)
    if not doc.image_path:
        raise DocumentError("该单据暂无原始图片文件", 404)
    path = _resolve_upload_path(doc.image_path)
    if path is None or not path.is_file():
        raise DocumentError("原始图片文件不存在", 404)
    return path
