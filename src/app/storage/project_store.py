from __future__ import annotations

import json
from pathlib import Path

from app.models import Project


PROJECT_FILTER = "小说资产项目 (*.novelasset.json);;JSON 文件 (*.json)"


def save_project(project: Project, path: str | Path) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(project.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def load_project(path: str | Path) -> Project:
    source = Path(path)
    data = json.loads(source.read_text(encoding="utf-8"))
    return Project.from_dict(data)

