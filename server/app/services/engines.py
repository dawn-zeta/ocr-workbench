from urllib.parse import urlparse
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.db_models import OcrEngine, utc_now_iso
from app.schemas import (
    EngineOut,
    EnginePayload,
    EngineProvider,
    EngineTone,
    EnginesResponse,
    LocalModelStatus,
)
from app.services.model_installer import LOCAL_MODEL_SPECS, is_model_installed
from app.services.ocr_providers import BAIDU_SUBMIT_URL


class EngineError(Exception):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code

DEFAULT_ENGINES: tuple[dict, ...] = (
    {
        "id": "local",
        "name": "PaddleOCR-VL-1.8 原生 CPU",
        "provider": "local",
        "endpoint": "",
        "model": "PaddleOCR-VL-1.8",
        "api_key": "",
        "timeout_sec": 600,
        "enabled": True,
        "builtin": True,
        "note": "原生 PaddleOCR-VL-1.8 CPU 推理，单页约 4-7 分钟、峰值内存约 8.5GB，适合离线兜底",
    },
    {
        "id": "local-q4km",
        "name": "PaddleOCR-VL-1.8 GGUF Q4_K_M",
        "provider": "local",
        "endpoint": "",
        "model": "PaddleOCR-VL-1.8-GGUF-Q4_K_M",
        "api_key": "",
        "timeout_sec": 120,
        "enabled": True,
        "builtin": True,
        "note": "GGUF Q4_K_M 量化，约 300MB，单页约 16-19 秒、峰值内存约 1.7GB，无显卡 CPU 首选",
    },
    {
        "id": "local-q8-0",
        "name": "PaddleOCR-VL-1.8 GGUF Q8_0",
        "provider": "local",
        "endpoint": "",
        "model": "PaddleOCR-VL-1.8-GGUF-Q8_0",
        "api_key": "",
        "timeout_sec": 120,
        "enabled": True,
        "builtin": True,
        "note": "GGUF Q8_0 量化，约 498MB，单页约 17-20 秒、峰值内存约 1.7GB，精度无损备选",
    },
    {
        "id": "local-rapid",
        "name": "RapidOCR PP-OCRv6 轻量 CPU",
        "provider": "local",
        "endpoint": "",
        "model": "PP-OCRv6 small ONNX",
        "api_key": "",
        "timeout_sec": 30,
        "enabled": True,
        "builtin": True,
        "note": "轻量 PP-OCRv6 small ONNX：模型约31MB（随依赖内置），单页约0.8秒、内存约160MB，适合清晰单据快速初识/批量预处理/低配兜底；仅逐行文本，无表格与版面结构，复杂表格用 PaddleOCR-VL",
    },
    {
        "id": "cloud",
        "name": "百度 PaddleOCR-VL 云端 API",
        "provider": "cloud",
        "endpoint": BAIDU_SUBMIT_URL,
        "model": "PaddleOCR-VL-1.8",
        "api_key": "",
        "timeout_sec": 120,
        "enabled": True,
        "builtin": True,
        "note": "百度智能云 PaddleOCR-VL 文档解析接口；API Key 填千帆 bce-v3/... 或「API Key:Secret Key」",
    },
)

LEGACY_LOCAL_NAME = "本地模型（演示）"
LEGACY_CLOUD_NAME = "云端 API（演示）"
LEGACY_CLOUD_NOTE = "内置云端接口占位，填写接口地址与凭据后视为已配置"
DEFAULT_ACTIVE_ENGINE_ID = "local-rapid"


def is_http_endpoint(endpoint: str) -> bool:
    value = endpoint.strip()
    if not value:
        return False
    parsed = urlparse(value)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def get_local_model_status() -> LocalModelStatus:
    path = settings.models_path
    try:
        installed_ids = [
            spec.engine_id for spec in LOCAL_MODEL_SPECS.values() if is_model_installed(spec.engine_id)
        ]
        if installed_ids:
            return LocalModelStatus(
                installed=True,
                path=str(path),
                reason=f"已安装 {len(installed_ids)}/{len(LOCAL_MODEL_SPECS)} 档内置本地模型",
            )
        if not path.is_dir():
            return LocalModelStatus(installed=False, path=str(path), reason="本地模型目录不存在")
        has_model_file = any(
            file.is_file() and file.stat().st_size > 0 for file in path.rglob("*")
        )
        if not has_model_file:
            return LocalModelStatus(
                installed=False,
                path=str(path),
                reason="本地模型目录为空，尚未下载或安装模型",
            )
        return LocalModelStatus(installed=True, path=str(path), reason="已检测到本地模型文件")
    except OSError as exc:
        return LocalModelStatus(installed=False, path=str(path), reason=f"无法读取本地模型目录：{exc}")


