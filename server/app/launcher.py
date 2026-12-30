import json
import os
import socket
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

import uvicorn

from app.config import settings
from app.db_models import utc_now_iso


def _is_port_available(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind((host, port))
        except OSError:
            return False
    return True


def choose_port() -> int:
    host = settings.host

    if settings.port == 0:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind((host, 0))
            return int(sock.getsockname()[1])

    if settings.port is not None and 1 <= settings.port <= 65535:
        if _is_port_available(host, settings.port):
            return settings.port

    start = settings.port_range_start
    end = settings.port_range_end
    if start < 1 or end > 65535 or start > end:
        raise RuntimeError("端口范围配置无效，请检查 PORT_RANGE_START 与 PORT_RANGE_END")

    for candidate in range(start, end + 1):
        if candidate == settings.port:
            continue
        if _is_port_available(host, candidate):
            return candidate

    raise RuntimeError(f"在 {start}-{end} 范围内未找到可用端口，请调整端口范围后重试")


def _browser_host(host: str) -> str:
    if host in {"0.0.0.0", "::", ""}:
        return "127.0.0.1"
    return host


def _write_runtime(port: int, base_url: str) -> None:
    settings.ensure_directories()
    payload = {
        "port": port,
        "host": settings.host,
        "base_url": base_url,
        "pid": os.getpid(),
        "started_at": utc_now_iso(),
        "database": str(settings.database_file),
        "sqlalchemy_url": settings.sqlalchemy_url,
    }
    settings.runtime_file.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _remove_runtime(port: int) -> None:
    try:
        if not settings.runtime_file.is_file():
            return
        payload = json.loads(settings.runtime_file.read_text(encoding="utf-8"))
        if payload.get("port") == port:
            settings.runtime_file.unlink()
    except (OSError, ValueError):
        pass


def _watch_shutdown_request(server: uvicorn.Server, request_file: Path) -> None:
    while not server.should_exit:
        try:
            if request_file.exists():
                request_file.unlink(missing_ok=True)
                server.should_exit = True
                return
        except OSError:
            pass
        time.sleep(0.2)


def _open_browser_when_ready(base_url: str) -> None:
    if not settings.auto_open_browser or os.environ.get("OCR_NO_BROWSER") == "1":
        return
    health_url = f"{base_url}/api/health"
    deadline = time.time() + 30
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(health_url, timeout=1) as response:
                if response.status == 200:
                    webbrowser.open(base_url)
                    return
        except Exception:
            time.sleep(0.25)


def main() -> None:
    port = choose_port()
    base_url = f"http://{_browser_host(settings.host)}:{port}"
    _write_runtime(port, base_url)

    if settings.port is not None and settings.port not in {0, port}:
        print(f"[提示] 配置的端口 {settings.port} 不可用，已自动切换为 {port}")
    print(f"OCR 识别核算工作台已启动：{base_url}")
    print(f"接口文档：{base_url}/docs")
    print("按 Ctrl+C、关闭此窗口或运行 close.bat 即可停止服务")

    shutdown_request = settings.data_path / "shutdown.request"
    try:
        shutdown_request.unlink(missing_ok=True)
    except OSError:
        pass

    threading.Thread(target=_open_browser_when_ready, args=(base_url,), daemon=True).start()
    server = uvicorn.Server(
        uvicorn.Config(
            "app.main:app",
            host=settings.host,
            port=port,
            log_level="info",
        )
    )
    threading.Thread(
        target=_watch_shutdown_request,
        args=(server, shutdown_request),
        daemon=True,
    ).start()
    try:
        server.run()
    finally:
        _remove_runtime(port)


if __name__ == "__main__":
    main()
