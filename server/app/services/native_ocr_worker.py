from __future__ import annotations

import json
import os
import sys
import time
import traceback
from typing import Any


def _emit(stream: Any, payload: dict[str, Any]) -> None:
    stream.write(json.dumps(payload, ensure_ascii=False, default=str) + "\n")
    stream.flush()


def _page_payload(result: Any) -> dict[str, Any]:
    raw_json: Any = None
    try:
        raw_json = getattr(result, "json", None)
        if callable(raw_json):
            raw_json = raw_json()
    except Exception:
        raw_json = None
    page_json: dict[str, Any] = {}
    if isinstance(raw_json, dict):
        try:
            page_json = json.loads(json.dumps(raw_json, ensure_ascii=False, default=str))
        except (TypeError, ValueError):
            page_json = {}

    markdown = ""
    try:
        markdown_data = getattr(result, "markdown", None)
        if callable(markdown_data):
            markdown_data = markdown_data()
    except Exception:
        markdown_data = None
    if isinstance(markdown_data, dict):
        texts = markdown_data.get("markdown_texts")
        if isinstance(texts, str):
            markdown = texts
    elif isinstance(markdown_data, str):
        markdown = markdown_data
    return {"json": page_json, "markdown": markdown}


def _build_pipeline(layout_dir: str, model_dir: str) -> Any:
    os.environ.setdefault("PADDLE_PDX_MODEL_SOURCE", "bos")
    os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
    from paddleocr import PaddleOCRVL

    return PaddleOCRVL(
        pipeline_version="v1.8",
        layout_detection_model_dir=layout_dir,
        vl_rec_model_dir=model_dir,
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_queues=False,
    )


def main() -> int:
    protocol_fd = os.dup(1)
    os.dup2(2, 1)
    protocol_out = os.fdopen(protocol_fd, "w", encoding="utf-8", buffering=1, newline="\n")

    pipeline: Any = None
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except ValueError:
            continue
        if not isinstance(request, dict):
            continue
        action = str(request.get("action") or "")
        request_id = request.get("id")
        if action == "shutdown":
            try:
                _emit(protocol_out, {"id": request_id, "ok": True})
            except OSError:
                pass
            return 0
        if action != "recognize":
            try:
                _emit(protocol_out, {"id": request_id, "ok": False, "error": f"未知请求：{action}"})
            except OSError:
                return 1
            continue

        try:
            if pipeline is None:
                pipeline = _build_pipeline(
                    str(request.get("layout_dir") or ""),
                    str(request.get("model_dir") or ""),
                )
            started = time.monotonic()
            results = list(pipeline.predict(str(request.get("image_path") or "")))
            pages = [_page_payload(result) for result in results]
            elapsed_ms = int((time.monotonic() - started) * 1000)
            _emit(
                protocol_out,
                {
                    "id": request_id,
                    "ok": True,
                    "pages": pages,
                    "elapsed_ms": elapsed_ms,
                },
            )
        except BaseException as exc:  # noqa: BLE001 - 需要把异常传回父进程
            traceback.print_exc(file=sys.stderr)
            try:
                _emit(
                    protocol_out,
                    {
                        "id": request_id,
                        "ok": False,
                        "error": f"{type(exc).__name__}: {exc}"[:300],
                    },
                )
            except OSError:
                return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