def _normalize_provider(provider: str) -> EngineProvider:
    if provider in {"local", "cloud", "custom"}:
        return provider  # type: ignore[return-value]
    return "custom"


def evaluate_engine_status(
    engine: OcrEngine,
    local_model_installed: bool,
) -> tuple[EngineTone, str, str]:
    if not engine.enabled:
        return "idle", "已停用", "引擎已停用，不参与当前识别选择"

    if engine.provider == "local":
        if not engine.model.strip():
            return "warn", "待完善", "本地模型必须填写模型名称"
        if not local_model_installed:
            if engine.id == "local-rapid":
                return "warn", "本地模型未安装", "尚未安装 RapidOCR 运行依赖或内置 ONNX 模型，可在引擎卡片点击「一键安装」"
            return "warn", "本地模型未安装", "尚未安装该引擎所需的本地模型文件，可在引擎卡片点击「一键安装」"
        return "ready", "已就绪", "本地模型已安装，可用于识别"

    if engine.provider == "cloud":
        if not engine.endpoint.strip():
            return "idle", "未配置", "请填写百度文档解析接口地址与 API Key"
        if not is_http_endpoint(engine.endpoint):
            return "warn", "地址有误", "接口地址需以 http:// 或 https:// 开头"
        if not engine.api_key.strip():
            return "idle", "未配置凭据", "请编辑引擎填写百度智能云 API Key（千帆 bce-v3/... 或 API Key:Secret Key）"
        return "ready", "已配置", "云端接口配置完整，可用于识别"

    if engine.provider == "custom":
        if not engine.endpoint.strip():
            return "idle", "未配置", "请填写接口地址与凭据"
        if not is_http_endpoint(engine.endpoint):
            return "warn", "地址有误", "接口地址需以 http:// 或 https:// 开头"
        return "ready", "已配置", "接口配置完整，自定义 HTTP 引擎的真实识别待接入"

    return "warn", "待完善", "未知的引擎类型"


def seed_default_engines(db: Session) -> None:
    existing = {engine.id: engine for engine in db.scalars(select(OcrEngine)).all()}

    legacy_local = existing.get("local")
    if (
        legacy_local is not None
        and legacy_local.builtin
        and legacy_local.name == LEGACY_LOCAL_NAME
        and legacy_local.model == "PaddleOCR-VL-1.8"
    ):
        preset = next(item for item in DEFAULT_ENGINES if item["id"] == "local")
        legacy_local.name = str(preset["name"])
        legacy_local.model = str(preset["model"])
        legacy_local.timeout_sec = int(preset["timeout_sec"])
        legacy_local.note = str(preset["note"])
        legacy_local.updated_at = utc_now_iso()

    legacy_cloud = existing.get("cloud")
    if (
        legacy_cloud is not None
        and legacy_cloud.builtin
        and legacy_cloud.name == LEGACY_CLOUD_NAME
    ):
        preset = next(item for item in DEFAULT_ENGINES if item["id"] == "cloud")
        legacy_cloud.name = str(preset["name"])
        if not legacy_cloud.endpoint.strip():
            legacy_cloud.endpoint = str(preset["endpoint"])
        if legacy_cloud.model.strip() in {"", "PaddleOCR-VL"}:
            legacy_cloud.model = str(preset["model"])
        if int(legacy_cloud.timeout_sec or 0) == 60:
            legacy_cloud.timeout_sec = int(preset["timeout_sec"])
        if legacy_cloud.note.strip() in {"", LEGACY_CLOUD_NOTE}:
            legacy_cloud.note = str(preset["note"])
        legacy_cloud.updated_at = utc_now_iso()

    for preset in DEFAULT_ENGINES:
        if preset["id"] not in existing:
            engine = OcrEngine(**dict(preset), is_active=False)
            db.add(engine)
            existing[engine.id] = engine

    rows = list(existing.values())
    active_rows = [engine for engine in rows if engine.is_active]
    current = active_rows[0] if len(active_rows) == 1 else None

    if current is None or not current.enabled:
        preferred = existing.get(settings.ocr_provider)
        if preferred is None or not preferred.enabled:
            preferred = existing.get(DEFAULT_ACTIVE_ENGINE_ID)
        if preferred is None or not preferred.enabled:
            preferred = next((engine for engine in rows if engine.enabled), None)
        target = preferred or (rows[0] if rows else None)
        for engine in rows:
            engine.is_active = engine is target

    db.commit()


