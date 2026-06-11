from __future__ import annotations

import sys
from pathlib import Path
from datetime import datetime


def app_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def download_dir() -> Path:
    path = projects_root() / "未保存项目" / "pdownload"
    path.mkdir(parents=True, exist_ok=True)
    return path


def projects_root() -> Path:
    path = app_root() / "测试"
    path.mkdir(parents=True, exist_ok=True)
    return path


def backup_root() -> Path:
    path = app_root() / "backups"
    path.mkdir(parents=True, exist_ok=True)
    return path


def recycle_root() -> Path:
    path = app_root() / "project_recycle_bin"
    path.mkdir(parents=True, exist_ok=True)
    return path


def default_project_folder() -> Path:
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return projects_root() / f"项目_{timestamp}"


def project_download_dir(project_file: str | Path | None) -> Path:
    if project_file:
        path = Path(project_file).resolve().parent / "pdownload"
    else:
        path = download_dir()
    path.mkdir(parents=True, exist_ok=True)
    return path
