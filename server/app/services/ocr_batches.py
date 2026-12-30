from __future__ import annotations

import json
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from uuid import uuid4

from sqlalchemy.orm import Session

from app.config import settings
from app.db import SessionLocal
from app.db_models import OcrEngine, utc_now_iso
from app.schemas import (
    OcrBatchCreateResponse,
    OcrBatchOut,
    OcrBatchStatus,
    OcrTableOut,
    OcrTaskBrief,
    OcrTaskOut,
    OcrTaskResultOut,
    OcrTaskStatus,
)
from app.services.ocr_providers import (
    ALLOWED_IMAGE_FORMAT_TEXT,
    ALLOWED_IMAGE_SUFFIXES,
    MAX_IMAGE_BYTES,
    EngineSnapshot,
    OcrCancelledError,
    OcrProviderError,
    OcrResult,
    build_provider,
    extract_raw_text,
    is_http_url,
)

CANCELLED_MESSAGE = "识别已被用户中断"

SUFFIX_BY_CONTENT_TYPE = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "image/bmp": ".bmp",
    "image/x-ms-bmp": ".bmp",
}


class OcrBatchError(Exception):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@dataclass
class UploadInput:
    filename: str
    content_type: str
    data: bytes


@dataclass
class TaskRecord:
    task_id: str
    batch_id: str
    filename: str
    image_path: Path
    engine: EngineSnapshot
    status: OcrTaskStatus = "queued"
    elapsed_ms: int | None = None
    result: OcrResult | None = None
    error: str | None = None
    created_at: str = field(default_factory=utc_now_iso)
    started_at: str | None = None
    finished_at: str | None = None
    started_monotonic: float | None = None
    cancel_event: threading.Event = field(default_factory=threading.Event, repr=False)
    future: Future[object] | None = field(default=None, repr=False)


@dataclass
class BatchRecord:
    batch_id: str
    engine_id: str
    task_ids: list[str]
    created_at: str = field(default_factory=utc_now_iso)


_lock = threading.RLock()
_batches: dict[str, BatchRecord] = {}
_tasks: dict[str, TaskRecord] = {}

_executor_lock = threading.Lock()
_cloud_executor: ThreadPoolExecutor | None = None
_local_executor: ThreadPoolExecutor | None = None
_cloud_semaphore: threading.BoundedSemaphore | None = None


def _ensure_executors() -> tuple[ThreadPoolExecutor, ThreadPoolExecutor, threading.BoundedSemaphore]:
    global _cloud_executor, _local_executor, _cloud_semaphore
    with _executor_lock:
        concurrency = max(1, int(settings.ocr_cloud_concurrency))
        if _cloud_semaphore is None:
            _cloud_semaphore = threading.BoundedSemaphore(concurrency)
        if _cloud_executor is None:
            _cloud_executor = ThreadPoolExecutor(
                max_workers=concurrency + 1,
                thread_name_prefix="ocr-cloud",
            )
        if _local_executor is None:
            _local_executor = ThreadPoolExecutor(
                max_workers=1,
                thread_name_prefix="ocr-local",
            )
        return _cloud_executor, _local_executor, _cloud_semaphore


def shutdown_ocr_batches() -> None:
    global _cloud_executor, _local_executor, _cloud_semaphore
    with _lock:
        for task in _tasks.values():
            if task.status in {"queued", "running"}:
                task.cancel_event.set()
    with _executor_lock:
        cloud_executor = _cloud_executor
        local_executor = _local_executor
        _cloud_executor = None
        _local_executor = None
        _cloud_semaphore = None
    if cloud_executor is not None:
        cloud_executor.shutdown(wait=False, cancel_futures=True)
    if local_executor is not None:
        local_executor.shutdown(wait=False, cancel_futures=True)


def _snapshot_engine(engine: OcrEngine) -> EngineSnapshot:
    return EngineSnapshot(
        id=engine.id,
        name=engine.name,
        provider=(engine.provider or "").strip(),
        endpoint=(engine.endpoint or "").strip(),
        model=(engine.model or "").strip(),
        api_key=(engine.api_key or "").strip(),
        timeout_sec=int(engine.timeout_sec or 60),
    )


def _display_filename(raw: str | None) -> str:
    name = Path((raw or "").replace("\\", "/")).name.strip()
    return name[:200] if name else "image"


