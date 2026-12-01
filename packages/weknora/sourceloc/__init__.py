"""把解析 Markdown 映射回原文位置（对齐 WeKnora internal/sourceloc）。"""

from weknora.sourceloc.align import align, normalize_key, normalize_markdown, sort_blocks
from weknora.sourceloc.assign import (
    Index,
    append_locator,
    clean_quote,
    merge_locators,
    new_index,
)
from weknora.sourceloc.office import align_structure, structure_units, supports_structure
from weknora.sourceloc.remap import Remapper, remap_blocks
from weknora.sourceloc.text import text_blocks
from weknora.sourceloc.types import Unit

__all__ = [
    "Unit",
    "align",
    "normalize_key",
    "normalize_markdown",
    "sort_blocks",
    "Index",
    "append_locator",
    "clean_quote",
    "merge_locators",
    "new_index",
    "align_structure",
    "structure_units",
    "supports_structure",
    "Remapper",
    "remap_blocks",
    "text_blocks",
    "attach_structure_blocks",
]


def attach_structure_blocks(
    file_type: str,
    data: bytes,
    markdown: str,
    source_blocks: list[dict] | None,
) -> list[dict]:
    """解析结果没有 source_blocks 时，用原文结构补齐（对齐 Go attachStructureBlocks）。"""
    if source_blocks or not markdown or not data:
        return list(source_blocks or [])
    ft = (file_type or "").lower().lstrip(".")
    if supports_structure(ft):
        try:
            return align_structure(ft, data, markdown) or []
        except Exception:
            return []
    if ft in ("md", "markdown", "txt", "text"):
        try:
            decoded = data.decode("utf-8")
        except UnicodeDecodeError:
            decoded = data.decode("latin-1", errors="replace")
        if markdown == decoded:
            return _pass_through_text_blocks(markdown)
    return []


def _pass_through_text_blocks(content: str) -> list[dict]:
    has_bom = content.startswith("\ufeff")
    body = content[1:] if has_bom else content
    blocks = text_blocks(body)
    if has_bom:
        for b in blocks:
            b["start"] = int(b["start"]) + 1
            b["end"] = int(b["end"]) + 1
            loc = b.get("locator") or {}
            if "start" in loc:
                loc["start"] = int(loc["start"]) + 1
            if "end" in loc:
                loc["end"] = int(loc["end"]) + 1
    return blocks
