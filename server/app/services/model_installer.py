from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from app.config import settings
from app.db_models import utc_now_iso
from app.schemas import LocalModelState, LocalModelsResponse

MODELSCOPE_MANIFEST_URL = (
    "https://www.modelscope.cn/api/v1/models/{repo}/repo/files"
    "?Revision=master&Recursive=True"
)
MODELSCOPE_RESOLVE_URL = "https://www.modelscope.cn/models/{repo}/resolve/master/{path}"
NATIVE_MAIN_REPO = "PaddlePaddle/PaddleOCR-VL-1.8"
NATIVE_LAYOUT_REPO = "PaddlePaddle/PP-DocLayoutV4"
GGUF_REPO = "PaddlePaddle/PaddleOCR-VL-1.8-GGUF"
LLAMA_RELEASE = "b13810"
LLAMA_TOOL_ZIP_NAME = "llama-b13810-bin-win-cpu-x64.zip"
LLAMA_TOOL_ZIP_SIZE = 27_823_194
LLAMA_TOOL_ZIP_SHA256 = "569042e4175c4c478a426aed1d6493c658fe41ae4217b60791125d998faa8e88"
LLAMA_TOOL_URLS = (
    "https://gh-proxy.com/https://github.com/ggml-org/llama.cpp/releases/download/"
    f"{LLAMA_RELEASE}/{LLAMA_TOOL_ZIP_NAME}",
    "https://github.com/ggml-org/llama.cpp/releases/download/"
    f"{LLAMA_RELEASE}/{LLAMA_TOOL_ZIP_NAME}",
)
LLAMA_RELEASE_API_URL = f"https://api.github.com/repos/ggml-org/llama.cpp/releases/tags/{LLAMA_RELEASE}"
USER_AGENT = "Mozilla/5.0 (compatible; OCRWorkbench/0.1)"

RAPIDOCR_ENGINE_ID = "local-rapid"
RAPIDOCR_VERSION = "3.10.1"
ONNXRUNTIME_VERSION = "1.32.0"
RAPIDOCR_PACKAGES = (f"rapidocr=={RAPIDOCR_VERSION}", f"onnxruntime=={ONNXRUNTIME_VERSION}")
RAPIDOCR_INDEX_URLS = (
    "https://pypi.tuna.tsinghua.edu.cn/simple",
    "https://pypi.org/simple",
)
RAPIDOCR_MODEL_FILES: tuple[tuple[str, int], ...] = (
    ("PP-OCRv6_det_small.onnx", 9_929_594),
    ("PP-OCRv6_rec_small.onnx", 21_234_383),
    ("ch_ppocr_mobile_v2.0_cls_mobile.onnx", 585_532),
)
RAPIDOCR_REQUIRED_BYTES = sum(size for _, size in RAPIDOCR_MODEL_FILES)


class ModelInstallError(Exception):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True)
class TargetFile:
    rel_path: str
    size: int
    cache_rel_path: str = ""
    remote_repo: str = ""
    remote_path: str = ""
    sha256: str = ""
    exact_size: bool = False


def _native_file(name: str, size: int, exact: bool = False) -> TargetFile:
    return TargetFile(
        rel_path=f"official_models/PaddleOCR-VL-1.8/{name}",
        size=size,
        cache_rel_path=f"models/official_models/PaddleOCR-VL-1.8/{name}",
        remote_repo=NATIVE_MAIN_REPO,
        remote_path=name,
        exact_size=exact,
    )


def _layout_file(name: str, size: int, exact: bool = False) -> TargetFile:
    return TargetFile(
        rel_path=f"official_models/PP-DocLayoutV4/{name}",
        size=size,
        cache_rel_path=f"models/official_models/PP-DocLayoutV4/{name}",
        remote_repo=NATIVE_LAYOUT_REPO,
        remote_path=name,
        exact_size=exact,
    )


LAYOUT_FILES: tuple[TargetFile, ...] = (
    _layout_file("inference.json", 1_277_796),
    _layout_file("inference.pdiparams", 135_557_882, True),
    _layout_file("inference.yml", 1_482),
)

NATIVE_FILES: tuple[TargetFile, ...] = (
    *LAYOUT_FILES,
    _native_file("added_tokens.json", 25_435),
    _native_file("chat_template.jinja", 1_474),
    _native_file("config.json", 2_059),
    _native_file("configuration_paddleocr_vl.py", 8_104),
    _native_file("generation_config.json", 133),
    _native_file("image_processing_paddleocr_vl.py", 25_032),
    _native_file("inference.yml", 43),
    _native_file("model.safetensors", 1_917_255_968, True),
    _native_file("modeling_paddleocr_vl.py", 103_889),
    _native_file("preprocessor_config.json", 641),
    _native_file("processing_paddleocr_vl.py", 12_253),
    _native_file("processor_config.json", 137),
    _native_file("special_tokens_map.json", 1_152),
    _native_file("tokenizer.json", 11_189_060),
    _native_file("tokenizer.model", 1_614_363),
    _native_file("tokenizer_config.json", 186_948),
)

