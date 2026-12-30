from alembic import command
from alembic.config import Config

from app.config import SERVER_DIR, settings


def run_migrations() -> None:
    settings.ensure_directories()
    config = Config(str(SERVER_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(SERVER_DIR / "alembic"))
    config.set_main_option("sqlalchemy.url", settings.sqlalchemy_url.replace("%", "%%"))
    command.upgrade(config, "head")