def _resolve_suffix(filename: str, content_type: str) -> str:
    suffix = Path(filename).suffix.lower()
    if suffix in ALLOWED_IMAGE_SUFFIXES:
        return suffix
    mime = (content_type or "").split(";")[0].strip().lower()
    mapped = SUFFIX_BY_CONTENT_TYPE.get(mime)
    if mapped:
        return mapped
    raise OcrBatchError(
        f"文件「{filename}」不是支持的图片格式，请上传 {ALLOWED_IMAGE_FORMAT_TEXT} 图片",
        400,
    )


def _validate_engine_for_recognition(db: Session, engine_id: str) -> EngineSnapshot:
    key = (engine_id or "").strip()
    if not key:
        raise OcrBatchError("请指定识别引擎", 400)
    engine = db.get(OcrEngine, key)
    if engine is None:
        raise OcrBatchError("未找到指定的识别引擎", 404)
    if not engine.enabled:
        raise OcrBatchError("引擎已停用，无法用于识别", 400)
    if engine.provider == "cloud" and not is_http_url(engine.endpoint or ""):
        raise OcrBatchError("接口地址需以 http:// 或 https:// 开头", 422)
    snapshot = _snapshot_engine(engine)
    provider = build_provider(snapshot)
    if not provider.available():
        raise OcrBatchError(provider.reason() or "识别引擎不可用", 422)
    return snapshot


def create_batch(
    db: Session,
    engine_id: str,
    uploads: list[UploadInput],
) -> OcrBatchCreateResponse:
    engine = _validate_engine_for_recognition(db, engine_id)
    if not uploads:
        raise OcrBatchError("请至少上传一张图片", 400)
    max_files = max(1, int(settings.ocr_max_batch_files))
    if len(uploads) > max_files:
        raise OcrBatchError(f"单批最多上传 {max_files} 张图片", 422)

    prepared: list[tuple[str, str]] = []
    for upload in uploads:
        filename = _display_filename(upload.filename)
        if not upload.data:
            raise OcrBatchError(f"图片「{filename}」内容为空，请重新选择", 400)
        if len(upload.data) > MAX_IMAGE_BYTES:
            raise OcrBatchError(f"图片「{filename}」超过 10MB 限制", 413)
        suffix = _resolve_suffix(filename, upload.content_type)
        prepared.append((filename, suffix))

    batch_id = f"b_{uuid4().hex[:12]}"
    batch_dir = settings.ocr_tasks_path / batch_id
    try:
        batch_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise OcrBatchError("创建 OCR 任务存储目录失败，请检查数据目录权限", 500) from exc

    tasks: list[TaskRecord] = []
    created_paths: list[Path] = []
    try:
        for upload, (filename, suffix) in zip(uploads, prepared):
            task_id = f"t_{uuid4().hex[:12]}"
            image_path = batch_dir / f"{task_id}{suffix}"
            image_path.write_bytes(upload.data)
            created_paths.append(image_path)
            tasks.append(
                TaskRecord(
                    task_id=task_id,
                    batch_id=batch_id,
                    filename=filename,
                    image_path=image_path,
                    engine=engine,
                )
            )
    except OSError as exc:
        for path in created_paths:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
        try:
            batch_dir.rmdir()
        except OSError:
            pass
        raise OcrBatchError("保存任务原图失败，请检查磁盘空间与数据目录权限", 500) from exc

    batch = BatchRecord(
        batch_id=batch_id,
        engine_id=engine.id,
        task_ids=[task.task_id for task in tasks],
    )
    with _lock:
        _batches[batch_id] = batch
        for task in tasks:
            _tasks[task.task_id] = task

    for task in tasks:
        _schedule_task(task)

    return OcrBatchCreateResponse(
        batch_id=batch_id,
        tasks=[
            OcrTaskBrief(task_id=task.task_id, filename=task.filename, status="queued")
            for task in tasks
        ],
    )


def _schedule_task(task: TaskRecord) -> None:
    cloud_executor, local_executor, semaphore = _ensure_executors()
    if task.engine.provider == "cloud":
        future = cloud_executor.submit(_run_task_safely, task, semaphore)
    else:
        future = local_executor.submit(_run_task_safely, task, None)
    with _lock:
        task.future = future
        if task.status == "cancelled":
            future.cancel()


