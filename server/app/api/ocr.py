import mimetypes

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session
from starlette.datastructures import UploadFile as StarletteUploadFile

from app.db import get_db
from app.schemas import (
    OcrBatchCreateResponse,
    OcrBatchOut,
    OcrTaskOut,
)
from app.services.ocr_batches import (
    OcrBatchError,
    UploadInput,
    cancel_batch,
    create_batch,
    get_batch,
    get_task_image_path,
    retry_task,
)

router = APIRouter(tags=["OCR 识别"])


def _to_http(exc: OcrBatchError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.message)


@router.post(
    "/ocr/batches",
    response_model=OcrBatchCreateResponse,
    status_code=202,
    summary="提交 OCR 识别批次（multipart：files[] + engine）",
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "required": ["files[]", "engine"],
                        "properties": {
                            "files[]": {
                                "type": "array",
                                "items": {"type": "string", "format": "binary"},
                                "description": "待识别图片，单张不超过 10MB",
                            },
                            "engine": {
                                "type": "string",
                                "description": "识别引擎 id，需存在且已启用",
                            },
                        },
                    }
                }
            },
        }
    },
)
async def create_batch_endpoint(
    request: Request,
    db: Session = Depends(get_db),
) -> OcrBatchCreateResponse:
    content_type = (request.headers.get("content-type") or "").lower()
    if "multipart/form-data" not in content_type:
        raise HTTPException(status_code=400, detail="请求需使用 multipart/form-data 上传 files[] 与 engine")
    try:
        form = await request.form()
    except Exception as exc:
        raise HTTPException(status_code=400, detail="表单内容解析失败，请重新上传图片") from exc

    raw_engine = form.get("engine")
    engine_id = str(raw_engine).strip() if raw_engine is not None else ""
    raw_files = list(form.getlist("files[]"))
    if not raw_files:
        raw_files = list(form.getlist("files"))

    uploads: list[UploadInput] = []
    for item in raw_files:
        if isinstance(item, StarletteUploadFile):
            content = await item.read()
            uploads.append(
                UploadInput(
                    filename=item.filename or "image.png",
                    content_type=item.content_type or "",
                    data=content,
                )
            )

    try:
        return create_batch(db, engine_id, uploads)
    except OcrBatchError as exc:
        raise _to_http(exc) from exc


@router.get(
    "/ocr/batches/{batch_id}",
    response_model=OcrBatchOut,
    summary="获取 OCR 批次进度与各任务结果",
)
def get_batch_endpoint(batch_id: str) -> OcrBatchOut:
    try:
        return get_batch(batch_id)
    except OcrBatchError as exc:
        raise _to_http(exc) from exc


@router.post(
    "/ocr/batches/{batch_id}/cancel",
    response_model=OcrBatchOut,
    summary="中断 OCR 批次（取消排队与运行中的任务，保留已完成结果）",
)
def cancel_batch_endpoint(batch_id: str) -> OcrBatchOut:
    try:
        return cancel_batch(batch_id)
    except OcrBatchError as exc:
        raise _to_http(exc) from exc


@router.get("/tasks/{task_id}/image", summary="获取任务原图")
def get_task_image_endpoint(task_id: str) -> FileResponse:
    try:
        path = get_task_image_path(task_id)
    except OcrBatchError as exc:
        raise _to_http(exc) from exc
    media_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return FileResponse(path=path, media_type=media_type)


@router.post(
    "/tasks/{task_id}/retry",
    response_model=OcrTaskOut,
    status_code=202,
    summary="重新排队失败的识别任务",
)
def retry_task_endpoint(task_id: str) -> OcrTaskOut:
    try:
        return retry_task(task_id)
    except OcrBatchError as exc:
        raise _to_http(exc) from exc
