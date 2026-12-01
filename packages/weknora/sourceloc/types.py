"""Source locator / block shapes（对齐 WeKnora internal/types/source_locator.go）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

SOURCE_LOCATOR_PDF = "pdf"
SOURCE_LOCATOR_DOCX = "docx"
SOURCE_LOCATOR_SLIDE = "slide"
SOURCE_LOCATOR_SHEET = "sheet"
SOURCE_LOCATOR_TEXT = "text"
SOURCE_LOCATOR_TIME = "time"
SOURCE_LOCATOR_SECTION = "section"
SOURCE_LOCATOR_QUOTE_MAX = 300


def locator_dict(**kwargs: Any) -> dict[str, Any]:
    """只保留有意义的字段，避免空值污染 JSON。"""
    out: dict[str, Any] = {}
    for k, v in kwargs.items():
        if v is None or v == "" or v is False:
            continue
        if v == 0 and k not in ("start", "end", "start_ms", "end_ms", "row_start", "row_end"):
            # page/block/slide 等 0 视为未填
            if k in ("page", "block", "slide", "section"):
                continue
        out[k] = v
    return out


def block_dict(start: int, end: int, locator: dict[str, Any]) -> dict[str, Any]:
    return {"start": int(start), "end": int(end), "locator": dict(locator)}


@dataclass
class Unit:
    text: str
    locator: dict[str, Any] = field(default_factory=dict)