def _run_task_safely(task: TaskRecord, semaphore: threading.BoundedSemaphore | None) -> None:
    try:
        if semaphore is not None:
            acquired = False
            while not acquired:
                if task.cancel_event.is_set():
                    return
                acquired = semaphore.acquire(timeout=0.1)
            try:
                _execute_task(task)
            finally:
                semaphore.release()
        else:
            _execute_task(task)
    except Exception:
        with _lock:
            base = task.started_monotonic or time.monotonic()
            elapsed_ms = int((time.monotonic() - base) * 1000)
            error: str | None = None
            if task.status == "running":
                error = "识别任务内部异常，请稍后重试"
            elif task.status == "queued":
                error = "识别任务调度失败，请稍后重试"
            if error is not None:
                task.status = "failed"
                task.error = error
                task.elapsed_ms = elapsed_ms
                task.finished_at = utc_now_iso()
                snapshot = _task_snapshot(task)
            else:
                snapshot = None
        if snapshot is not None:
            _persist_task_result(snapshot, "failed", elapsed_ms, None, error)


def _execute_task(task: TaskRecord) -> None:
    with _lock:
        if task.status != "queued":
            return
        task.status = "running"
        task.started_at = utc_now_iso()
        task.error = None
        task.result = None
        task.elapsed_ms = None
        task.finished_at = None
        task.started_monotonic = time.monotonic()
        started = task.started_monotonic

    provider = build_provider(task.engine)
    try:
        if task.cancel_event.is_set():
            raise OcrCancelledError()
        if not provider.available():
            raise OcrProviderError(provider.reason() or "识别引擎不可用")
        result = provider.recognize(task.image_path, cancel_event=task.cancel_event)
    except OcrCancelledError:
        elapsed_ms = int((time.monotonic() - started) * 1000)
        _finish_task(task, "cancelled", elapsed_ms, None, CANCELLED_MESSAGE)
        return
    except OcrProviderError as exc:
        elapsed_ms = int((time.monotonic() - started) * 1000)
        _finish_task(task, "failed", elapsed_ms, None, exc.message)
        return
    except Exception:
        elapsed_ms = int((time.monotonic() - started) * 1000)
        _finish_task(task, "failed", elapsed_ms, None, "识别过程发生异常，请稍后重试")
        return

    elapsed_ms = result.elapsed_ms if result.elapsed_ms > 0 else int((time.monotonic() - started) * 1000)
    _finish_task(task, "done", elapsed_ms, result, None)


def _finish_task(
    task: TaskRecord,
    status: OcrTaskStatus,
    elapsed_ms: int,
    result: OcrResult | None,
    error: str | None,
) -> None:
    with _lock:
        if task.status != "running":
            return
        task.status = status
        task.elapsed_ms = elapsed_ms
        task.result = result
        task.error = error
        task.finished_at = utc_now_iso()
        snapshot = _task_snapshot(task)
    _persist_task_result(snapshot, status, elapsed_ms, result, error)


def _task_snapshot(task: TaskRecord) -> dict:
    return {
        "task_id": task.task_id,
        "batch_id": task.batch_id,
        "filename": task.filename,
        "engine_id": task.engine.id,
        "engine_name": task.engine.name,
        "provider": task.engine.provider,
        "image_path": task.image_path,
        "status": task.status,
        "elapsed_ms": task.elapsed_ms,
        "created_at": task.created_at,
        "started_at": task.started_at,
        "finished_at": task.finished_at,
    }


def _persist_task_result(
    snapshot: dict,
    status: str,
    elapsed_ms: int,
    result: OcrResult | None,
    error: str | None,
) -> None:
    payload = {
        "task_id": snapshot["task_id"],
        "batch_id": snapshot["batch_id"],
        "filename": snapshot["filename"],
        "engine_id": snapshot["engine_id"],
        "engine_name": snapshot["engine_name"],
        "provider": snapshot["provider"],
        "status": status,
        "elapsed_ms": elapsed_ms,
        "error": error,
        "created_at": snapshot["created_at"],
        "started_at": snapshot["started_at"],
        "finished_at": snapshot["finished_at"],
        "markdown": result.markdown if result is not None else "",
        "raw_text": extract_raw_text(result) if result is not None else "",
        "tables": [{"cells": table.cells} for table in result.tables] if result is not None else [],
        "raw": result.raw_payload if result is not None else None,
    }
    result_path = Path(snapshot["image_path"]).with_suffix(".json")
    try:
        result_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except OSError:
        pass


def _mark_cancelled_locked(task: TaskRecord, elapsed_ms: int) -> dict:
    task.status = "cancelled"
    task.elapsed_ms = elapsed_ms
    task.result = None
    task.error = CANCELLED_MESSAGE
    task.finished_at = utc_now_iso()
    return _task_snapshot(task)


