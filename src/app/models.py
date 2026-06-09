from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from uuid import uuid4


def new_id() -> str:
    return uuid4().hex


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


@dataclass
class GenerationInfo:
    status: str = "未生成"
    image_path: str = ""
    error: str = ""
    updated_at: str = ""

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "GenerationInfo":
        data = data or {}
        return cls(
            status=data.get("status", "未生成"),
            image_path=data.get("image_path", ""),
            error=data.get("error", ""),
            updated_at=data.get("updated_at", ""),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "image_path": self.image_path,
            "error": self.error,
            "updated_at": self.updated_at,
        }


@dataclass
class Outfit:
    id: str = field(default_factory=new_id)
    name: str = "默认服饰"
    description: str = ""
    prompt: str = ""
    generation: GenerationInfo = field(default_factory=GenerationInfo)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Outfit":
        return cls(
            id=data.get("id") or new_id(),
            name=data.get("name", "默认服饰"),
            description=data.get("description", ""),
            prompt=data.get("prompt", ""),
            generation=GenerationInfo.from_dict(data.get("generation")),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "prompt": self.prompt,
            "generation": self.generation.to_dict(),
        }


@dataclass
class Character:
    id: str = field(default_factory=new_id)
    name: str = "未命名人物"
    role: str = ""
    gender: str = ""
    age: str = ""
    appearance: str = ""
    personality: str = ""
    relationships: str = ""
    summary: str = ""
    prompt: str = ""
    outfits: list[Outfit] = field(default_factory=lambda: [Outfit()])

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Character":
        outfits = [Outfit.from_dict(item) for item in data.get("outfits", [])]
        return cls(
            id=data.get("id") or new_id(),
            name=data.get("name", "未命名人物"),
            role=data.get("role", ""),
            gender=data.get("gender", ""),
            age=data.get("age", ""),
            appearance=data.get("appearance", ""),
            personality=data.get("personality", ""),
            relationships=data.get("relationships", ""),
            summary=data.get("summary", ""),
            prompt=data.get("prompt", ""),
            outfits=outfits or [Outfit()],
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "role": self.role,
            "gender": self.gender,
            "age": self.age,
            "appearance": self.appearance,
            "personality": self.personality,
            "relationships": self.relationships,
            "summary": self.summary,
            "prompt": self.prompt,
            "outfits": [item.to_dict() for item in self.outfits],
        }


@dataclass
class Asset:
    id: str = field(default_factory=new_id)
    name: str = "未命名资产"
    type: str = ""
    description: str = ""
    location_or_owner: str = ""
    usage: str = ""
    atmosphere: str = ""
    key_elements: str = ""
    summary: str = ""
    prompt: str = ""
    generation: GenerationInfo = field(default_factory=GenerationInfo)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Asset":
        return cls(
            id=data.get("id") or new_id(),
            name=data.get("name", "未命名资产"),
            type=data.get("type", ""),
            description=data.get("description", ""),
            location_or_owner=data.get("location_or_owner", ""),
            usage=data.get("usage", ""),
            atmosphere=data.get("atmosphere", ""),
            key_elements=data.get("key_elements", ""),
            summary=data.get("summary", ""),
            prompt=data.get("prompt", ""),
            generation=GenerationInfo.from_dict(data.get("generation")),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "type": self.type,
            "description": self.description,
            "location_or_owner": self.location_or_owner,
            "usage": self.usage,
            "atmosphere": self.atmosphere,
            "key_elements": self.key_elements,
            "summary": self.summary,
            "prompt": self.prompt,
            "generation": self.generation.to_dict(),
        }


@dataclass
class Project:
    novel_text: str = ""
    global_style: str = ""
    api_key: str = ""
    image_output_dir: str = ""
    characters: list[Character] = field(default_factory=list)
    scenes: list[Asset] = field(default_factory=list)
    props: list[Asset] = field(default_factory=list)
    created_at: str = field(default_factory=now_iso)
    updated_at: str = field(default_factory=now_iso)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Project":
        return cls(
            novel_text=data.get("novel_text", ""),
            global_style=data.get("global_style", ""),
            api_key=data.get("api_key", ""),
            image_output_dir=data.get("image_output_dir", ""),
            characters=[Character.from_dict(item) for item in data.get("characters", [])],
            scenes=[Asset.from_dict(item) for item in data.get("scenes", [])],
            props=[Asset.from_dict(item) for item in data.get("props", [])],
            created_at=data.get("created_at", now_iso()),
            updated_at=data.get("updated_at", now_iso()),
        )

    def to_dict(self) -> dict[str, Any]:
        self.updated_at = now_iso()
        return {
            "novel_text": self.novel_text,
            "global_style": self.global_style,
            "image_output_dir": self.image_output_dir,
            "characters": [item.to_dict() for item in self.characters],
            "scenes": [item.to_dict() for item in self.scenes],
            "props": [item.to_dict() for item in self.props],
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }
