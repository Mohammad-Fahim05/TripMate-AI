"""Start a clean migrated SQLite + FakeLLM FastAPI backend for Playwright E2E."""

import os
import sys
import tempfile
from pathlib import Path

import uvicorn
from alembic.config import Config

from alembic import command

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def main() -> None:
    tmp_dir = tempfile.mkdtemp(prefix="tripmate_e2e_")
    db_path = Path(tmp_dir) / "e2e.db"

    cors_origin = os.environ.get("E2E_CORS_ORIGIN", "http://127.0.0.1:5173,http://localhost:5173")
    port = int(os.environ.get("E2E_BACKEND_PORT", "8000"))

    os.environ["DB_PATH"] = str(db_path)
    os.environ["LLM_PROVIDER"] = "fake"
    os.environ["DATA_MODE"] = os.environ.get("E2E_DATA_MODE", "fixture")
    os.environ["CORS_ORIGINS"] = cors_origin

    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    command.upgrade(cfg, "head")

    from app.core.config import get_settings
    from app.main import create_app

    get_settings.cache_clear()
    app = create_app(get_settings())
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
