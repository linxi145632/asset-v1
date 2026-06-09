from __future__ import annotations

from pathlib import Path


def load_text_file(path: str | Path) -> str:
    source = Path(path)
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return source.read_text(encoding=encoding)
        except UnicodeDecodeError:
            continue
    return source.read_text(encoding="utf-8", errors="replace")


def load_docx_file(path: str | Path) -> str:
    try:
        from docx import Document
    except ImportError as exc:
        raise RuntimeError("缺少 python-docx，请先安装依赖：pip install -r requirements.txt") from exc

    doc = Document(str(path))
    paragraphs = [paragraph.text.strip() for paragraph in doc.paragraphs]
    return "\n".join(text for text in paragraphs if text)

