from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles

from app.api import archive, documents, engines, health, models, ocr
from app.config import settings
from app.db import SessionLocal, engine
from app.db_init import run_migrations
from app.services.engines import seed_default_engines
from app.services.ocr_batches import shutdown_ocr_batches
from app.services.ocr_providers import shutdown_local_providers


@asynccontextmanager
async def lifespan(_app: FastAPI):
    run_migrations()
    with SessionLocal() as db:
        seed_default_engines(db)
    yield
    shutdown_ocr_batches()
    shutdown_local_providers()
    engine.dispose()


app = FastAPI(
    title="OCR 识别核算工作台 API",
    description="本机 Web 版 OCR 单据识别、台账核算与统计导出服务",
    version="0.1.0",
    lifespan=lifespan,
)

app.include_router(health.router, prefix="/api")
app.include_router(engines.router, prefix="/api")
app.include_router(models.router, prefix="/api")
app.include_router(documents.router, prefix="/api")
app.include_router(archive.router, prefix="/api")
app.include_router(ocr.router, prefix="/api")


@app.middleware("http")
async def disable_api_cache(request: Request, call_next):
    response = await call_next(request)
    path = request.url.path
    if path == "/api" or path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    return response

if settings.web_dist_path.is_dir() and (settings.web_dist_path / "index.html").is_file():
    app.mount("/", StaticFiles(directory=str(settings.web_dist_path), html=True), name="web")
else:

    @app.get("/", include_in_schema=False)
    def root_hint() -> dict[str, str]:
        return {
            "message": "前端尚未构建，请先在 web 目录执行 pnpm build，或直接访问 /docs 查看接口文档",
            "docs": "/docs",
        }
