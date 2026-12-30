from __future__ import annotations

import atexit
import base64
import gc
import html
import importlib.util
import json
import os
import queue
import re
import socket
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlparse

import requests

BAIDU_SUBMIT_URL = "https://aip.baidubce.com/rest/2.0/brain/online/v2/paddle-vl-parser/task"
MAX_IMAGE_BYTES = 10 * 1024 * 1024
ALLOWED_IMAGE_SUFFIXES = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp")
ALLOWED_IMAGE_FORMAT_TEXT = "JPG / PNG / WebP / GIF / BMP"

POLL_INTERVAL_SEC = 2.0
REQUEST_TIMEOUT_CAP_SEC = 30.0

BAIDU_ERROR_MESSAGES: dict[int, str] = {
    216200: "未提交识别文件",
    216201: "文件格式不支持",
    216202: "文件大小超出限制",
    282000: "百度文档解析服务内部错误，请稍后重试",
    282003: "请求参数缺失或不合法",
    282005: "云端调用配额已超限",
    282006: "未开通 PaddleOCR-VL 文档解析接口权限",
    282007: "识别任务不存在或已过期",
    282111: "文件数据格式错误",
    282112: "文件数据为空或损坏",
    282114: "文件内容无法解析",
    282120: "文件地址无法访问",
}


@dataclass(frozen=True)
class EngineSnapshot:
    id: str
    name: str
    provider: str
    endpoint: str
    model: str
    api_key: str
    timeout_sec: int


@dataclass
class TableData:
    cells: list[list[str]] = field(default_factory=list)


@dataclass
class OcrResult:
    provider: str
    markdown: str
    tables: list[TableData]
    elapsed_ms: int
    raw_payload: dict[str, Any] = field(default_factory=dict, repr=False)


def extract_raw_text(result: OcrResult) -> str:
    raw = result.raw_payload or {}
    if raw.get("vendor") == "rapidocr":
        texts = raw.get("texts")
        if isinstance(texts, list):
            lines = [item for item in texts if isinstance(item, str) and item.strip()]
            if lines:
                return "\n".join(lines)
    markdown = (result.markdown or "").strip()
    return markdown


class OcrProviderError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class OcrCancelledError(Exception):
    def __init__(self, message: str = "识别已被用户中断") -> None:
        super().__init__(message)
        self.message = message


class OcrProvider(Protocol):
    id: str
    name: str
    provider: str

    def available(self) -> bool: ...

    def reason(self) -> str | None: ...

    def recognize(
        self,
        image_path: Path,
        cancel_event: threading.Event | None = None,
    ) -> OcrResult: ...


