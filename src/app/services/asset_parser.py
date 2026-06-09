from __future__ import annotations

import json
import re
from typing import Any

from app.models import Asset, Character, Outfit


def parse_json_payload(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", cleaned, re.DOTALL | re.IGNORECASE)
    if fence:
        cleaned = fence.group(1).strip()
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise ValueError(f"模型没有返回可解析的 JSON：{exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("模型返回 JSON 不是对象格式。")
    return data


def characters_from_payload(payload: dict[str, Any]) -> list[Character]:
    result: list[Character] = []
    for item in _as_list(payload.get("characters")):
        if not isinstance(item, dict):
            continue
        outfits = []
        for outfit_data in _as_list(item.get("outfits")):
            if isinstance(outfit_data, dict):
                outfits.append(
                    Outfit(
                        name=_text(outfit_data.get("name"), "默认服饰"),
                        description=_text(outfit_data.get("description")),
                        prompt=_text(outfit_data.get("prompt")),
                    )
                )
        result.append(
            Character(
                name=_text(item.get("name"), "未命名人物"),
                role=_text(item.get("role")),
                gender=_text(item.get("gender")),
                age=_text(item.get("age")),
                appearance=_text(item.get("appearance")),
                personality=_text(item.get("personality")),
                relationships=_text(item.get("relationships")),
                summary=_text(item.get("summary")),
                prompt=_text(item.get("prompt")),
                outfits=outfits or [Outfit()],
            )
        )
    return result


def scenes_from_payload(payload: dict[str, Any]) -> list[Asset]:
    return [_asset_from_dict(item, "未命名场景") for item in _as_list(payload.get("scenes")) if isinstance(item, dict)]


def props_from_payload(payload: dict[str, Any]) -> list[Asset]:
    return [_asset_from_dict(item, "未命名道具") for item in _as_list(payload.get("props")) if isinstance(item, dict)]


def _asset_from_dict(item: dict[str, Any], default_name: str) -> Asset:
    return Asset(
        name=_text(item.get("name"), default_name),
        type=_text(item.get("type")),
        description=_text(item.get("description")),
        location_or_owner=_text(item.get("location_or_owner")),
        usage=_text(item.get("usage")),
        atmosphere=_text(item.get("atmosphere")),
        key_elements=_text(item.get("key_elements")),
        summary=_text(item.get("summary")),
        prompt=_text(item.get("prompt")),
    )


def _text(value: Any, default: str = "") -> str:
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip() or default
    return str(value).strip() or default


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []

