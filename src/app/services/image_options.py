from __future__ import annotations


RATIO_TO_SIZE = {
    "1:1": "1024x1024",
    "4:3": "1536x1152",
    "3:2": "1536x1024",
    "2:3": "1024x1536",
    "16:9": "1920x1080",
    "9:16": "1080x1920",
}

SIZE_TO_RATIO = {size: ratio for ratio, size in RATIO_TO_SIZE.items()}


def normalize_image_ratio(value: str) -> str:
    cleaned = (value or "").strip()
    if cleaned in RATIO_TO_SIZE:
        return cleaned
    if cleaned in SIZE_TO_RATIO:
        return SIZE_TO_RATIO[cleaned]
    return "1:1"


def ratio_to_size(ratio: str) -> str:
    return RATIO_TO_SIZE.get(normalize_image_ratio(ratio), RATIO_TO_SIZE["1:1"])

