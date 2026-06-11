from __future__ import annotations

import base64
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

import httpx

from app.services.asset_parser import parse_json_payload
from app.services.image_options import ratio_to_size
from app.services.prompt_builder import build_asset_extraction_prompt


class ModelClientError(RuntimeError):
    pass


logger = logging.getLogger(__name__)


@dataclass
class GeekNowConfig:
    api_key: str
    base_url: str = "https://www.geeknow.top"
    group: str = "default"
    language_model: str = "gpt-5"
    image_model: str = "gpt-image-2"
    image_size: str = "1:1"


class GeekNowClient:
    """Thin API wrapper. Final request paths will be confirmed from geeknow.top docs."""

    def __init__(self, config: GeekNowConfig) -> None:
        self.config = config

    def ensure_ready(self) -> None:
        if not self.config.api_key.strip():
            raise ModelClientError("请先在设置中填写 API Key。")

    def test_language_model(self) -> str:
        self.ensure_ready()
        payload = {
            "model": self.config.language_model,
            "messages": [
                {"role": "system", "content": "你是接口连通性测试助手。"},
                {"role": "user", "content": "请只回复：OK"},
            ],
        }
        data = self._post_json("/v1/chat/completions", payload)
        return self._extract_chat_content(data).strip()

    def extract_assets(self, novel_text: str) -> dict[str, Any]:
        self.ensure_ready()
        if not novel_text.strip():
            raise ModelClientError("小说正文为空，无法提取资产。")
        prompt = build_asset_extraction_prompt(novel_text)
        payload = {
            "model": self.config.language_model,
            "messages": [
                {
                    "role": "system",
                    "content": "你只返回严格 JSON，不返回 Markdown 或解释文字。",
                },
                {"role": "user", "content": prompt},
            ],
            "response_format": {"type": "json_object"},
        }
        data = self._post_json("/v1/chat/completions", payload)
        content = self._extract_chat_content(data)
        return parse_json_payload(content)

    def generate_image(self, prompt: str, output_path: str | Path) -> Path:
        self.ensure_ready()
        if not prompt.strip():
            raise ModelClientError("图片提示词为空，无法生成图片。")
        payload = {
            "model": self.config.image_model,
            "prompt": prompt,
            "n": 1,
            "size": ratio_to_size(self.config.image_size),
            "response_format": "b64_json",
        }
        data = self._post_json("/v1/images/generations", payload)
        image_bytes = self._extract_image_bytes(data)
        target = Path(output_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(image_bytes)
        return target

    def _post_json(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        url = f"{self.config.base_url.rstrip('/')}{path}"
        headers = {
            "Authorization": f"Bearer {self.config.api_key.strip()}",
            "Content-Type": "application/json",
        }
        try:
            with httpx.Client(timeout=120) as client:
                response = client.post(url, headers=headers, json=payload)
                response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            body = exc.response.text[:500]
            logger.warning("API returned HTTP %s: %s", exc.response.status_code, body)
            raise ModelClientError(f"接口返回错误：{exc.response.status_code}\n{body}") from exc
        except httpx.HTTPError as exc:
            logger.warning("API request failed: %s", exc)
            raise ModelClientError(f"接口请求失败：{exc}") from exc
        try:
            data = response.json()
        except ValueError as exc:
            raise ModelClientError("接口没有返回 JSON 数据。") from exc
        if not isinstance(data, dict):
            raise ModelClientError("接口返回格式不是 JSON 对象。")
        return data

    def _extract_chat_content(self, data: dict[str, Any]) -> str:
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ModelClientError("语言模型返回格式不符合预期。") from exc
        if not isinstance(content, str) or not content.strip():
            raise ModelClientError("语言模型返回内容为空。")
        return content

    def _extract_image_bytes(self, data: dict[str, Any]) -> bytes:
        try:
            first = data["data"][0]
        except (KeyError, IndexError, TypeError) as exc:
            raise ModelClientError("生图模型返回格式不符合预期。") from exc
        if not isinstance(first, dict):
            raise ModelClientError("生图模型返回图片项格式不符合预期。")
        if first.get("b64_json"):
            try:
                return base64.b64decode(first["b64_json"])
            except (ValueError, TypeError) as exc:
                raise ModelClientError("生图模型返回的 base64 图片无法解码。") from exc
        if first.get("url"):
            return self._download_image(str(first["url"]))
        raise ModelClientError("生图模型没有返回 b64_json 或 url 图片数据。")

    def _download_image(self, url: str) -> bytes:
        try:
            request = Request(url, headers={"User-Agent": "NovelAssetGenerator/0.1"})
            with urlopen(request, timeout=120) as response:
                return response.read()
        except OSError as exc:
            raise ModelClientError(f"下载图片失败：{exc}") from exc