def is_http_url(value: str) -> bool:
    parsed = urlparse(value.strip())
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def _check_cancelled(cancel_event: threading.Event | None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise OcrCancelledError()


def _wait_or_cancel(seconds: float, cancel_event: threading.Event | None) -> None:
    if seconds <= 0:
        return
    if cancel_event is None:
        time.sleep(seconds)
        return
    if cancel_event.wait(seconds):
        raise OcrCancelledError()


class UnavailableProvider:
    def __init__(self, engine: EngineSnapshot, reason: str) -> None:
        self.id = engine.id
        self.name = engine.name
        self.provider = engine.provider
        self._reason = reason

    def available(self) -> bool:
        return False

    def reason(self) -> str | None:
        return self._reason

    def recognize(
        self,
        image_path: Path,
        cancel_event: threading.Event | None = None,
    ) -> OcrResult:
        raise OcrProviderError(self._reason)


class _StaticHTMLTableParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[list[tuple[str, int, int]]] = []
        self._current_row: list[tuple[str, int, int]] | None = None
        self._cell_parts: list[str] | None = None
        self._rowspan = 1
        self._colspan = 1

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        name = tag.lower()
        if name == "tr":
            self._current_row = []
        elif name in {"td", "th"}:
            if self._current_row is None:
                self._current_row = []
            attr_map = {key.lower(): (value or "") for key, value in attrs}
            self._rowspan = _safe_span(attr_map.get("rowspan"), default=1)
            self._colspan = _safe_span(attr_map.get("colspan"), default=1)
            self._cell_parts = []
        elif name == "br" and self._cell_parts is not None:
            self._cell_parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        name = tag.lower()
        if name in {"td", "th"} and self._cell_parts is not None:
            text = "".join(self._cell_parts)
            if self._current_row is None:
                self._current_row = []
            self._current_row.append((text, self._rowspan, self._colspan))
            self._cell_parts = None
            self._rowspan = 1
            self._colspan = 1
        elif name == "tr" and self._current_row is not None:
            if self._current_row:
                self.rows.append(self._current_row)
            self._current_row = None

    def handle_data(self, data: str) -> None:
        if self._cell_parts is not None:
            self._cell_parts.append(data)


def _safe_span(raw: str | None, default: int = 1) -> int:
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        return default
    return max(1, min(value, 100))


def _strip_html(value: str) -> str:
    text = re.sub(r"<br\s*/?>", " ", value, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    return html.unescape(text)


def _normalize_text(value: str) -> str:
    return re.sub(r"\s+", " ", _strip_html(value)).strip()


def _cell_to_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return _normalize_text(value)
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, dict):
        for key in ("text", "content", "value", "html"):
            if key in value:
                return _cell_to_text(value[key])
        return ""
    if isinstance(value, (list, tuple)):
        parts = [_cell_to_text(item) for item in value]
        return " ".join(part for part in parts if part).strip()
    return str(value)


def _trim_table(rows: list[list[str]]) -> list[list[str]]:
    cleaned = [[_normalize_text(cell) for cell in row] for row in rows]
    cleaned = [row for row in cleaned if any(cell for cell in row)]
    if not cleaned:
        return []
    width = max(len(row) for row in cleaned)
    padded = [row + [""] * (width - len(row)) for row in cleaned]
    while width > 0 and all(not row[width - 1] for row in padded):
        width -= 1
    return [row[:width] for row in padded]


def _rows_from_cells(cells: Any) -> list[list[str]]:
    if isinstance(cells, list) and cells:
        if all(isinstance(row, (list, tuple)) for row in cells):
            return _trim_table([[_cell_to_text(cell) for cell in row] for row in cells])
        if all(isinstance(cell, dict) for cell in cells) and any(
            "row" in cell and "col" in cell for cell in cells
        ):
            grid: dict[tuple[int, int], str] = {}
            for cell in cells:
                try:
                    row_index = int(cell.get("row", 0))
                    col_index = int(cell.get("col", 0))
                except (TypeError, ValueError):
                    continue
                grid[(row_index, col_index)] = _cell_to_text(cell)
            return _trim_table(_grid_to_rows(grid))
        return _trim_table([[_cell_to_text(cell) for cell in cells]])
    if isinstance(cells, dict):
        grid = {}
        for row_key, row_value in cells.items():
            if isinstance(row_value, dict):
                try:
                    row_index = int(row_key)
                except (TypeError, ValueError):
                    continue
                for col_key, cell_value in row_value.items():
                    try:
                        col_index = int(col_key)
                    except (TypeError, ValueError):
                        continue
                    grid[(row_index, col_index)] = _cell_to_text(cell_value)
            else:
                match = re.match(r"^\s*(\d+)\s*[,，]\s*(\d+)\s*$", str(row_key))
                if match:
                    grid[(int(match.group(1)), int(match.group(2)))] = _cell_to_text(row_value)
        return _trim_table(_grid_to_rows(grid))
    return []


def _grid_to_rows(grid: dict[tuple[int, int], str]) -> list[list[str]]:
    if not grid:
        return []
    max_row = max(key[0] for key in grid)
    max_col = max(key[1] for key in grid)
    return [
        [grid.get((row, col), "") for col in range(max_col + 1)]
        for row in range(max_row + 1)
    ]


def _rows_from_html(raw_html: str) -> list[list[str]]:
    if not raw_html or "<" not in raw_html:
        return []
    parser = _StaticHTMLTableParser()
    try:
        parser.feed(raw_html)
        parser.close()
    except Exception:
        return []
    occupied: dict[tuple[int, int], str] = {}
    max_row = -1
    max_col = -1
    for row_index, cells in enumerate(parser.rows):
        col_index = 0
        for text, rowspan, colspan in cells:
            while (row_index, col_index) in occupied:
                col_index += 1
            clean = _normalize_text(text)
            for dr in range(rowspan):
                for dc in range(colspan):
                    occupied[(row_index + dr, col_index + dc)] = clean if dr == 0 and dc == 0 else ""
                    max_row = max(max_row, row_index + dr)
                    max_col = max(max_col, col_index + dc)
            col_index += colspan
    if max_row < 0 or max_col < 0:
        return []
    rows = [
        [occupied.get((row, col), "") for col in range(max_col + 1)]
        for row in range(max_row + 1)
    ]
    return _trim_table(rows)


def _split_pipe_row(line: str) -> list[str]:
    text = line.strip()
    if text.startswith("|"):
        text = text[1:]
    if text.endswith("|"):
        text = text[:-1]
    cells: list[str] = []
    current: list[str] = []
    escaped = False
    for char in text:
        if escaped:
            current.append(char)
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == "|":
            cells.append(_normalize_text("".join(current)))
            current = []
        else:
            current.append(char)
    cells.append(_normalize_text("".join(current)))
    return cells


def _rows_from_markdown_table(text: str) -> list[list[str]]:
    if not text:
        return []
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    pipe_lines = [line for line in lines if line.startswith("|")]
    if not pipe_lines:
        return []
    rows: list[list[str]] = []
    for line in pipe_lines:
        cells = _split_pipe_row(line)
        if not cells:
            continue
        if all(re.fullmatch(r":?-{2,}:?", cell.replace(" ", "")) for cell in cells if cell):
            continue
        rows.append(cells)
    return _trim_table(rows)


def extract_markdown_tables(markdown: str) -> list[TableData]:
    tables: list[TableData] = []
    current: list[str] = []
    for line in markdown.splitlines():
        if line.strip().startswith("|"):
            current.append(line)
            continue
        if current:
            rows = _rows_from_markdown_table("\n".join(current))
            if rows:
                tables.append(TableData(cells=rows))
            current = []
    if current:
        rows = _rows_from_markdown_table("\n".join(current))
        if rows:
            tables.append(TableData(cells=rows))
    return tables


def extract_parse_tables(parse_data: Any) -> list[TableData]:
    tables: list[TableData] = []
    if not isinstance(parse_data, dict):
        return tables
    for page in parse_data.get("pages") or []:
        if not isinstance(page, dict):
            continue
        for table in page.get("tables") or []:
            if not isinstance(table, dict):
                continue
            rows = (
                _rows_from_cells(table.get("cells"))
                or _rows_from_cells(table.get("matrix"))
                or _rows_from_html(str(table.get("table_html") or ""))
                or _rows_from_markdown_table(str(table.get("markdown") or ""))
            )
            if rows:
                tables.append(TableData(cells=rows))
    return tables


def _markdown_from_parse_result(parse_data: Any) -> str:
    if not isinstance(parse_data, dict):
        return ""
    chunks: list[str] = []
    for page in parse_data.get("pages") or []:
        if not isinstance(page, dict):
            continue
        page_text = page.get("text")
        if isinstance(page_text, str) and page_text.strip():
            chunks.append(page_text.strip())
            continue
        for layout in page.get("layouts") or []:
            if not isinstance(layout, dict):
                continue
            text = layout.get("text") or layout.get("content")
            if isinstance(text, str) and text.strip():
                chunks.append(text.strip())
        for table in page.get("tables") or []:
            if not isinstance(table, dict):
                continue
            table_md = table.get("markdown")
            if isinstance(table_md, str) and table_md.strip():
                chunks.append(table_md.strip())
    return "\n\n".join(chunks)


def _format_task_error(task_error: Any) -> str:
    if isinstance(task_error, dict):
        code = task_error.get("error_code") or task_error.get("code")
        message = task_error.get("error_msg") or task_error.get("message")
        known = BAIDU_ERROR_MESSAGES.get(_to_int(code))
        if known:
            return _append_error_code(known, _to_int(code), str(message or ""))
        if message:
            return str(message)
        if code is not None:
            return f"百度文档解析任务失败（错误码 {code}）"
    if isinstance(task_error, str) and task_error.strip():
        return task_error.strip()
    return "百度文档解析任务失败"


def _to_int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _append_error_code(message: str, code: int, raw_message: str) -> str:
    if not code:
        return raw_message.strip() or message
    detail = f"（错误码 {code}"
    if raw_message.strip() and raw_message.strip() != message:
        detail += f"：{raw_message.strip()[:120]}"
    detail += "）"
    return f"{message}{detail}"


def _raise_on_baidu_error(payload: dict[str, Any], action: str) -> None:
    code = _to_int(payload.get("error_code"))
    if code == 0:
        return
    raw_message = str(payload.get("error_msg") or "").strip()
    known = BAIDU_ERROR_MESSAGES.get(code)
    if known:
        raise OcrProviderError(_append_error_code(known, code, raw_message))
    if raw_message:
        raise OcrProviderError(f"{action}失败：{raw_message}（错误码 {code}）")
    raise OcrProviderError(f"{action}失败（错误码 {code}）")


class _TokenCache:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._tokens: dict[tuple[str, str], tuple[str, float]] = {}

    def get(
        self,
        token_url: str,
        ak: str,
        sk: str,
        timeout: float,
        cancel_event: threading.Event | None = None,
    ) -> str:
        _check_cancelled(cancel_event)
        now = time.time()
        cache_key = (token_url, f"{ak}\0{sk}")
        with self._lock:
            _check_cancelled(cancel_event)
            cached = self._tokens.get(cache_key)
            if cached and cached[1] > now:
                return cached[0]
            token, expires_in = self._fetch(token_url, ak, sk, timeout, cancel_event)
            self._tokens[cache_key] = (token, now + max(60, expires_in - 60))
            return token

    def _fetch(
        self,
        token_url: str,
        ak: str,
        sk: str,
        timeout: float,
        cancel_event: threading.Event | None = None,
    ) -> tuple[str, int]:
        _check_cancelled(cancel_event)
        try:
            response = requests.post(
                token_url,
                params={
                    "grant_type": "client_credentials",
                    "client_id": ak,
                    "client_secret": sk,
                },
                timeout=max(1.0, timeout),
            )
        except requests.Timeout as exc:
            raise OcrProviderError("获取百度智能云访问令牌超时") from exc
        except requests.RequestException as exc:
            raise OcrProviderError(f"无法连接百度智能云鉴权接口：{_short_error(exc)}") from exc
        _check_cancelled(cancel_event)
        if response.status_code >= 400:
            raise OcrProviderError(f"获取百度智能云访问令牌失败（HTTP {response.status_code}）")
        try:
            payload = response.json()
        except ValueError as exc:
            raise OcrProviderError("获取百度智能云访问令牌返回内容异常") from exc
        if not isinstance(payload, dict):
            raise OcrProviderError("获取百度智能云访问令牌返回内容异常")
        token = str(payload.get("access_token") or "").strip()
        if not token:
            description = str(
                payload.get("error_description") or payload.get("error") or "未返回 access_token"
            ).strip()
            raise OcrProviderError(f"获取百度智能云访问令牌失败：{description[:120]}")
        return token, _to_int(payload.get("expires_in")) or 3600


_TOKEN_CACHE = _TokenCache()


def _short_error(exc: Exception) -> str:
    text = str(exc).strip() or exc.__class__.__name__
    return text[:160]


class CloudPaddleVlProvider:
    def __init__(self, engine: EngineSnapshot) -> None:
        self.id = engine.id
        self.name = engine.name
        self.provider = "cloud"
        self.endpoint = engine.endpoint.strip()
        self.model = engine.model.strip()
        self.api_key = engine.api_key.strip()
        self.timeout_sec = max(1, int(engine.timeout_sec))

    def available(self) -> bool:
        return self.reason() is None

    def reason(self) -> str | None:
        if not self.endpoint:
            return "未配置百度文档解析接口地址，请在引擎设置中填写"
        if not is_http_url(self.endpoint):
            return "接口地址需以 http:// 或 https:// 开头"
        if not self.api_key:
            return "未配置百度智能云 API Key，请在引擎设置中填写凭据"
        return None

    def recognize(
        self,
        image_path: Path,
        cancel_event: threading.Event | None = None,
    ) -> OcrResult:
        _check_cancelled(cancel_event)
        reason = self.reason()
        if reason:
            raise OcrProviderError(reason)

        started = time.monotonic()
        deadline = started + self.timeout_sec

        suffix = image_path.suffix.lower()
        if suffix not in ALLOWED_IMAGE_SUFFIXES:
            raise OcrProviderError(
                f"图片格式不支持（{suffix or '未知后缀'}），请上传 {ALLOWED_IMAGE_FORMAT_TEXT} 图片"
            )
        try:
            content = image_path.read_bytes()
        except OSError as exc:
            raise OcrProviderError("读取任务原图失败，请重新提交识别") from exc
        if not content:
            raise OcrProviderError("图片文件为空，请重新提交识别")
        if len(content) > MAX_IMAGE_BYTES:
            raise OcrProviderError("图片超过 10MB，无法提交百度文档解析")

        auth_params, auth_headers = self._build_auth(deadline, cancel_event)
        form_data = {
            "file_data": base64.b64encode(content).decode("ascii"),
            "file_name": image_path.name,
        }
        submit_payload = self._request_json(
            "POST",
            self.endpoint,
            deadline=deadline,
            params=auth_params,
            headers=auth_headers,
            data=form_data,
            action="提交百度文档解析任务",
            max_attempts=2,
            cancel_event=cancel_event,
        )
        _raise_on_baidu_error(submit_payload, "提交百度文档解析任务")
        submit_result = submit_payload.get("result")
        task_id = ""
        if isinstance(submit_result, dict):
            task_id = str(submit_result.get("task_id") or "").strip()
        if not task_id:
            raise OcrProviderError("百度文档解析提交成功但未返回任务编号")

        query_url = f"{self.endpoint.rstrip('/')}/query"
        query_payload: dict[str, Any] = {}
        result_data: dict[str, Any] = {}
        while True:
            _check_cancelled(cancel_event)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise OcrProviderError(
                    f"百度文档解析超时（{self.timeout_sec} 秒），请稍后重试或在引擎设置中调大超时时间"
                )
            _wait_or_cancel(min(POLL_INTERVAL_SEC, max(0.0, remaining)), cancel_event)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise OcrProviderError(
                    f"百度文档解析超时（{self.timeout_sec} 秒），请稍后重试或在引擎设置中调大超时时间"
                )
            query_payload = self._request_json(
                "POST",
                query_url,
                deadline=deadline,
                params=auth_params,
                headers=auth_headers,
                data={"task_id": task_id},
                action="查询百度文档解析结果",
                max_attempts=3,
                cancel_event=cancel_event,
            )
            _raise_on_baidu_error(query_payload, "查询百度文档解析结果")
            result_data = query_payload.get("result")
            if not isinstance(result_data, dict):
                raise OcrProviderError("百度文档解析查询返回缺少 result")
            status = str(result_data.get("status") or "").strip().lower()
            if status in {"pending", "queued", "running"}:
                continue
            if status == "failed":
                raise OcrProviderError(_format_task_error(result_data.get("task_error")))
            if status == "success":
                break
            raise OcrProviderError(f"百度文档解析返回未知任务状态：{status or '空'}")

        markdown_url = str(result_data.get("markdown_url") or "").strip()
        parse_result_url = str(result_data.get("parse_result_url") or "").strip()
        if not markdown_url and not parse_result_url:
            raise OcrProviderError("百度文档解析成功但未返回 markdown_url 或 parse_result_url")

        markdown = ""
        parse_data: Any = None
        parse_warning = ""
        if markdown_url:
            if is_http_url(markdown_url):
                try:
                    markdown = self._download_text(markdown_url, deadline, cancel_event)
                except OcrCancelledError:
                    raise
                except OcrProviderError as exc:
                    parse_warning = f"下载 Markdown 失败：{exc.message}"
            else:
                parse_warning = "markdown_url 不是有效的 http(s) 地址"
        if parse_result_url:
            if is_http_url(parse_result_url):
                try:
                    parse_data = self._download_json(parse_result_url, deadline, cancel_event)
                except OcrCancelledError:
                    raise
                except OcrProviderError as exc:
                    parse_warning = (parse_warning + "；" if parse_warning else "") + f"下载解析结果失败：{exc.message}"
            else:
                parse_warning = (parse_warning + "；" if parse_warning else "") + "parse_result_url 不是有效的 http(s) 地址"

        _check_cancelled(cancel_event)
        tables = extract_parse_tables(parse_data)
        if not markdown and parse_data is not None:
            markdown = _markdown_from_parse_result(parse_data)
        if not tables and markdown:
            tables = extract_markdown_tables(markdown)
        if not markdown and not tables:
            if parse_warning:
                raise OcrProviderError(f"百度文档解析结果获取失败：{parse_warning}")
            raise OcrProviderError("百度文档解析成功但结果内容为空")

        elapsed_ms = int((time.monotonic() - started) * 1000)
        raw_payload = {
            "provider": "cloud",
            "vendor": "baidu_paddle_vl",
            "model": self.model,
            "task_id": task_id,
            "markdown_url": markdown_url,
            "parse_result_url": parse_result_url,
            "markdown": markdown,
            "tables": [{"cells": table.cells} for table in tables],
            "parse_result": parse_data,
            "submit_response": submit_payload,
            "query_response": query_payload,
        }
        if parse_warning:
            raw_payload["warning"] = parse_warning
        return OcrResult(
            provider="cloud",
            markdown=markdown,
            tables=tables,
            elapsed_ms=elapsed_ms,
            raw_payload=raw_payload,
        )

    def _build_auth(
        self,
        deadline: float,
        cancel_event: threading.Event | None = None,
    ) -> tuple[dict[str, str], dict[str, str]]:
        _check_cancelled(cancel_event)
        key = self.api_key.strip()
        if ":" in key:
            ak, sk = key.split(":", 1)
            ak = ak.strip()
            sk = sk.strip()
            if ak and sk:
                parsed = urlparse(self.endpoint)
                base = f"{parsed.scheme}://{parsed.netloc}"
                token_url = f"{base}/oauth/2.0/token"
                timeout = min(REQUEST_TIMEOUT_CAP_SEC, max(1.0, deadline - time.monotonic()))
                token = _TOKEN_CACHE.get(token_url, ak, sk, timeout, cancel_event)
                _check_cancelled(cancel_event)
                return {"access_token": token}, {}
        return {}, {"Authorization": f"Bearer {key}"}

    def _remaining_timeout(
        self,
        deadline: float,
        cancel_event: threading.Event | None = None,
    ) -> float:
        _check_cancelled(cancel_event)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise OcrProviderError(
                f"百度文档解析超时（{self.timeout_sec} 秒），请稍后重试或在引擎设置中调大超时时间"
            )
        return max(1.0, min(REQUEST_TIMEOUT_CAP_SEC, remaining))

    def _request_json(
        self,
        method: str,
        url: str,
        *,
        deadline: float,
        params: dict[str, str] | None,
        headers: dict[str, str] | None,
        data: dict[str, Any] | None,
        action: str,
        max_attempts: int,
        cancel_event: threading.Event | None = None,
    ) -> dict[str, Any]:
        last_error = ""
        attempts = max(1, max_attempts)
        for attempt in range(attempts):
            _check_cancelled(cancel_event)
            timeout = self._remaining_timeout(deadline, cancel_event)
            try:
                response = requests.request(
                    method,
                    url,
                    params=params,
                    headers=headers,
                    data=data,
                    timeout=timeout,
                )
            except requests.Timeout as exc:
                last_error = f"{action}超时"
                if attempt + 1 < attempts and deadline - time.monotonic() > 1.0:
                    _wait_or_cancel(0.6 * (attempt + 1), cancel_event)
                    continue
                raise OcrProviderError(last_error) from exc
            except requests.RequestException as exc:
                last_error = f"{action}失败：{_short_error(exc)}"
                if attempt + 1 < attempts and deadline - time.monotonic() > 1.0:
                    _wait_or_cancel(0.6 * (attempt + 1), cancel_event)
                    continue
                raise OcrProviderError(last_error) from exc

            _check_cancelled(cancel_event)
            if response.status_code in {429, 500, 502, 503, 504} and attempt + 1 < attempts:
                _wait_or_cancel(0.8 * (attempt + 1), cancel_event)
                continue
            if response.status_code >= 400:
                detail = _response_error_detail(response)
                suffix = f"：{detail}" if detail else ""
                raise OcrProviderError(f"{action}失败（HTTP {response.status_code}{suffix}）")
            try:
                payload = response.json()
            except ValueError as exc:
                raise OcrProviderError(f"{action}返回内容不是有效 JSON") from exc
            if not isinstance(payload, dict):
                raise OcrProviderError(f"{action}返回内容格式异常")
            return payload
        raise OcrProviderError(last_error or f"{action}失败")

    def _download_text(
        self,
        url: str,
        deadline: float,
        cancel_event: threading.Event | None = None,
    ) -> str:
        content = self._download_bytes(url, deadline, action="下载 Markdown 结果", cancel_event=cancel_event)
        try:
            return content.decode("utf-8-sig")
        except UnicodeDecodeError:
            try:
                return content.decode("gb18030")
            except UnicodeDecodeError:
                return content.decode("utf-8", errors="replace")

    def _download_json(
        self,
        url: str,
        deadline: float,
        cancel_event: threading.Event | None = None,
    ) -> Any:
        content = self._download_bytes(url, deadline, action="下载解析结果 JSON", cancel_event=cancel_event)
        try:
            return json.loads(content.decode("utf-8-sig"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise OcrProviderError("解析结果 JSON 内容无效") from exc

    def _download_bytes(
        self,
        url: str,
        deadline: float,
        *,
        action: str,
        cancel_event: threading.Event | None = None,
    ) -> bytes:
        attempts = 2
        last_error = ""
        for attempt in range(attempts):
            _check_cancelled(cancel_event)
            timeout = self._remaining_timeout(deadline, cancel_event)
            try:
                response = requests.get(url, timeout=timeout)
            except requests.Timeout as exc:
                last_error = f"{action}超时"
                if attempt + 1 < attempts and deadline - time.monotonic() > 1.0:
                    _wait_or_cancel(0.5, cancel_event)
                    continue
                raise OcrProviderError(last_error) from exc
            except requests.RequestException as exc:
                last_error = f"{action}失败：{_short_error(exc)}"
                if attempt + 1 < attempts and deadline - time.monotonic() > 1.0:
                    _wait_or_cancel(0.5, cancel_event)
                    continue
                raise OcrProviderError(last_error) from exc
            _check_cancelled(cancel_event)
            if response.status_code in {429, 500, 502, 503, 504} and attempt + 1 < attempts:
                _wait_or_cancel(0.6, cancel_event)
                continue
            if response.status_code >= 400:
                raise OcrProviderError(f"{action}失败（HTTP {response.status_code}）")
            if len(response.content) > 50 * 1024 * 1024:
                raise OcrProviderError(f"{action}内容过大")
            return response.content
        raise OcrProviderError(last_error or f"{action}失败")


def _response_error_detail(response: requests.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        return ""
    if isinstance(payload, dict):
        message = payload.get("error_msg") or payload.get("message")
        if isinstance(message, str) and message.strip():
            return message.strip()[:120]
    return ""


PADDLE_VL_ALIAS = "PaddleOCR-VL-1.8-0.9B"
PADDLE_VL_MODEL_DIR = "PaddleOCR-VL-1.8"
PADDLE_LAYOUT_MODEL_DIR = "PP-DocLayoutV4"
GGUF_MMPROJ_FILE = "PaddleOCR-VL-1.8-GGUF-mmproj.gguf"
GGUF_ENGINES: dict[str, tuple[str, str]] = {
    "local-q4km": ("Q4_K_M", "PaddleOCR-VL-1.8-GGUF-Q4_K_M.gguf"),
    "local-q8-0": ("Q8_0", "PaddleOCR-VL-1.8-GGUF-Q8_0.gguf"),
}
PADDLE_LOCAL_ENGINE_IDS = ("local", *GGUF_ENGINES.keys())
RAPIDOCR_LOCAL_ENGINE_ID = "local-rapid"
LLAMA_SERVER_START_TIMEOUT_SEC = 90.0

_RAPIDOCR_LOCK = threading.RLock()
_RAPIDOCR_INSTANCE: Any = None

_PADDLE_RUN_LOCK = threading.Lock()
_PADDLE_STATE_LOCK = threading.Lock()
_PADDLE_PIPELINE: Any = None
_PADDLE_ENGINE_ID = ""
_LLAMA_PROCESS: subprocess.Popen[bytes] | None = None
_LLAMA_LOG_HANDLE: Any = None
_LLAMA_PORT = 0
_NATIVE_WORKER_PROCESS: subprocess.Popen[str] | None = None
_NATIVE_WORKER_LOG_HANDLE: Any = None
_NATIVE_WORKER_RESPONSES: queue.Queue[tuple[str, Any]] | None = None
_NATIVE_REQUEST_SEQ = 0


def _module_available(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def _local_image_error(image_path: Path) -> str | None:
    suffix = image_path.suffix.lower()
    if suffix not in ALLOWED_IMAGE_SUFFIXES:
        return f"图片格式不支持（{suffix or '未知后缀'}），请上传 {ALLOWED_IMAGE_FORMAT_TEXT} 图片"
    try:
        size = image_path.stat().st_size
    except OSError:
        return "读取任务原图失败，请重新提交识别"
    if size <= 0:
        return "图片文件为空，请重新提交识别"
    if size > MAX_IMAGE_BYTES:
        return "图片超过 10MB，无法进行本地识别"
    return None


def _get_rapidocr_engine() -> Any:
    global _RAPIDOCR_INSTANCE
    if _RAPIDOCR_INSTANCE is None:
        from rapidocr import RapidOCR

        _RAPIDOCR_INSTANCE = RapidOCR()
    return _RAPIDOCR_INSTANCE


@dataclass
class _TextBox:
    text: str
    score: float
    points: list[list[float]]
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2

    @property
    def cy(self) -> float:
        return (self.y0 + self.y1) / 2

    @property
    def width(self) -> float:
        return max(1.0, self.x1 - self.x0)

    @property
    def height(self) -> float:
        return max(1.0, self.y1 - self.y0)


def _text_boxes_from_rapidocr(result: Any) -> list[_TextBox]:
    txts = getattr(result, "txts", None) or []
    scores = getattr(result, "scores", None) or []
    raw_boxes = getattr(result, "boxes", None)
    if raw_boxes is None:
        return []
    try:
        boxes_list = raw_boxes.tolist() if hasattr(raw_boxes, "tolist") else list(raw_boxes)
    except Exception:
        return []
    boxes: list[_TextBox] = []
    for index, raw_text in enumerate(txts):
        text = str(raw_text or "").strip()
        if not text or index >= len(boxes_list):
            continue
        raw_points = boxes_list[index]
        try:
            points = [[float(point[0]), float(point[1])] for point in raw_points]
        except (TypeError, ValueError, IndexError):
            continue
        if not points:
            continue
        xs = [point[0] for point in points]
        ys = [point[1] for point in points]
        try:
            score = float(scores[index])
        except (TypeError, ValueError, IndexError):
            score = 0.0
        boxes.append(
            _TextBox(
                text=text,
                score=score,
                points=points,
                x0=min(xs),
                y0=min(ys),
                x1=max(xs),
                y1=max(ys),
            )
        )
    return boxes


def _group_text_lines(boxes: list[_TextBox]) -> list[list[_TextBox]]:
    ordered = sorted(boxes, key=lambda box: (box.cy, box.x0))
    lines: list[list[_TextBox]] = []
    centers: list[float] = []
    heights: list[float] = []
    for box in ordered:
        placed = False
        for index in range(len(lines) - 1, max(-1, len(lines) - 3), -1):
            tolerance = 0.5 * max(box.height, heights[index])
            if abs(box.cy - centers[index]) <= tolerance:
                lines[index].append(box)
                count = len(lines[index])
                centers[index] += (box.cy - centers[index]) / count
                heights[index] = max(heights[index], box.height)
                placed = True
                break
        if not placed:
            lines.append([box])
            centers.append(box.cy)
            heights.append(box.height)
    grouped = sorted(zip(centers, lines), key=lambda item: item[0])
    result: list[list[_TextBox]] = []
    for _, line in grouped:
        line.sort(key=lambda box: box.x0)
        result.append(line)
    return result


def _compact_text(value: str) -> str:
    return re.sub(r"\s+", "", value or "")


def _looks_numeric_cell(value: str) -> bool:
    compact = _compact_text(value)
    return bool(compact and re.fullmatch(r"[-+]?[¥￥$]?\d[\d,]*(?:\.\d+)?%?", compact))


def _header_field(value: str) -> str | None:
    cell = _compact_text(value)
    if not cell:
        return None
    if "备注" in cell:
        return "remark"
    if "税率" in cell or "征收率" in cell:
        return "taxRate"
    if "税额" in cell and "价税合计" not in cell:
        return None
    if "单价" in cell:
        return "unitPrice"
    if "数量" in cell:
        return "qty"
    if re.fullmatch(r"(?:计量)?单位", cell) or (
        "单位" in cell and "单价" not in cell and "名称" not in cell
    ):
        return "unit"
    if re.search(r"品名|名称|全名|货物|服务名称|商品名称|项目名称", cell):
        return "name"
    if re.search(r"规格|型号", cell):
        return "spec"
    if "价税合计" in cell or "金额" in cell:
        return "amount"
    if cell in {"小计", "合计"}:
        return "amount"
    if cell in {"商品", "项目"}:
        return "name"
    return None


def _detect_header_line(line: list[_TextBox]) -> list[_TextBox] | None:
    if len(line) < 2:
        return None
    fields: list[tuple[str, _TextBox]] = []
    for box in line:
        cell = _compact_text(box.text)
        if len(cell) > 24:
            continue
        field = _header_field(cell)
        if field:
            fields.append((field, box))
    field_names = {field for field, _ in fields}
    if "name" not in field_names:
        return None
    if not field_names.intersection({"amount", "unitPrice", "qty"}):
        return None
    for field, box in fields:
        if field in {"qty", "unitPrice", "amount", "taxRate"} and _looks_numeric_cell(box.text):
            return None
    return line


_SUMMARY_ROW_LABEL_RE = re.compile(
    r"^(?:合计|总计|小计|价税合计|金额合计|税额合计|合计金额|总金额|应付金额|实付金额|支付金额|应收金额|税额)"
)


def _summary_label_index(line: list[_TextBox]) -> int | None:
    for index, box in enumerate(line):
        compact = _compact_text(box.text)
        if "价税合计" in compact or _SUMMARY_ROW_LABEL_RE.match(compact):
            return index
    return None


def _join_line_text(line: list[_TextBox]) -> str:
    segments: list[list[_TextBox]] = []
    for box in line:
        is_label = bool(re.search(r"[:：]", box.text))
        if segments:
            current = segments[-1]
            previous = current[-1]
            gap = box.x0 - previous.x1
            previous_is_label = previous.text.strip().endswith((":", "："))
            large_gap = gap > max(60.0, max(previous.height, box.height) * 3.0)
            if not previous_is_label and (large_gap or (is_label and gap > max(20.0, box.height * 1.2))):
                segments.append([box])
                continue
            current.append(box)
        else:
            segments.append([box])

    parts: list[str] = []
    for segment in segments:
        segment_parts: list[str] = []
        for box in segment:
            text = box.text.strip()
            if not text:
                continue
            if segment_parts and (segment_parts[-1].endswith("：") or segment_parts[-1].endswith(":")):
                segment_parts[-1] = segment_parts[-1] + text
            else:
                segment_parts.append(text)
        joined = " ".join(segment_parts).strip()
        if joined:
            parts.append(joined)
    return "\n".join(parts).strip()


def _row_cells_from_line(line: list[_TextBox], column_centers: list[float]) -> list[str]:
    cells = [""] * len(column_centers)
    if not column_centers:
        return cells
    for box in line:
        nearest = min(range(len(column_centers)), key=lambda i: abs(box.cx - column_centers[i]))
        cells[nearest] = f"{cells[nearest]} {box.text.strip()}".strip()
    return cells


def _markdown_table_from_rows(rows: list[list[str]]) -> str:
    if not rows:
        return ""
    width = max(len(row) for row in rows)
    normalized = [
        [cell.replace("|", "\\|").replace("\n", " ").strip() for cell in row]
        + [""] * (width - len(row))
        for row in rows
    ]
    lines = [
        "| " + " | ".join(normalized[0]) + " |",
        "| " + " | ".join(["---"] * width) + " |",
    ]
    lines.extend("| " + " | ".join(row) + " |" for row in normalized[1:])
    return "\n".join(lines)


def _reconstruct_rapidocr(boxes: list[_TextBox]) -> tuple[str, list[TableData]]:
    lines = _group_text_lines(boxes)
    tables: list[TableData] = []
    summary_rows: list[list[str]] = []
    chunks: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        header = _detect_header_line(line)
        if header is not None:
            column_centers = [box.cx for box in header]
            header_height = max(box.height for box in header)
            rows = [[box.text.strip() for box in header]]
            previous_cy = sum(box.cy for box in header) / len(header)
            index += 1
            while index < len(lines):
                current = lines[index]
                if _detect_header_line(current) is not None:
                    break
                if _summary_label_index(current) is not None:
                    break
                current_cy = sum(box.cy for box in current) / len(current)
                if current_cy - previous_cy > max(header_height * 4.5, 120.0):
                    break
                if len(current) == 1 and len(_compact_text(current[0].text)) > 12:
                    break
                cells = _row_cells_from_line(current, column_centers)
                if not any(cell.strip() for cell in cells):
                    break
                rows.append(cells)
                previous_cy = current_cy
                index += 1
            trimmed = _trim_table(rows)
            if trimmed:
                tables.append(TableData(cells=trimmed))
                chunks.append(_markdown_table_from_rows(rows))
            continue

        summary_index = _summary_label_index(line)
        if summary_index is not None:
            text = _join_line_text(line)
            if text:
                chunks.append(text)
            if len(line) >= 2:
                summary_cells = [box.text.strip() for box in line[summary_index:] if box.text.strip()]
                if len(summary_cells) >= 2:
                    summary_rows.append(summary_cells)
            index += 1
            continue

        text = _join_line_text(line)
        if text:
            chunks.append(text)
        index += 1

    if summary_rows:
        tables.append(TableData(cells=_trim_table(summary_rows)))
    markdown = "\n\n".join(chunk for chunk in chunks if chunk.strip())
    return markdown, tables


class LocalRapidOcrProvider:
    def __init__(self, engine: EngineSnapshot) -> None:
        self.id = engine.id
        self.name = engine.name
        self.provider = "local"
        self.model = engine.model.strip() or "PP-OCRv6"
        self.timeout_sec = max(1, int(engine.timeout_sec))

    def available(self) -> bool:
        return self.reason() is None

    def reason(self) -> str | None:
        from app.services.model_installer import is_rapidocr_installed

        if not is_rapidocr_installed():
            return f"本地引擎「{self.name}」缺少 RapidOCR 运行依赖或内置模型，请在引擎设置中点击「一键安装」"
        return None

    def recognize(
        self,
        image_path: Path,
        cancel_event: threading.Event | None = None,
    ) -> OcrResult:
        _check_cancelled(cancel_event)
        reason = self.reason()
        if reason:
            raise OcrProviderError(reason)
        image_error = _local_image_error(image_path)
        if image_error:
            raise OcrProviderError(image_error)

        started = time.monotonic()
        try:
            with _RAPIDOCR_LOCK:
                _check_cancelled(cancel_event)
                engine = _get_rapidocr_engine()
                _check_cancelled(cancel_event)
                result = engine(str(image_path))
        except OcrCancelledError:
            raise
        except OcrProviderError:
            raise
        except Exception as exc:
            raise OcrProviderError(
                f"本地引擎「{self.name}」识别失败：{_short_error(exc)}"
            ) from exc
        _check_cancelled(cancel_event)

        elapsed_sec = time.monotonic() - started
        if elapsed_sec > self.timeout_sec:
            raise OcrProviderError(
                f"本地引擎「{self.name}」识别超时（{self.timeout_sec} 秒），请压缩图片或在引擎设置中调大超时时间"
            )

        boxes = _text_boxes_from_rapidocr(result)
        if not boxes:
            raise OcrProviderError("本地引擎未识别到文字，请更换更清晰的图片后重试")
        markdown, tables = _reconstruct_rapidocr(boxes)
        elapsed_ms = int((time.monotonic() - started) * 1000)
        try:
            engine_elapse = float(getattr(result, "elapse", 0.0) or 0.0)
        except (TypeError, ValueError):
            engine_elapse = 0.0
        raw_payload = {
            "provider": "local",
            "vendor": "rapidocr",
            "engine_id": self.id,
            "model": self.model,
            "elapse": engine_elapse,
            "texts": [box.text for box in boxes],
            "scores": [box.score for box in boxes],
            "boxes": [box.points for box in boxes],
            "markdown": markdown,
            "tables": [{"cells": table.cells} for table in tables],
        }
        return OcrResult(
            provider="local",
            markdown=markdown,
            tables=tables,
            elapsed_ms=elapsed_ms,
            raw_payload=raw_payload,
        )


def _extract_html_tables(markdown: str) -> list[TableData]:
    tables: list[TableData] = []
    if not markdown:
        return tables
    for match in re.finditer(r"<table\b[^>]*>.*?</table>", markdown, flags=re.IGNORECASE | re.DOTALL):
        rows = _rows_from_html(match.group(0))
        if rows:
            tables.append(TableData(cells=rows))
    return tables


def _paddle_page_json(result: Any) -> dict[str, Any]:
    try:
        data = result.json
    except Exception:
        return {}
    if not isinstance(data, dict):
        return {}
    try:
        return json.loads(json.dumps(data, ensure_ascii=False, default=str))
    except (TypeError, ValueError):
        return {}


def _paddle_page_payload(page_json: dict[str, Any]) -> dict[str, Any]:
    nested = page_json.get("res")
    return nested if isinstance(nested, dict) else page_json


def _paddle_markdown_text(result: Any, page_json: dict[str, Any]) -> str:
    markdown_data: Any = None
    try:
        markdown_data = getattr(result, "markdown", None)
    except Exception:
        markdown_data = None
    if isinstance(markdown_data, dict):
        texts = markdown_data.get("markdown_texts")
        if isinstance(texts, str) and texts.strip():
            return texts
    elif isinstance(markdown_data, str) and markdown_data.strip():
        return markdown_data
    blocks = _paddle_page_payload(page_json).get("parsing_res_list") or []
    chunks: list[str] = []
    for block in blocks:
        if not isinstance(block, dict):
            continue
        content = block.get("block_content")
        if isinstance(content, str) and content.strip():
            chunks.append(content.strip())
    return "\n\n".join(chunks)


def _paddle_tables_from_blocks(page_json: dict[str, Any]) -> list[TableData]:
    tables: list[TableData] = []
    blocks = _paddle_page_payload(page_json).get("parsing_res_list") or []
    for block in blocks:
        if not isinstance(block, dict):
            continue
        content = str(block.get("block_content") or "")
        if block.get("block_label") != "table" and "<table" not in content.lower():
            continue
        rows = _rows_from_html(content) or _rows_from_markdown_table(content)
        if rows:
            tables.append(TableData(cells=rows))
    return tables


def _parse_paddle_results(results: list[Any]) -> tuple[str, list[TableData], list[dict[str, Any]]]:
    markdown_parts: list[str] = []
    tables: list[TableData] = []
    pages: list[dict[str, Any]] = []
    for result in results:
        page_json = _paddle_page_json(result)
        if page_json:
            pages.append(page_json)
        page_markdown = _paddle_markdown_text(result, page_json)
        if page_markdown.strip():
            markdown_parts.append(page_markdown.strip())
        page_tables = _extract_html_tables(page_markdown)
        if not page_tables:
            page_tables = extract_markdown_tables(page_markdown)
        if not page_tables:
            page_tables = _paddle_tables_from_blocks(page_json)
        tables.extend(page_tables)
    return "\n\n".join(part for part in markdown_parts if part), tables, pages


def _paddle_markdown_from_blocks(page_json: dict[str, Any]) -> str:
    blocks = _paddle_page_payload(page_json).get("parsing_res_list") or []
    chunks: list[str] = []
    for block in blocks:
        if not isinstance(block, dict):
            continue
        content = block.get("block_content")
        if isinstance(content, str) and content.strip():
            chunks.append(content.strip())
    return "\n\n".join(chunks)


def _parse_paddle_pages(pages: list[Any]) -> tuple[str, list[TableData], list[dict[str, Any]]]:
    markdown_parts: list[str] = []
    tables: list[TableData] = []
    parsed_pages: list[dict[str, Any]] = []
    for page in pages:
        if not isinstance(page, dict):
            continue
        page_json = page.get("json")
        if not isinstance(page_json, dict):
            page_json = {}
        if page_json:
            parsed_pages.append(page_json)
        page_markdown = str(page.get("markdown") or "").strip()
        if not page_markdown:
            page_markdown = _paddle_markdown_from_blocks(page_json)
        if page_markdown:
            markdown_parts.append(page_markdown)
        page_tables = _extract_html_tables(page_markdown)
        if not page_tables:
            page_tables = extract_markdown_tables(page_markdown)
        if not page_tables:
            page_tables = _paddle_tables_from_blocks(page_json)
        tables.extend(page_tables)
    return "\n\n".join(part for part in markdown_parts if part), tables, parsed_pages


def _kill_process_tree(proc: Any) -> None:
    if os.name != "nt":
        return
    try:
        subprocess.run(
            ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception:
        pass


def _stop_process(proc: Any, log_handle: Any, timeout: float) -> None:
    if proc is not None:
        try:
            if proc.stdin is not None:
                proc.stdin.close()
        except Exception:
            pass
        if proc.poll() is None:
            if os.name == "nt":
                _kill_process_tree(proc)
            if proc.poll() is None:
                try:
                    proc.terminate()
                    proc.wait(timeout=timeout)
                except Exception:
                    try:
                        proc.kill()
                        proc.wait(timeout=timeout)
                    except Exception:
                        pass
        for stream in (getattr(proc, "stdout", None), getattr(proc, "stderr", None)):
            if stream is not None:
                try:
                    stream.close()
                except Exception:
                    pass
    if log_handle is not None:
        try:
            log_handle.close()
        except Exception:
            pass


def _stop_llama_process(proc: subprocess.Popen[bytes] | None, log_handle: Any) -> None:
    _stop_process(proc, log_handle, timeout=5)


def _stop_native_worker_process(proc: subprocess.Popen[str] | None, log_handle: Any) -> None:
    _stop_process(proc, log_handle, timeout=3)


def _clear_paddle_state() -> None:
    global _PADDLE_PIPELINE, _PADDLE_ENGINE_ID, _LLAMA_PROCESS, _LLAMA_LOG_HANDLE, _LLAMA_PORT
    global _NATIVE_WORKER_PROCESS, _NATIVE_WORKER_LOG_HANDLE, _NATIVE_WORKER_RESPONSES
    with _PADDLE_STATE_LOCK:
        proc = _LLAMA_PROCESS
        log_handle = _LLAMA_LOG_HANDLE
        _LLAMA_PROCESS = None
        _LLAMA_LOG_HANDLE = None
        _LLAMA_PORT = 0
        _PADDLE_PIPELINE = None
        _PADDLE_ENGINE_ID = ""
        native_proc = _NATIVE_WORKER_PROCESS
        native_log = _NATIVE_WORKER_LOG_HANDLE
        _NATIVE_WORKER_PROCESS = None
        _NATIVE_WORKER_LOG_HANDLE = None
        _NATIVE_WORKER_RESPONSES = None
    _stop_llama_process(proc, log_handle)
    _stop_native_worker_process(native_proc, native_log)


def _reset_paddle_unlocked() -> None:
    _clear_paddle_state()
    gc.collect()


def shutdown_local_providers() -> None:
    _clear_paddle_state()


atexit.register(shutdown_local_providers)


def _start_native_worker() -> tuple[subprocess.Popen[str], queue.Queue[tuple[str, Any]]]:
    global _NATIVE_WORKER_PROCESS, _NATIVE_WORKER_LOG_HANDLE, _NATIVE_WORKER_RESPONSES
    from app.config import settings

    worker_script = Path(__file__).resolve().with_name("native_ocr_worker.py")
    if not worker_script.is_file():
        raise OcrProviderError("缺少本地原生推理子进程脚本，请重新安装服务端")
    log_path = settings.data_path / "native_worker.log"
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_handle = log_path.open("wb")
    except OSError as exc:
        raise OcrProviderError(
            f"无法创建本地原生推理子进程日志文件：{_short_error(exc)}"
        ) from exc

    command = [sys.executable, "-u", str(worker_script)]
    kwargs: dict[str, Any] = {
        "cwd": str(Path(__file__).resolve().parents[2]),
        "stdin": subprocess.PIPE,
        "stdout": subprocess.PIPE,
        "stderr": log_handle,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "bufsize": 1,
    }
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    else:
        kwargs["start_new_session"] = True
    try:
        proc = subprocess.Popen(command, **kwargs)
    except Exception as exc:
        try:
            log_handle.close()
        except Exception:
            pass
        raise OcrProviderError(
            f"无法启动本地原生推理子进程：{_short_error(exc)}"
        ) from exc

    responses: queue.Queue[tuple[str, Any]] = queue.Queue()

    def read_worker_output() -> None:
        stream = proc.stdout
        if stream is None:
            responses.put(("eof", None))
            return
        try:
            for raw_line in stream:
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    message = json.loads(line)
                except ValueError:
                    continue
                responses.put(("line", message))
            responses.put(("eof", None))
        except Exception as exc:
            responses.put(("error", exc))

    threading.Thread(
        target=read_worker_output,
        name="ocr-native-reader",
        daemon=True,
    ).start()
    with _PADDLE_STATE_LOCK:
        _NATIVE_WORKER_PROCESS = proc
        _NATIVE_WORKER_LOG_HANDLE = log_handle
        _NATIVE_WORKER_RESPONSES = responses
    return proc, responses


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _read_log_tail(path: Path, limit: int = 400) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""
    return re.sub(r"\s+", " ", text)[-limit:]


def _wait_for_llama_health(
    port: int,
    proc: subprocess.Popen[bytes],
    log_path: Path,
    timeout_sec: float = LLAMA_SERVER_START_TIMEOUT_SEC,
    cancel_event: threading.Event | None = None,
) -> None:
    deadline = time.monotonic() + timeout_sec
    health_url = f"http://127.0.0.1:{port}/health"
    while time.monotonic() < deadline:
        _check_cancelled(cancel_event)
        exit_code = proc.poll()
        if exit_code is not None:
            detail = _read_log_tail(log_path)
            suffix = f"：{detail}" if detail else ""
            raise OcrProviderError(f"GGUF 推理服务启动失败（退出码 {exit_code}{suffix}）")
        try:
            response = requests.get(health_url, timeout=2)
            if response.status_code == 200:
                return
        except requests.RequestException:
            pass
        if cancel_event is None:
            time.sleep(0.25)
        elif cancel_event.wait(0.25):
            raise OcrCancelledError()
    raise OcrProviderError(
        f"GGUF 推理服务启动超时（{int(timeout_sec)} 秒），请检查模型文件是否完整或内存是否充足"
    )


def _start_llama_server(
    server_exe: Path,
    model_path: Path,
    mmproj_path: Path,
    cancel_event: threading.Event | None = None,
) -> int:
    global _LLAMA_PROCESS, _LLAMA_LOG_HANDLE, _LLAMA_PORT
    from app.config import settings

    _check_cancelled(cancel_event)
    port = _find_free_port()
    log_path = settings.data_path / "llama_server.log"
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_handle = log_path.open("w", encoding="utf-8", errors="replace")
    except OSError as exc:
        raise OcrProviderError(f"无法创建 GGUF 推理服务日志文件：{_short_error(exc)}") from exc

    threads = max(2, min(8, os.cpu_count() or 4))
    command = [
        str(server_exe),
        "--model",
        str(model_path),
        "--mmproj",
        str(mmproj_path),
        "--alias",
        PADDLE_VL_ALIAS,
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--ctx-size",
        "16384",
        "--parallel",
        "1",
        "--threads",
        str(threads),
    ]
    try:
        proc = subprocess.Popen(
            command,
            cwd=str(server_exe.parent),
            stdin=subprocess.DEVNULL,
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception as exc:
        try:
            log_handle.close()
        except Exception:
            pass
        raise OcrProviderError(f"无法启动 GGUF 推理服务：{_short_error(exc)}") from exc

    with _PADDLE_STATE_LOCK:
        _LLAMA_PROCESS = proc
        _LLAMA_LOG_HANDLE = log_handle
        _LLAMA_PORT = port
    try:
        _wait_for_llama_health(port, proc, log_path, cancel_event=cancel_event)
    except Exception:
        _clear_paddle_state()
        raise
    return port


class LocalPaddleVlProvider:
    def __init__(self, engine: EngineSnapshot) -> None:
        self.id = engine.id
        self.name = engine.name
        self.provider = "local"
        self.model = engine.model.strip() or PADDLE_VL_MODEL_DIR
        self.timeout_sec = max(1, int(engine.timeout_sec))
        self.mode = "native" if engine.id == "local" else "gguf"
        if self.mode == "gguf":
            self.quant_type, self.quant_filename = GGUF_ENGINES[engine.id]
        else:
            self.quant_type = ""
            self.quant_filename = ""

    def available(self) -> bool:
        return self.reason() is None

    def reason(self) -> str | None:
        if self.id == "local":
            if not (_module_available("paddleocr") and _module_available("paddle")):
                return "未安装 PaddleOCR 运行依赖，请在 server 目录执行 uv sync 后重启服务"
            if not (_module_available("tokenizers") and _module_available("ftfy")):
                return "PaddleOCR 原生推理依赖不完整，请在 server 目录执行 uv sync 后重启服务"
        else:
            if not (_module_available("paddleocr") and _module_available("paddle")):
                return "未安装 PaddleOCR 运行依赖，请在 server 目录执行 uv sync 后重启服务"
            if not _module_available("openai"):
                return "PaddleX GGUF 后端依赖不完整，请在 server 目录执行 uv sync 后重启服务"
            from app.services.model_installer import find_llama_server

            if find_llama_server() is None:
                return (
                    f"本地引擎「{self.name}」缺少 llama-server 推理组件，"
                    "请在引擎设置中点击「一键安装」"
                )

        from app.services.model_installer import is_model_installed

        if not is_model_installed(self.id):
            return (
                f"本地模型「{self.name}」尚未安装或文件不完整，请在引擎设置中点击「一键安装」"
            )
        return None

    def _model_paths(self) -> tuple[Path, Path, Path]:
        from app.config import settings

        models_root = settings.models_path
        layout_dir = models_root / "official_models" / PADDLE_LAYOUT_MODEL_DIR
        native_dir = models_root / "official_models" / PADDLE_VL_MODEL_DIR
        if self.mode == "gguf":
            model_path = models_root / "gguf" / self.quant_filename
            mmproj_path = models_root / "gguf" / GGUF_MMPROJ_FILE
        else:
            model_path = native_dir
            mmproj_path = native_dir
        return layout_dir, model_path, mmproj_path

    def _load_pipeline_unlocked(
        self,
        cancel_event: threading.Event | None = None,
    ) -> Any:
        global _PADDLE_PIPELINE, _PADDLE_ENGINE_ID
        _check_cancelled(cancel_event)
        with _PADDLE_STATE_LOCK:
            cached_pipeline = _PADDLE_PIPELINE
            cached_engine_id = _PADDLE_ENGINE_ID
            llama_proc = _LLAMA_PROCESS
        if cached_pipeline is not None and cached_engine_id == self.id:
            if llama_proc is not None and llama_proc.poll() is None:
                return cached_pipeline

        _reset_paddle_unlocked()
        _check_cancelled(cancel_event)
        os.environ.setdefault("PADDLE_PDX_MODEL_SOURCE", "bos")
        os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
        layout_dir, model_path, mmproj_path = self._model_paths()

        server_url = ""
        if self.mode == "gguf":
            from app.services.model_installer import find_llama_server

            server_exe = find_llama_server()
            if server_exe is None:
                raise OcrProviderError(
                    f"本地引擎「{self.name}」缺少 llama-server 推理组件，"
                    "请在引擎设置中点击「一键安装」"
                )
            port = _start_llama_server(
                server_exe,
                model_path,
                mmproj_path,
                cancel_event=cancel_event,
            )
            server_url = f"http://127.0.0.1:{port}/v1"

        _check_cancelled(cancel_event)
        try:
            from paddleocr import PaddleOCRVL

            if self.mode == "native":
                pipeline = PaddleOCRVL(
                    pipeline_version="v1.8",
                    layout_detection_model_dir=str(layout_dir),
                    vl_rec_model_dir=str(model_path),
                    use_doc_orientation_classify=False,
                    use_doc_unwarping=False,
                    use_queues=False,
                )
            else:
                pipeline = PaddleOCRVL(
                    pipeline_version="v1.8",
                    layout_detection_model_dir=str(layout_dir),
                    vl_rec_backend="llama-cpp-server",
                    vl_rec_server_url=server_url,
                    vl_rec_api_model_name=PADDLE_VL_ALIAS,
                    vl_rec_max_concurrency=1,
                    use_doc_orientation_classify=False,
                    use_doc_unwarping=False,
                    use_queues=False,
                )
        except OcrCancelledError:
            _clear_paddle_state()
            raise
        except Exception as exc:
            if self.mode == "gguf":
                _clear_paddle_state()
            raise OcrProviderError(
                f"本地引擎「{self.name}」推理组件初始化失败：{_short_error(exc)}"
            ) from exc

        if cancel_event is not None and cancel_event.is_set():
            _clear_paddle_state()
            raise OcrCancelledError()
        with _PADDLE_STATE_LOCK:
            _PADDLE_PIPELINE = pipeline
            _PADDLE_ENGINE_ID = self.id
        return pipeline

    def _predict_gguf_unlocked(
        self,
        pipeline: Any,
        image_path: Path,
        deadline: float,
        cancel_event: threading.Event | None = None,
    ) -> list[Any]:
        result_queue: queue.Queue[tuple[str, Any]] = queue.Queue(maxsize=1)

        def run_predict() -> None:
            try:
                result_queue.put(("ok", list(pipeline.predict(str(image_path)))))
            except BaseException as exc:  # noqa: BLE001 - 需要把异常传回主线程
                result_queue.put(("error", exc))

        worker = threading.Thread(
            target=run_predict,
            name="ocr-local-predict",
            daemon=True,
        )
        worker.start()
        while True:
            if cancel_event is not None and cancel_event.is_set():
                _reset_paddle_unlocked()
                raise OcrCancelledError()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                _reset_paddle_unlocked()
                raise OcrProviderError(
                    f"本地引擎「{self.name}」识别超时（{self.timeout_sec} 秒），"
                    "已终止本次推理，请重试、压缩图片或在引擎设置中调大超时时间"
                )
            try:
                status, payload = result_queue.get(timeout=min(0.1, max(0.001, remaining)))
                break
            except queue.Empty:
                continue
        if cancel_event is not None and cancel_event.is_set():
            _reset_paddle_unlocked()
            raise OcrCancelledError()
        if status == "error":
            if isinstance(payload, BaseException):
                raise payload
            raise RuntimeError(str(payload))
        return payload

    def _ensure_native_worker_unlocked(
        self,
    ) -> tuple[subprocess.Popen[str], queue.Queue[tuple[str, Any]]]:
        with _PADDLE_STATE_LOCK:
            proc = _NATIVE_WORKER_PROCESS
            responses = _NATIVE_WORKER_RESPONSES
        if proc is not None and proc.poll() is None and responses is not None:
            return proc, responses
        _reset_paddle_unlocked()
        return _start_native_worker()

    def _predict_native_unlocked(
        self,
        image_path: Path,
        deadline: float,
        cancel_event: threading.Event | None = None,
    ) -> list[Any]:
        global _NATIVE_REQUEST_SEQ
        _check_cancelled(cancel_event)
        proc, responses = self._ensure_native_worker_unlocked()
        layout_dir, model_path, _ = self._model_paths()
        with _PADDLE_STATE_LOCK:
            _NATIVE_REQUEST_SEQ += 1
            request_id = _NATIVE_REQUEST_SEQ
        request = {
            "id": request_id,
            "action": "recognize",
            "image_path": str(image_path),
            "layout_dir": str(layout_dir),
            "model_dir": str(model_path),
        }
        try:
            if proc.stdin is None:
                raise OSError("推理子进程输入管道不可用")
            proc.stdin.write(json.dumps(request, ensure_ascii=True) + "\n")
            proc.stdin.flush()
        except Exception as exc:
            _reset_paddle_unlocked()
            raise OcrProviderError(
                f"本地引擎「{self.name}」原生推理子进程通信失败：{_short_error(exc)}"
            ) from exc

        while True:
            if cancel_event is not None and cancel_event.is_set():
                _reset_paddle_unlocked()
                raise OcrCancelledError()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                _reset_paddle_unlocked()
                raise OcrProviderError(
                    f"本地引擎「{self.name}」识别超时（{self.timeout_sec} 秒），"
                    "已终止本次推理，请重试、压缩图片或在引擎设置中调大超时时间"
                )
            try:
                kind, payload = responses.get(timeout=min(0.1, max(0.001, remaining)))
            except queue.Empty:
                continue
            if kind == "line":
                if not isinstance(payload, dict) or payload.get("id") != request_id:
                    continue
                if cancel_event is not None and cancel_event.is_set():
                    _reset_paddle_unlocked()
                    raise OcrCancelledError()
                if not payload.get("ok"):
                    detail = str(payload.get("error") or "未知异常").strip()[:300]
                    _reset_paddle_unlocked()
                    raise OcrProviderError(
                        f"本地引擎「{self.name}」识别失败：{detail}"
                    )
                pages = payload.get("pages")
                return pages if isinstance(pages, list) else []
            exit_code = proc.poll()
            _reset_paddle_unlocked()
            raise OcrProviderError(
                f"本地引擎「{self.name}」原生推理子进程意外退出（退出码 {exit_code}），请重试"
            )

    def recognize(
        self,
        image_path: Path,
        cancel_event: threading.Event | None = None,
    ) -> OcrResult:
        _check_cancelled(cancel_event)
        reason = self.reason()
        if reason:
            raise OcrProviderError(reason)
        image_error = _local_image_error(image_path)
        if image_error:
            raise OcrProviderError(image_error)

        started = time.monotonic()
        deadline = started + self.timeout_sec
        with _PADDLE_RUN_LOCK:
            _check_cancelled(cancel_event)
            if self.mode == "native":
                pages_payload = self._predict_native_unlocked(image_path, deadline, cancel_event)
                markdown, tables, pages = _parse_paddle_pages(pages_payload)
            else:
                pipeline = self._load_pipeline_unlocked(cancel_event)
                _check_cancelled(cancel_event)
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise OcrProviderError(
                        f"本地引擎「{self.name}」识别超时（{self.timeout_sec} 秒），"
                        "请压缩图片或在引擎设置中调大超时时间"
                    )
                try:
                    results = self._predict_gguf_unlocked(
                        pipeline,
                        image_path,
                        deadline,
                        cancel_event,
                    )
                except OcrCancelledError:
                    raise
                except OcrProviderError:
                    raise
                except Exception as exc:
                    with _PADDLE_STATE_LOCK:
                        llama_proc = _LLAMA_PROCESS
                    if llama_proc is None or llama_proc.poll() is not None:
                        _reset_paddle_unlocked()
                    raise OcrProviderError(
                        f"本地引擎「{self.name}」识别失败：{_short_error(exc)}"
                    ) from exc
                if cancel_event is not None and cancel_event.is_set():
                    _reset_paddle_unlocked()
                    raise OcrCancelledError()
                markdown, tables, pages = _parse_paddle_results(results)

            if cancel_event is not None and cancel_event.is_set():
                _reset_paddle_unlocked()
                raise OcrCancelledError()
            if not markdown.strip() and not tables:
                raise OcrProviderError("本地引擎识别完成但未返回有效内容")

            elapsed_ms = int((time.monotonic() - started) * 1000)
            raw_payload = {
                "provider": "local",
                "vendor": "paddleocr_vl",
                "engine_id": self.id,
                "model": self.model,
                "mode": self.mode,
                "backend": "native" if self.mode == "native" else "llama-cpp-server",
                "quant_type": self.quant_type or None,
                "markdown": markdown,
                "tables": [{"cells": table.cells} for table in tables],
                "pages": pages,
            }
            return OcrResult(
                provider="local",
                markdown=markdown,
                tables=tables,
                elapsed_ms=elapsed_ms,
                raw_payload=raw_payload,
            )


def build_provider(engine: EngineSnapshot) -> OcrProvider:
    if engine.provider == "cloud":
        return CloudPaddleVlProvider(engine)
    if engine.provider == "local":
        if engine.id == RAPIDOCR_LOCAL_ENGINE_ID:
            return LocalRapidOcrProvider(engine)
        if engine.id in PADDLE_LOCAL_ENGINE_IDS:
            return LocalPaddleVlProvider(engine)
        return UnavailableProvider(
            engine,
            f"本地引擎「{engine.name}」暂不支持，请在引擎设置中选择内置本地引擎",
        )
    return UnavailableProvider(
        engine,
        f"自定义 HTTP 引擎「{engine.name}」的真实识别尚未接入，请先使用百度云端 API 引擎",
    )
