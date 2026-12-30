from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.db import get_db
from app.schemas import DocumentListResponse, DocumentOut, DocumentPayload
from app.services.documents import (
    DocumentError,
    build_documents_response,
    create_document,
    delete_document,
    get_document_image_path,
    restore_document,
    update_document,
)

router = APIRouter(prefix="/documents", tags=["单据台账"])


def _to_http(exc: DocumentError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.message)


@router.get("", response_model=DocumentListResponse, summary="单据列表（含明细与核算结果）")
def list_documents(db: Session = Depends(get_db)) -> DocumentListResponse:
    return build_documents_response(db)


@router.post(
    "",
    response_model=DocumentOut,
    status_code=201,
    summary="新增单据（支持上传原图 base64）",
)
def create_document_endpoint(
    payload: DocumentPayload,
    db: Session = Depends(get_db),
) -> DocumentOut:
    try:
        return create_document(db, payload)
    except DocumentError as exc:
        raise _to_http(exc) from exc


@router.put("/{doc_id}", response_model=DocumentOut, summary="更新单据（整单保存）")
def update_document_endpoint(
    doc_id: str,
    payload: DocumentPayload,
    db: Session = Depends(get_db),
) -> DocumentOut:
    try:
        return update_document(db, doc_id, payload)
    except DocumentError as exc:
        raise _to_http(exc) from exc


@router.delete("/{doc_id}", status_code=204, summary="删除单据及其原图")
def delete_document_endpoint(doc_id: str, db: Session = Depends(get_db)) -> Response:
    try:
        delete_document(db, doc_id)
    except DocumentError as exc:
        raise _to_http(exc) from exc
    return Response(status_code=204)


@router.post("/{doc_id}/restore", response_model=DocumentOut, summary="恢复已归档单据为在册")
def restore_document_endpoint(doc_id: str, db: Session = Depends(get_db)) -> DocumentOut:
    try:
        return restore_document(db, doc_id)
    except DocumentError as exc:
        raise _to_http(exc) from exc


@router.get("/{doc_id}/image", summary="读取单据原图")
def get_document_image_endpoint(doc_id: str, db: Session = Depends(get_db)) -> FileResponse:
    try:
        path = get_document_image_path(db, doc_id)
    except DocumentError as exc:
        raise _to_http(exc) from exc
    return FileResponse(path=path)
