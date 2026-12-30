from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

SERVER_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = SERVER_DIR.parent


def _resolve_dir(raw: str | None, default: Path) -> Path:
    if raw is None or not raw.strip():
        return default
    path = Path(raw.strip()).expanduser()
    if not path.is_absolute():
        path = SERVER_DIR / path
    return path.resolve()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=SERVER_DIR / ".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        env_ignore_empty=True,
        extra="ignore",
    )

    host: str = "127.0.0.1"
    port: int | None = None
    port_range_start: int = 8000
    port_range_end: int = 8099
    data_dir: str | None = None
    models_dir: str | None = None
    model_cache_dir: str | None = None
    database_url: str | None = None
    ocr_provider: str = "local-rapid"
    ocr_cloud_concurrency: int = 3
    ocr_max_batch_files: int = 20
    auto_open_browser: bool = True
    default_tax_rate: str = "0.06"

    @property
    def data_path(self) -> Path:
        return _resolve_dir(self.data_dir, SERVER_DIR / "data")

    @property
    def models_path(self) -> Path:
        return _resolve_dir(self.models_dir, SERVER_DIR / "models")

    @property
    def model_cache_path(self) -> Path | None:
        if self.model_cache_dir and self.model_cache_dir.strip():
            return _resolve_dir(self.model_cache_dir, SERVER_DIR).resolve()
        return None

    @property
    def database_file(self) -> Path:
        return self.data_path / "ocr.db"

    @property
    def sqlalchemy_url(self) -> str:
        if self.database_url and self.database_url.strip():
            return self.database_url.strip()
        return f"sqlite:///{self.database_file.as_posix()}"

    @property
    def web_dist_path(self) -> Path:
        return PROJECT_DIR / "web" / "dist"

    @property
    def runtime_file(self) -> Path:
        return self.data_path / "runtime.json"

    @property
    def uploads_path(self) -> Path:
        return self.data_path / "uploads"

    @property
    def ocr_tasks_path(self) -> Path:
        return self.data_path / "ocr"

    def ensure_directories(self) -> None:
        self.data_path.mkdir(parents=True, exist_ok=True)
        self.models_path.mkdir(parents=True, exist_ok=True)
        self.uploads_path.mkdir(parents=True, exist_ok=True)
        self.ocr_tasks_path.mkdir(parents=True, exist_ok=True)


settings = Settings()
