from __future__ import annotations

import logging
from pathlib import Path

from app.app_paths import app_root


def _default_log_dir() -> Path:
    return app_root() / "logs"


LOG_DIR = _default_log_dir()
LOG_FILE = LOG_DIR / "app.log"


def setup_logging() -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        filename=LOG_FILE,
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        encoding="utf-8",
    )


def log_exception(exc_type, exc_value, exc_traceback) -> None:
    logging.getLogger("app").error(
        "Uncaught exception",
        exc_info=(exc_type, exc_value, exc_traceback),
    )