_BUILTIN_ORDER = {
    "local": 0,
    "local-q4km": 1,
    "local-q8-0": 2,
    "local-rapid": 3,
    "cloud": 4,
}


def _sort_key(engine: OcrEngine) -> tuple[int, str, str]:
    if engine.id in _BUILTIN_ORDER:
        return (_BUILTIN_ORDER[engine.id], "", engine.id)
    return (len(_BUILTIN_ORDER), engine.created_at or "", engine.id)


def _sorted_rows(db: Session) -> list[OcrEngine]:
    return sorted(db.scalars(select(OcrEngine)).all(), key=_sort_key)


def _normalize_active_state(rows: list[OcrEngine], preferred_id: str | None = None) -> None:
    active = [row for row in rows if row.is_active and row.enabled]
    if len(active) == 1:
        return
    target = next((row for row in rows if row.id == preferred_id and row.enabled), None)
    if target is None:
        target = next(
            (row for row in rows if row.id == DEFAULT_ACTIVE_ENGINE_ID and row.enabled),
            None,
        )
    if target is None:
        target = next((row for row in rows if row.enabled), None)
    for row in rows:
        row.is_active = row is target


def _generate_engine_id(db: Session) -> str:
    while True:
        candidate = f"engine-{uuid4().hex[:12]}"
        if db.get(OcrEngine, candidate) is None:
            return candidate


def _validate_engine_payload(
    db: Session,
    payload: EnginePayload,
    exclude_id: str | None = None,
) -> dict[str, object]:
    name = payload.name.strip()
    if not name:
        raise EngineError("请填写引擎名称")
    if len(name) > 30:
        raise EngineError("引擎名称不能超过 30 个字符")

    existing = db.scalars(select(OcrEngine)).all()
    if any(
        row.id != exclude_id and row.name.strip().casefold() == name.casefold()
        for row in existing
    ):
        raise EngineError(f"已存在名为「{name}」的引擎，请更换名称")

    provider = _normalize_provider(payload.provider)
    model = payload.model.strip()
    endpoint = payload.endpoint.strip()
    timeout_sec = int(payload.timeout_sec)
    if timeout_sec < 1 or timeout_sec > 600:
        raise EngineError("超时时间需在 1 到 600 秒之间")

    if provider == "local":
        if not model:
            raise EngineError("本地模型必须填写模型名称")
        endpoint = ""
    else:
        if not endpoint:
            raise EngineError("请填写接口地址")
        if not is_http_endpoint(endpoint):
            raise EngineError("接口地址需以 http:// 或 https:// 开头")

    note = payload.note.strip()
    if len(note) > 120:
        raise EngineError("备注不能超过 120 个字符")

    return {
        "name": name,
        "provider": provider,
        "endpoint": endpoint,
        "model": model,
        "timeout_sec": timeout_sec,
        "enabled": bool(payload.enabled),
        "note": note,
    }


def create_engine(db: Session, payload: EnginePayload) -> EnginesResponse:
    data = _validate_engine_payload(db, payload)
    rows = _sorted_rows(db)
    if not data["enabled"] and not any(row.enabled for row in rows):
        raise EngineError("至少需要保留一个启用的识别引擎")

    if data["enabled"]:
        for row in rows:
            row.is_active = False

    now = utc_now_iso()
    engine = OcrEngine(
        id=_generate_engine_id(db),
        name=str(data["name"]),
        provider=str(data["provider"]),
        endpoint=str(data["endpoint"]),
        model=str(data["model"]),
        api_key=(payload.api_key or "").strip(),
        timeout_sec=int(data["timeout_sec"]),
        enabled=bool(data["enabled"]),
        builtin=False,
        is_active=bool(data["enabled"]),
        note=str(data["note"]),
        created_at=now,
        updated_at=now,
    )
    db.add(engine)
    rows.append(engine)
    _normalize_active_state(rows, preferred_id=engine.id if engine.enabled else None)
    db.commit()
    return build_engines_response(db)


