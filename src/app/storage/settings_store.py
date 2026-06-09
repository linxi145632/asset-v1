from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.services.image_options import normalize_image_ratio


SETTINGS_PATH = Path(__file__).resolve().parents[3] / "config" / "settings.json"


@dataclass
class AppSettings:
    api_key: str = ""
    base_url: str = "https://www.geeknow.top"
    language_model: str = "gpt-5"
    image_model: str = "gpt-image-2"
    image_size: str = "1:1"
    group: str = "default"

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AppSettings":
        language_model = data.get("language_model", "gpt-5")
        image_model = data.get("image_model", "gpt-image-2")
        if language_model == "gpt5":
            language_model = "gpt-5"
        if image_model == "gptimage2":
            image_model = "gpt-image-2"
        return cls(
            api_key=data.get("api_key", ""),
            base_url=data.get("base_url", "https://www.geeknow.top"),
            language_model=language_model,
            image_model=image_model,
            image_size=normalize_image_ratio(data.get("image_size", "1:1")),
            group=data.get("group", "default"),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "api_key": self.api_key,
            "base_url": self.base_url,
            "language_model": self.language_model,
            "image_model": self.image_model,
            "image_size": self.image_size,
            "group": self.group,
        }


def load_settings() -> AppSettings:
    if not SETTINGS_PATH.exists():
        return AppSettings()
    try:
        data = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return AppSettings()
    return AppSettings.from_dict(data)


def save_settings(settings: AppSettings) -> None:
    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_PATH.write_text(
        json.dumps(settings.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