MMPROJ_FILE = TargetFile(
    rel_path="gguf/PaddleOCR-VL-1.8-GGUF-mmproj.gguf",
    size=881_770_560,
    cache_rel_path="quant_models/official_bf16/PaddleOCR-VL-1.8-GGUF-mmproj.gguf",
    remote_repo=GGUF_REPO,
    remote_path="PaddleOCR-VL-1.8-GGUF-mmproj.gguf",
    sha256="7562bdda11508e21e988791409a01b2e65a7e7dd97d8ecd5baec475ec76ab567",
    exact_size=True,
)
BASE_GGUF_FILE = TargetFile(
    rel_path="gguf/PaddleOCR-VL-1.8-GGUF.gguf",
    size=935_768_736,
    cache_rel_path="quant_models/official_bf16/PaddleOCR-VL-1.8-GGUF.gguf",
    remote_repo=GGUF_REPO,
    remote_path="PaddleOCR-VL-1.8-GGUF.gguf",
    sha256="01583c92c074f87c87b6b79f40097848fdc79c752eb312dd77dfed4af61414ac",
    exact_size=True,
)
Q4_GGUF_FILE = TargetFile(
    rel_path="gguf/PaddleOCR-VL-1.8-GGUF-Q4_K_M.gguf",
    size=300_221_984,
    cache_rel_path="quant_models/quantized/PaddleOCR-VL-1.8-GGUF-Q4_K_M.gguf",
    exact_size=True,
)
Q8_GGUF_FILE = TargetFile(
    rel_path="gguf/PaddleOCR-VL-1.8-GGUF-Q8_0.gguf",
    size=498_318_880,
    cache_rel_path="quant_models/quantized/PaddleOCR-VL-1.8-GGUF-Q8_0.gguf",
    exact_size=True,
)


@dataclass(frozen=True)
class EngineModelSpec:
    engine_id: str
    name: str
    required_files: tuple[TargetFile, ...] = ()
    quant_type: str = ""
    bundled_rapidocr: bool = False
    requires_llama_server: bool = False
    size_bytes: int = 0

    @property
    def required_bytes(self) -> int:
        if self.size_bytes:
            return self.size_bytes
        return sum(item.size for item in self.required_files)


LOCAL_MODEL_SPECS: dict[str, EngineModelSpec] = {
    "local": EngineModelSpec(
        engine_id="local",
        name="PaddleOCR-VL-1.8 原生 CPU",
        required_files=NATIVE_FILES,
    ),
    "local-q4km": EngineModelSpec(
        engine_id="local-q4km",
        name="PaddleOCR-VL-1.8 GGUF Q4_K_M",
        required_files=(*LAYOUT_FILES, MMPROJ_FILE, Q4_GGUF_FILE),
        quant_type="Q4_K_M",
        requires_llama_server=True,
    ),
    "local-q8-0": EngineModelSpec(
        engine_id="local-q8-0",
        name="PaddleOCR-VL-1.8 GGUF Q8_0",
        required_files=(*LAYOUT_FILES, MMPROJ_FILE, Q8_GGUF_FILE),
        quant_type="Q8_0",
        requires_llama_server=True,
    ),
    RAPIDOCR_ENGINE_ID: EngineModelSpec(
        engine_id=RAPIDOCR_ENGINE_ID,
        name="RapidOCR PP-OCRv6 轻量 CPU",
        bundled_rapidocr=True,
        size_bytes=RAPIDOCR_REQUIRED_BYTES,
    ),
}


@dataclass
class _TaskState:
    status: str = "idle"
    progress: int = 0
    phase: str = ""
    message: str = ""
    error: str = ""
    started_at: str = ""
    finished_at: str = ""


_tasks: dict[str, _TaskState] = {}
_state_lock = threading.Lock()
_active_engine_id = ""
_manifest_cache: dict[str, dict[str, dict]] = {}


def _target_path(file: TargetFile) -> Path:
    return settings.models_path / Path(*file.rel_path.split("/"))


def _cache_source(file: TargetFile) -> Path | None:
    root = settings.model_cache_path
    if root is None or not file.cache_rel_path:
        return None
    return root / Path(*file.cache_rel_path.split("/"))


def _is_file_complete(file: TargetFile) -> bool:
    path = _target_path(file)
    try:
        if not path.is_file():
            return False
        size = path.stat().st_size
    except OSError:
        return False
    if size <= 0:
        return False
    if file.exact_size:
        return size == file.size
    return True