def update_engine(db: Session, engine_id: str, payload: EnginePayload) -> EnginesResponse:
    engine = db.get(OcrEngine, engine_id)
    if engine is None:
        raise EngineError("未找到指定的识别引擎", 404)

    data = _validate_engine_payload(db, payload, exclude_id=engine_id)
    rows = _sorted_rows(db)
    enabled_after = sum(
        1
        for row in rows
        if (bool(data["enabled"]) if row.id == engine.id else row.enabled)
    )
    if enabled_after < 1:
        raise EngineError("至少需要保留一个启用的识别引擎")

    was_active = engine.is_active
    engine.name = str(data["name"])
    engine.provider = str(data["provider"])
    engine.endpoint = str(data["endpoint"])
    engine.model = str(data["model"])
    engine.timeout_sec = int(data["timeout_sec"])
    engine.enabled = bool(data["enabled"])
    engine.note = str(data["note"])
    if payload.api_key is not None:
        engine.api_key = payload.api_key.strip()
    engine.updated_at = utc_now_iso()
    if was_active and not engine.enabled:
        engine.is_active = False

    _normalize_active_state(rows)
    db.commit()
    return build_engines_response(db)


def delete_engine(db: Session, engine_id: str) -> EnginesResponse:
    engine = db.get(OcrEngine, engine_id)
    if engine is None:
        raise EngineError("未找到指定的识别引擎", 404)
    if engine.builtin:
        raise EngineError("内置引擎不可删除，可将其停用")

    rows = _sorted_rows(db)
    if engine.enabled and sum(1 for row in rows if row.enabled) <= 1:
        raise EngineError("至少需要保留一个启用的识别引擎")

    remaining = [row for row in rows if row.id != engine.id]
    db.delete(engine)
    _normalize_active_state(remaining)
    db.commit()
    return build_engines_response(db)


def activate_engine(db: Session, engine_id: str) -> EnginesResponse:
    engine = db.get(OcrEngine, engine_id)
    if engine is None:
        raise EngineError("未找到指定的识别引擎", 404)
    if not engine.enabled:
        raise EngineError("已停用的引擎不能设为当前引擎")

    rows = _sorted_rows(db)
    for row in rows:
        row.is_active = row.id == engine_id
    engine.updated_at = utc_now_iso()
    _normalize_active_state(rows, preferred_id=engine_id)
    db.commit()
    return build_engines_response(db)


def reset_engines(db: Session) -> EnginesResponse:
    rows = _sorted_rows(db)
    preset_ids = {preset["id"] for preset in DEFAULT_ENGINES}
    by_id = {row.id: row for row in rows}
    for row in rows:
        if row.id not in preset_ids:
            db.delete(row)

    now = utc_now_iso()
    restored: list[OcrEngine] = []
    for preset in DEFAULT_ENGINES:
        values = dict(preset)
        row = by_id.get(str(values["id"]))
        if row is None:
            row = OcrEngine(**values, is_active=False, created_at=now, updated_at=now)
            db.add(row)
        else:
            row.name = str(values["name"])
            row.provider = str(values["provider"])
            row.endpoint = str(values["endpoint"])
            row.model = str(values["model"])
            row.api_key = str(values["api_key"])
            row.timeout_sec = int(values["timeout_sec"])
            row.enabled = bool(values["enabled"])
            row.builtin = bool(values["builtin"])
            row.note = str(values["note"])
            row.updated_at = now
        row.is_active = row.id == DEFAULT_ACTIVE_ENGINE_ID
        restored.append(row)

    _normalize_active_state(restored, preferred_id=DEFAULT_ACTIVE_ENGINE_ID)
    db.commit()
    return build_engines_response(db)


def build_engines_response(db: Session) -> EnginesResponse:
    local_model = get_local_model_status()
    rows = sorted(db.scalars(select(OcrEngine)).all(), key=_sort_key)

    engines: list[EngineOut] = []
    for engine in rows:
        if engine.provider == "local" and engine.id in LOCAL_MODEL_SPECS:
            installed_for_engine = is_model_installed(engine.id)
        else:
            installed_for_engine = local_model.installed
        tone, text, hint = evaluate_engine_status(engine, installed_for_engine)
        engines.append(
            EngineOut(
                id=engine.id,
                name=engine.name,
                provider=_normalize_provider(engine.provider),
                endpoint=engine.endpoint,
                model=engine.model,
                timeout_sec=engine.timeout_sec,
                enabled=engine.enabled,
                builtin=engine.builtin,
                note=engine.note,
                has_key=bool(engine.api_key.strip()),
                status=tone,
                status_text=text,
                status_hint=hint,
            )
        )

    active = next((engine for engine in rows if engine.is_active), None)
    if active is None:
        active = next((engine for engine in rows if engine.enabled), rows[0] if rows else None)

    return EnginesResponse(
        engines=engines,
        active_engine_id=active.id if active else "",
        enabled_count=sum(1 for engine in rows if engine.enabled),
        total_count=len(rows),
        local_model=local_model,
    )