def cancel_batch(batch_id: str) -> OcrBatchOut:
    key = (batch_id or "").strip()
    snapshots: list[dict] = []
    with _lock:
        batch = _batches.get(key)
        if batch is None:
            raise OcrBatchError("未找到指定的识别批次（服务重启后内存中的任务记录会清空）", 404)
        for task_id in batch.task_ids:
            task = _tasks.get(task_id)
            if task is None:
                continue
            if task.status in {"done", "failed"}:
                continue
            if task.status == "cancelled":
                task.cancel_event.set()
                if task.future is not None:
                    task.future.cancel()
                continue
            if task.status == "queued":
                task.cancel_event.set()
                if task.future is not None:
                    task.future.cancel()
                snapshots.append(_mark_cancelled_locked(task, 0))
                continue
            if task.status == "running":
                task.cancel_event.set()
                base = task.started_monotonic or time.monotonic()
                elapsed_ms = max(0, int((time.monotonic() - base) * 1000))
                snapshots.append(_mark_cancelled_locked(task, elapsed_ms))
    for snapshot in snapshots:
        _persist_task_result(snapshot, "cancelled", snapshot["elapsed_ms"], None, CANCELLED_MESSAGE)
    return get_batch(key)


def _serialize_task(task: TaskRecord) -> OcrTaskOut:
    result_out: OcrTaskResultOut | None = None
    if task.result is not None:
        result_out = OcrTaskResultOut(
            markdown=task.result.markdown,
            tables=[
                OcrTableOut(cells=[list(row) for row in table.cells])
                for table in task.result.tables
            ],
            raw_text=extract_raw_text(task.result),
            engine_name=task.engine.name,
        )
    return OcrTaskOut(
        task_id=task.task_id,
        filename=task.filename,
        status=task.status,
        elapsed_ms=task.elapsed_ms,
        result=result_out,
        error=task.error,
    )


def get_batch(batch_id: str) -> OcrBatchOut:
    key = (batch_id or "").strip()
    with _lock:
        batch = _batches.get(key)
        if batch is None:
            raise OcrBatchError("未找到指定的识别批次（服务重启后内存中的任务记录会清空）", 404)
        tasks = [_serialize_task(_tasks[task_id]) for task_id in batch.task_ids if task_id in _tasks]
        statuses = [task.status for task in tasks]
    total = len(tasks)
    done = sum(1 for status in statuses if status in {"done", "failed", "cancelled"})
    if total == 0:
        status: OcrBatchStatus = "done"
    elif all(item == "queued" for item in statuses):
        status = "queued"
    elif any(item in {"queued", "running"} for item in statuses):
        status = "running"
    elif any(item == "cancelled" for item in statuses):
        status = "cancelled"
    elif any(item == "failed" for item in statuses):
        status = "failed"
    else:
        status = "done"
    return OcrBatchOut(
        batch_id=batch.batch_id,
        status=status,
        done=done,
        total=total,
        tasks=tasks,
    )


def get_task_image_path(task_id: str) -> Path:
    key = (task_id or "").strip()
    with _lock:
        task = _tasks.get(key)
        if task is None:
            raise OcrBatchError("未找到指定的识别任务（服务重启后内存中的任务记录会清空）", 404)
        path = task.image_path
    if not path.is_file():
        raise OcrBatchError("任务原图文件不存在", 404)
    return path


def retry_task(task_id: str) -> OcrTaskOut:
    key = (task_id or "").strip()
    with _lock:
        task = _tasks.get(key)
        if task is None:
            raise OcrBatchError("未找到指定的识别任务（服务重启后内存中的任务记录会清空）", 404)
        if task.status not in {"failed", "cancelled"}:
            raise OcrBatchError("只有失败或已中断的识别任务可以重试", 409)
        if not task.image_path.is_file():
            raise OcrBatchError("任务原图文件不存在，无法重试", 404)
        engine_id = task.engine.id

    with SessionLocal() as db:
        snapshot = _validate_engine_for_recognition(db, engine_id)

    with _lock:
        task = _tasks.get(key)
        if task is None:
            raise OcrBatchError("未找到指定的识别任务", 404)
        if task.status not in {"failed", "cancelled"}:
            raise OcrBatchError("只有失败或已中断的识别任务可以重试", 409)
        task.engine = snapshot
        task.status = "queued"
        task.elapsed_ms = None
        task.result = None
        task.error = None
        task.started_at = None
        task.finished_at = None
        task.started_monotonic = None
        task.cancel_event = threading.Event()
        task.future = None
        response = _serialize_task(task)

    _schedule_task(task)
    return response