def _module_available(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def _rapidocr_package_dir() -> Path | None:
    try:
        spec = importlib.util.find_spec("rapidocr")
    except (ImportError, ValueError):
        return None
    if spec is None:
        return None
    locations = list(spec.submodule_search_locations or [])
    if locations:
        return Path(locations[0])
    if spec.origin and spec.origin != "built-in":
        return Path(spec.origin).parent
    return None


def _rapidocr_models_dir() -> Path | None:
    package_dir = _rapidocr_package_dir()
    if package_dir is None:
        return None
    return package_dir / "models"


def is_rapidocr_installed() -> bool:
    if not _module_available("rapidocr") or not _module_available("onnxruntime"):
        return False
    models_dir = _rapidocr_models_dir()
    if models_dir is None or not models_dir.is_dir():
        return False
    for filename, expected_size in RAPIDOCR_MODEL_FILES:
        path = models_dir / filename
        try:
            if not path.is_file() or path.stat().st_size != expected_size:
                return False
        except OSError:
            return False
    return True


def is_model_installed(engine_id: str) -> bool:
    spec = LOCAL_MODEL_SPECS.get(engine_id)
    if spec is None:
        return False
    if spec.bundled_rapidocr:
        return is_rapidocr_installed()
    if not all(_is_file_complete(item) for item in spec.required_files):
        return False
    if spec.requires_llama_server and find_llama_server() is None:
        return False
    return True


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _format_mb(value: int) -> str:
    return f"{value / 1024 / 1024:.0f} MB"


def _set_task(
    engine_id: str,
    *,
    progress: int | None = None,
    phase: str | None = None,
    message: str | None = None,
) -> None:
    with _state_lock:
        task = _tasks.get(engine_id)
        if task is None or task.status != "installing":
            return
        if phase is not None:
            task.phase = phase
        if message is not None:
            task.message = message
        if progress is not None:
            clamped = max(0, min(99, int(progress)))
            task.progress = max(task.progress, clamped)


def _copy_or_link(
    source: Path,
    dest: Path,
    on_progress: Callable[[int], None],
) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    temp = dest.with_name(dest.name + ".copying")
    try:
        temp.unlink()
    except OSError:
        pass
    total = source.stat().st_size
    try:
        try:
            os.link(source, temp)
            if temp.stat().st_size != total:
                raise OSError("硬链接文件大小不一致")
            os.replace(temp, dest)
            on_progress(total)
            return
        except OSError:
            try:
                temp.unlink()
            except OSError:
                pass

        copied = 0
        with source.open("rb") as reader, temp.open("wb") as writer:
            while True:
                chunk = reader.read(4 * 1024 * 1024)
                if not chunk:
                    break
                writer.write(chunk)
                copied += len(chunk)
                on_progress(copied)
            writer.flush()
            os.fsync(writer.fileno())
        if copied != total:
            raise ModelInstallError(f"复制模型文件不完整：{source.name}")
        os.replace(temp, dest)
    except Exception:
        try:
            temp.unlink()
        except OSError:
            pass
        raise


def _fetch_manifest(repo: str) -> dict[str, dict]:
    cached = _manifest_cache.get(repo)
    if cached is not None:
        return cached
    url = MODELSCOPE_MANIFEST_URL.format(repo=repo)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            payload = json.loads(response.read().decode("utf-8", errors="replace"))
    except Exception as exc:
        raise ModelInstallError(f"无法获取官方模型仓库清单（{repo}）：{exc}") from exc
    files = ((payload or {}).get("Data") or {}).get("Files") or []
    manifest = {
        str(item.get("Path", "")): item
        for item in files
        if isinstance(item, dict) and item.get("Path")
    }
    if not manifest:
        raise ModelInstallError(f"官方模型仓库清单为空（{repo}）")
    _manifest_cache[repo] = manifest
    return manifest


def _download_file(
    url: str,
    dest: Path,
    expected_size: int,
    expected_sha256: str,
    on_progress: Callable[[int, int], None],
    *,
    attempts: int = 4,
    extra_headers: dict[str, str] | None = None,
) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    try:
        if part.is_file() and part.stat().st_size > expected_size:
            part.unlink()
    except OSError:
        pass

    last_error: Exception | None = None
    for attempt in range(attempts):
        resume = part.stat().st_size if part.is_file() else 0
        if resume == expected_size:
            if not expected_sha256 or _sha256_file(part) == expected_sha256:
                os.replace(part, dest)
                on_progress(expected_size, expected_size)
                return
            try:
                part.unlink()
            except OSError:
                pass
            resume = 0

        headers = {"User-Agent": USER_AGENT, **(extra_headers or {})}
        if resume > 0:
            headers["Range"] = f"bytes={resume}-"
        request = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                status = getattr(response, "status", 200)
                if resume > 0 and status == 206:
                    mode = "ab"
                else:
                    if status not in (200, 206):
                        raise RuntimeError(f"HTTP {status}")
                    resume = 0
                    mode = "wb"
                downloaded = resume
                with part.open(mode) as writer:
                    while True:
                        chunk = response.read(1024 * 1024)
                        if not chunk:
                            break
                        writer.write(chunk)
                        downloaded += len(chunk)
                        on_progress(downloaded, expected_size)
                    writer.flush()
                    os.fsync(writer.fileno())
            if downloaded != expected_size:
                raise RuntimeError(f"下载不完整（{downloaded}/{expected_size}）")
            if expected_sha256:
                digest = _sha256_file(part)
                if digest != expected_sha256:
                    try:
                        part.unlink()
                    except OSError:
                        pass
                    raise RuntimeError("SHA256 校验失败")
            os.replace(part, dest)
            return
        except Exception as exc:
            last_error = exc
            if attempt + 1 < attempts:
                time.sleep(1.5 * (attempt + 1))
    raise ModelInstallError(f"下载文件失败：{dest.name}（{last_error}）")


def _apply_download_progress(
    engine_id: str,
    file: TargetFile,
    dest: Path,
    *,
    start_progress: int,
    end_progress: int,
    phase: str,
) -> None:
    manifest = _fetch_manifest(file.remote_repo)
    entry = manifest.get(file.remote_path)
    if entry is None:
        raise ModelInstallError(f"官方仓库缺少文件：{file.remote_repo}/{file.remote_path}")
    expected_size = int(entry.get("Size") or file.size)
    expected_sha = str(entry.get("Sha256") or file.sha256 or "").strip().lower()
    url = MODELSCOPE_RESOLVE_URL.format(
        repo=file.remote_repo,
        path=urllib.parse.quote(file.remote_path, safe="/"),
    )
    filename = Path(file.rel_path).name
    last_progress = [-1]

    def on_download(downloaded: int, total: int) -> None:
        fraction = min(downloaded, total) / max(total, 1)
        progress = start_progress + int((end_progress - start_progress) * fraction)
        if progress == last_progress[0]:
            return
        last_progress[0] = progress
        _set_task(
            engine_id,
            progress=progress,
            phase=phase,
            message=f"{filename} {_format_mb(downloaded)}/{_format_mb(total)}",
        )

    _download_file(url, dest, expected_size, expected_sha, on_download)


def _ensure_file(
    engine_id: str,
    file: TargetFile,
    *,
    start_progress: int,
    end_progress: int,
    phase_label: str,
) -> None:
    dest = _target_path(file)
    if _is_file_complete(file):
        _set_task(engine_id, progress=end_progress, message=f"{Path(file.rel_path).name} 已就绪")
        return

    cache_source = _cache_source(file)
    cache_ready = False
    if cache_source is not None:
        try:
            cache_ready = cache_source.is_file() and cache_source.stat().st_size == file.size
        except OSError:
            cache_ready = False

    if cache_ready and cache_source is not None:
        _set_task(
            engine_id,
            progress=start_progress,
            phase=f"{phase_label}（复用本机缓存）",
            message=Path(file.rel_path).name,
        )
        last_progress = [-1]

        def on_copy(copied: int) -> None:
            progress = start_progress + int(
                (end_progress - start_progress) * min(copied, file.size) / max(file.size, 1)
            )
            if progress != last_progress[0]:
                last_progress[0] = progress
                _set_task(engine_id, progress=progress, phase=f"{phase_label}（复用本机缓存）")

        _copy_or_link(cache_source, dest, on_copy)
        _set_task(engine_id, progress=end_progress, message=f"{Path(file.rel_path).name} 已安装")
        return

    if not file.remote_repo:
        raise ModelInstallError(
            f"未检测到本机缓存文件 {file.cache_rel_path or file.rel_path}，且该文件没有联网下载源"
        )
    _set_task(
        engine_id,
        progress=start_progress,
        phase=f"{phase_label}（ModelScope 下载）",
        message=f"准备下载 {Path(file.rel_path).name}",
    )
    _apply_download_progress(
        engine_id,
        file,
        dest,
        start_progress=start_progress,
        end_progress=end_progress,
        phase=f"{phase_label}（ModelScope 下载）",
    )
    _set_task(engine_id, progress=end_progress, message=f"{Path(file.rel_path).name} 已下载")


def _install_native(spec: EngineModelSpec) -> None:
    engine_id = spec.engine_id
    total = spec.required_bytes
    done = 0
    count = len(spec.required_files)
    _set_task(engine_id, progress=0, phase="检查原生模型文件", message="正在检查本机已安装文件")

    for index, file in enumerate(spec.required_files, start=1):
        name = Path(file.rel_path).name
        dest = _target_path(file)
        if _is_file_complete(file):
            done += file.size
            continue

        cache_source = _cache_source(file)
        cache_ready = False
        if cache_source is not None:
            try:
                cache_ready = cache_source.is_file() and cache_source.stat().st_size == file.size
            except OSError:
                cache_ready = False

        if cache_ready and cache_source is not None:
            _set_task(
                engine_id,
                progress=int(done * 95 / max(total, 1)),
                phase="从本机缓存安装原生模型",
                message=f"{index}/{count} {name}",
            )
            last_progress = [-1]

            def on_copy(copied: int, base: int = done, item_name: str = name) -> None:
                progress = int((base + min(copied, file.size)) * 95 / max(total, 1))
                if progress != last_progress[0]:
                    last_progress[0] = progress
                    _set_task(
                        engine_id,
                        progress=progress,
                        phase="从本机缓存安装原生模型",
                        message=f"{index}/{count} {item_name}",
                    )

            _copy_or_link(cache_source, dest, on_copy)
        else:
            if not file.remote_repo:
                raise ModelInstallError(f"缺少原生模型文件来源：{name}")
            _set_task(
                engine_id,
                progress=int(done * 95 / max(total, 1)),
                phase="从 ModelScope 下载原生模型",
                message=f"{index}/{count} {name}",
            )
            cached_last = [-1]

            def on_download(
                downloaded: int,
                item_total: int,
                base: int = done,
                item_name: str = name,
            ) -> None:
                progress = int((base + min(downloaded, item_total)) * 95 / max(total, 1))
                if progress != cached_last[0]:
                    cached_last[0] = progress
                    _set_task(
                        engine_id,
                        progress=progress,
                        phase="从 ModelScope 下载原生模型",
                        message=f"{index}/{count} {item_name} {_format_mb(downloaded)}/{_format_mb(item_total)}",
                    )

            manifest = _fetch_manifest(file.remote_repo)
            entry = manifest.get(file.remote_path)
            if entry is None:
                raise ModelInstallError(f"官方仓库缺少文件：{file.remote_repo}/{file.remote_path}")
            expected_size = int(entry.get("Size") or file.size)
            expected_sha = str(entry.get("Sha256") or file.sha256 or "").strip().lower()
            url = MODELSCOPE_RESOLVE_URL.format(
                repo=file.remote_repo,
                path=urllib.parse.quote(file.remote_path, safe="/"),
            )
            _download_file(url, dest, expected_size, expected_sha, on_download)
        done += file.size

    _set_task(engine_id, progress=96, phase="校验原生模型文件", message="正在核对模型完整性")


def _find_quantize_tool() -> Path | None:
    names = ("llama-quantize.exe", "llama-quantize") if sys.platform == "win32" else ("llama-quantize",)
    candidates: list[Path] = []
    env_tool = os.environ.get("LLAMA_QUANTIZE", "").strip()
    if env_tool:
        candidates.append(Path(env_tool))
    roots = [settings.models_path / "tools"]
    if settings.model_cache_path is not None:
        roots.append(settings.model_cache_path / "tools")
    for root in roots:
        for name in names:
            candidates.append(root / f"llama-{LLAMA_RELEASE}" / name)
            candidates.append(root / name)
    found = shutil.which("llama-quantize")
    if found:
        candidates.append(Path(found))
    for candidate in candidates:
        try:
            if candidate.is_file():
                return candidate
        except OSError:
            continue
    return None


def find_llama_server() -> Path | None:
    names = ("llama-server.exe", "llama-server") if sys.platform == "win32" else ("llama-server",)
    candidates: list[Path] = []
    env_tool = os.environ.get("LLAMA_SERVER", "").strip()
    if env_tool:
        candidates.append(Path(env_tool))
    roots = [settings.models_path / "tools"]
    if settings.model_cache_path is not None:
        roots.append(settings.model_cache_path / "tools")
    for root in roots:
        for name in names:
            candidates.append(root / f"llama-{LLAMA_RELEASE}" / name)
            candidates.append(root / name)
    found = shutil.which("llama-server")
    if found:
        candidates.append(Path(found))
    for candidate in candidates:
        try:
            if candidate.is_file():
                return candidate
        except OSError:
            continue
    return None


def _resolve_llama_tool_source() -> tuple[str, dict[str, str]] | None:
    request = urllib.request.Request(
        LLAMA_RELEASE_API_URL,
        headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            payload = json.loads(response.read().decode("utf-8", errors="replace"))
    except Exception:
        return None
    for asset in (payload or {}).get("assets") or []:
        if not isinstance(asset, dict) or asset.get("name") != LLAMA_TOOL_ZIP_NAME:
            continue
        asset_url = str(asset.get("url") or "").strip()
        if asset_url:
            return asset_url, {"Accept": "application/octet-stream"}
    return None


def _prepare_llama_tools_archive(
    engine_id: str,
    *,
    start_progress: int,
    end_progress: int,
    phase_label: str,
    preparing_message: str,
) -> Path:
    tools_root = settings.models_path / "tools"
    tool_dir = tools_root / f"llama-{LLAMA_RELEASE}"
    zip_path = tools_root / LLAMA_TOOL_ZIP_NAME
    _set_task(
        engine_id,
        progress=start_progress,
        phase=phase_label,
        message=preparing_message,
    )
    if not (zip_path.is_file() and zip_path.stat().st_size == LLAMA_TOOL_ZIP_SIZE):
        sources: list[tuple[str, dict[str, str]]] = []
        asset_source = _resolve_llama_tool_source()
        if asset_source is not None:
            sources.append(asset_source)
        sources.extend((url, {}) for url in LLAMA_TOOL_URLS)
        last_error: Exception | None = None
        for url, extra_headers in sources:
            try:
                last_progress = [-1]

                def on_download(downloaded: int, total: int) -> None:
                    progress = start_progress + int(
                        (end_progress - start_progress) * min(downloaded, total) / max(total, 1)
                    )
                    if progress != last_progress[0]:
                        last_progress[0] = progress
                        _set_task(
                            engine_id,
                            progress=progress,
                            phase=phase_label,
                            message=f"{LLAMA_TOOL_ZIP_NAME} {_format_mb(downloaded)}/{_format_mb(total)}",
                        )

                _download_file(
                    url,
                    zip_path,
                    LLAMA_TOOL_ZIP_SIZE,
                    LLAMA_TOOL_ZIP_SHA256,
                    on_download,
                    attempts=2,
                    extra_headers=extra_headers,
                )
                last_error = None
                break
            except Exception as exc:
                last_error = exc
        if last_error is not None:
            raise ModelInstallError(f"下载 llama.cpp 组件失败：{last_error}") from last_error

    tool_dir.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(zip_path) as archive:
            for member in archive.infolist():
                name = member.filename.replace("\\", "/")
                if member.is_dir():
                    continue
                if name.startswith("/") or ".." in Path(name).parts:
                    raise ModelInstallError("llama.cpp 工具压缩包路径非法")
            archive.extractall(tool_dir)
    except ModelInstallError:
        raise
    except Exception as exc:
        raise ModelInstallError(f"解压 llama.cpp 工具失败：{exc}") from exc
    return tool_dir


def _ensure_quantize_tool(engine_id: str, *, start_progress: int, end_progress: int) -> Path:
    tool = _find_quantize_tool()
    if tool is not None:
        _set_task(engine_id, progress=end_progress, message="已检测到 llama-quantize 工具")
        return tool

    if sys.platform != "win32":
        raise ModelInstallError(
            "未找到 llama-quantize 工具，请安装 llama.cpp（含 llama-quantize）或设置环境变量 LLAMA_QUANTIZE 后重试"
        )
    _prepare_llama_tools_archive(
        engine_id,
        start_progress=start_progress,
        end_progress=end_progress,
        phase_label="下载 llama.cpp 量化工具",
        preparing_message="正在准备 llama-quantize（约 27 MB）",
    )
    tool = _find_quantize_tool()
    if tool is None:
        raise ModelInstallError("llama-quantize 工具安装后仍未找到，请检查解压目录")
    _set_task(engine_id, progress=end_progress, message="量化工具已就绪")
    return tool


def _ensure_llama_server(engine_id: str, *, start_progress: int, end_progress: int) -> Path:
    server = find_llama_server()
    if server is not None:
        _set_task(engine_id, progress=end_progress, message="已检测到 llama-server 推理组件")
        return server

    if sys.platform != "win32":
        raise ModelInstallError(
            "未找到 llama-server 推理组件，请安装 llama.cpp（含 llama-server）或设置环境变量 LLAMA_SERVER 后重试"
        )
    _prepare_llama_tools_archive(
        engine_id,
        start_progress=start_progress,
        end_progress=end_progress,
        phase_label="下载 llama.cpp 推理组件",
        preparing_message="正在准备 llama-server（约 27 MB）",
    )
    server = find_llama_server()
    if server is None:
        raise ModelInstallError("llama-server 组件安装后仍未找到，请检查解压目录")
    _set_task(engine_id, progress=end_progress, message="llama-server 推理组件已就绪")
    return server


def _run_quantize(engine_id: str, tool: Path, base_model: Path, output: Path, quant_type: str) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    temp = output.with_name(output.name + ".quantizing")
    try:
        temp.unlink()
    except OSError:
        pass
    _set_task(
        engine_id,
        progress=72,
        phase=f"正在量化模型（{quant_type}）",
        message="CPU 量化通常约 10 秒，请稍候",
    )
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        completed = subprocess.run(
            [str(tool), str(base_model), str(temp), quant_type],
            cwd=str(tool.parent),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=900,
            creationflags=creationflags,
        )
    except Exception as exc:
        raise ModelInstallError(f"执行模型量化失败：{exc}") from exc
    if completed.returncode != 0:
        tail = ((completed.stderr or "") + "\n" + (completed.stdout or "")).strip()[-600:]
        raise ModelInstallError(f"模型量化失败（退出码 {completed.returncode}）：{tail}")
    if not temp.is_file() or temp.stat().st_size <= 0:
        raise ModelInstallError("模型量化完成但输出文件为空")
    os.replace(temp, output)
    _set_task(engine_id, progress=96, phase="校验量化模型", message="正在核对模型完整性")


def _install_gguf(spec: EngineModelSpec) -> None:
    engine_id = spec.engine_id
    layout_files = tuple(
        file
        for file in spec.required_files
        if file.rel_path.startswith("official_models/PP-DocLayoutV4/")
    )
    gguf_files = tuple(file for file in spec.required_files if file.rel_path.startswith("gguf/"))
    mmproj_file = next(file for file in gguf_files if file.rel_path.endswith("mmproj.gguf"))
    quant_file = next(file for file in gguf_files if file is not mmproj_file)
    quant_dest = _target_path(quant_file)
    quant_exists = _is_file_complete(quant_file)
    quant_cache = _cache_source(quant_file)
    cache_ready = False
    if quant_cache is not None and not quant_exists:
        try:
            cache_ready = quant_cache.is_file() and quant_cache.stat().st_size == quant_file.size
        except OSError:
            cache_ready = False

    needs_quantize = not quant_exists and not cache_ready
    _set_task(engine_id, progress=0, phase="检查 GGUF 模型文件", message="正在检查本机已安装文件")

    for index, file in enumerate(layout_files):
        start_progress = int(10 * index / max(len(layout_files), 1))
        end_progress = int(10 * (index + 1) / max(len(layout_files), 1))
        _ensure_file(
            engine_id,
            file,
            start_progress=start_progress,
            end_progress=end_progress,
            phase_label="安装版面分析模型",
        )

    if needs_quantize:
        _ensure_file(
            engine_id,
            mmproj_file,
            start_progress=0,
            end_progress=20,
            phase_label="安装 GGUF 视觉编码器",
        )
        _ensure_file(
            engine_id,
            BASE_GGUF_FILE,
            start_progress=20,
            end_progress=60,
            phase_label="准备量化基础模型",
        )
        tool = _ensure_quantize_tool(engine_id, start_progress=60, end_progress=68)
        _run_quantize(
            engine_id,
            tool,
            _target_path(BASE_GGUF_FILE),
            quant_dest,
            spec.quant_type,
        )
        _ensure_llama_server(engine_id, start_progress=93, end_progress=96)
        return

    _ensure_file(
        engine_id,
        mmproj_file,
        start_progress=0,
        end_progress=30,
        phase_label="安装 GGUF 视觉编码器",
    )
    if quant_exists:
        _ensure_llama_server(engine_id, start_progress=90, end_progress=96)
        _set_task(engine_id, progress=96, phase="校验量化模型", message=f"{quant_file.rel_path.split('/')[-1]} 已就绪")
        return
    if not cache_ready or quant_cache is None:
        raise ModelInstallError(f"缺少量化模型文件：{quant_file.rel_path}")
    _set_task(
        engine_id,
        progress=30,
        phase="从本机缓存安装 GGUF 量化模型",
        message=Path(quant_file.rel_path).name,
    )
    last_progress = [-1]

    def on_copy(copied: int) -> None:
        progress = 30 + int(56 * min(copied, quant_file.size) / max(quant_file.size, 1))
        if progress != last_progress[0]:
            last_progress[0] = progress
            _set_task(engine_id, progress=progress, phase="从本机缓存安装 GGUF 量化模型")

    _copy_or_link(quant_cache, quant_dest, on_copy)
    _ensure_llama_server(engine_id, start_progress=86, end_progress=96)
    _set_task(engine_id, progress=96, phase="校验量化模型", message="正在核对模型完整性")


def _install_rapidocr(spec: EngineModelSpec) -> None:
    engine_id = spec.engine_id
    _set_task(engine_id, progress=5, phase="检查 RapidOCR 运行依赖", message="正在检查 rapidocr 与 onnxruntime")
    if is_rapidocr_installed():
        _set_task(engine_id, progress=96, phase="校验内置 ONNX 模型", message="依赖与模型已就绪")
        return

    uv = shutil.which("uv")
    if uv is None:
        raise ModelInstallError(
            "未找到 uv，无法自动安装 RapidOCR 依赖，请重新运行启动脚本或手动安装 rapidocr 与 onnxruntime"
        )

    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    env = dict(os.environ)
    env.setdefault("PYTHONUTF8", "1")
    last_error = ""
    for index, index_url in enumerate(RAPIDOCR_INDEX_URLS):
        use_mirror = index == 0
        _set_task(
            engine_id,
            progress=20 if use_mirror else 35,
            phase="安装 RapidOCR 依赖（国内镜像）" if use_mirror else "安装 RapidOCR 依赖（官方源重试）",
            message="正在安装 rapidocr 与 onnxruntime（内置约 31 MB ONNX 模型）",
        )
        try:
            completed = subprocess.run(
                [
                    uv,
                    "pip",
                    "install",
                    "--python",
                    sys.executable,
                    "--index-url",
                    index_url,
                    *RAPIDOCR_PACKAGES,
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=600,
                env=env,
                creationflags=creationflags,
            )
        except Exception as exc:
            last_error = str(exc) or exc.__class__.__name__
            continue
        if completed.returncode == 0:
            last_error = ""
            break
        output = ((completed.stderr or "") + "\n" + (completed.stdout or "")).strip()
        last_error = output[-400:] or f"退出码 {completed.returncode}"
    if last_error:
        raise ModelInstallError(f"安装 RapidOCR 依赖失败：{last_error}")

    _set_task(engine_id, progress=88, phase="校验内置 ONNX 模型", message="正在核对 rapidocr 内置模型文件")
    if not is_rapidocr_installed():
        raise ModelInstallError("RapidOCR 依赖已安装，但未检测到完整的内置 ONNX 模型文件，请重试")


def _run_install_task(engine_id: str) -> None:
    spec = LOCAL_MODEL_SPECS[engine_id]
    print(f"[model-install] start {engine_id} target={settings.models_path}", flush=True)
    try:
        if spec.bundled_rapidocr:
            _install_rapidocr(spec)
        elif engine_id == "local":
            _install_native(spec)
        else:
            _install_gguf(spec)
        if not is_model_installed(engine_id):
            raise ModelInstallError("安装流程结束但模型文件校验未通过，请重试")
        ready_message = (
            "依赖与内置 ONNX 模型完整，引擎已就绪"
            if spec.bundled_rapidocr
            else "模型文件完整，引擎已就绪"
        )
        with _state_lock:
            task = _tasks.get(engine_id)
            if task is not None:
                task.status = "success"
                task.progress = 100
                task.phase = "安装完成"
                task.message = ready_message
                task.error = ""
                task.finished_at = utc_now_iso()
        print(f"[model-install] success {engine_id}", flush=True)
    except Exception as exc:
        message = exc.message if isinstance(exc, ModelInstallError) else (str(exc) or exc.__class__.__name__)
        with _state_lock:
            task = _tasks.get(engine_id)
            if task is not None:
                task.status = "error"
                task.phase = "安装失败"
                task.message = message
                task.error = message
                task.finished_at = utc_now_iso()
        print(f"[model-install] failed {engine_id}: {message}", flush=True)
    finally:
        global _active_engine_id
        with _state_lock:
            if _active_engine_id == engine_id:
                _active_engine_id = ""


def _build_state(spec: EngineModelSpec) -> LocalModelState:
    installed = is_model_installed(spec.engine_id)
    with _state_lock:
        task = _tasks.get(spec.engine_id)
        snapshot = _TaskState(**task.__dict__) if task is not None else None
    if installed:
        status = "installed"
        progress = 100
        phase = "已安装"
        message = "内置 ONNX 模型完整" if spec.bundled_rapidocr else "模型文件完整"
        error = ""
    elif snapshot is not None and snapshot.status == "installing":
        status = "installing"
        progress = snapshot.progress
        phase = snapshot.phase or "正在安装"
        message = snapshot.message
        error = ""
    elif snapshot is not None and snapshot.status == "error":
        status = "error"
        progress = snapshot.progress
        phase = snapshot.phase or "安装失败"
        message = snapshot.message
        error = snapshot.error or snapshot.message
    else:
        status = "missing"
        progress = 0
        phase = "未安装"
        message = (
            "未检测到 RapidOCR 运行依赖或内置 ONNX 模型"
            if spec.bundled_rapidocr
            else "未检测到完整的模型文件"
        )
        error = ""
    if spec.bundled_rapidocr:
        models_dir = _rapidocr_models_dir()
        target = str(models_dir) if models_dir is not None else "随 rapidocr 依赖包内置"
    else:
        target = str(settings.models_path)
    return LocalModelState(
        engine_id=spec.engine_id,
        name=spec.name,
        installed=installed,
        status=status,
        progress=progress,
        phase=phase,
        message=message,
        error=error,
        target=target,
        required_bytes=spec.required_bytes,
        bundled=spec.bundled_rapidocr,
    )


def _active_installing_engine() -> str:
    with _state_lock:
        if not _active_engine_id:
            return ""
        task = _tasks.get(_active_engine_id)
        if task is not None and task.status == "installing":
            return _active_engine_id
        return ""


def get_local_models_response() -> LocalModelsResponse:
    models = [_build_state(spec) for spec in LOCAL_MODEL_SPECS.values()]
    return LocalModelsResponse(models=models, installing_engine_id=_active_installing_engine())


def start_local_model_install(engine_id: str) -> LocalModelState:
    spec = LOCAL_MODEL_SPECS.get(engine_id)
    if spec is None:
        raise ModelInstallError("该引擎不支持一键安装本地模型", 404)
    if is_model_installed(engine_id):
        return _build_state(spec)

    global _active_engine_id
    with _state_lock:
        if _active_engine_id:
            active = _tasks.get(_active_engine_id)
            if active is not None and active.status == "installing":
                if _active_engine_id != engine_id:
                    raise ModelInstallError("已有本地模型正在安装，请等待当前任务完成", 409)
        _tasks[engine_id] = _TaskState(
            status="installing",
            progress=0,
            phase="准备安装",
            message="正在检查本机缓存与模型文件",
            started_at=utc_now_iso(),
        )
        _active_engine_id = engine_id

    thread = threading.Thread(
        target=_run_install_task,
        args=(engine_id,),
        name=f"local-model-install-{engine_id}",
        daemon=True,
    )
    thread.start()
    return _build_state(spec)
