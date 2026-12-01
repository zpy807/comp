"""Wiki slug / 目录路径 / 页面类型校验。"""

from __future__ import annotations

import re

WIKI_CATEGORY_MAX_DEPTH = 3

WIKI_PAGE_TYPES = frozenset(
    {"summary", "entity", "concept", "index", "synthesis", "comparison"}
)
WIKI_PAGE_STATUSES = frozenset({"draft", "published", "archived"})

_EDIT_SOURCES = frozenset({"pipeline", "agent", "user", "revert"})

_TYPE_LABELS = frozenset(
    {
        "entity",
        "实体",
        "實體",
        "concept",
        "概念",
        "summary",
        "摘要",
        "wiki",
        "页面",
        "頁面",
    }
)

_SEP_RE = re.compile(r"[／｜|]")


def slugify(text: str) -> str:
    """把标题/原文压成 URL 友好 slug；保留 CJK 与层级斜杠。"""
    s = (text or "").strip().lower()
    out: list[str] = []
    for ch in s:
        o = ord(ch)
        if ("a" <= ch <= "z") or ("0" <= ch <= "9") or ch in "-/":
            out.append(ch)
        elif ch in " _":
            out.append("-")
        elif 0x4E00 <= o <= 0x9FFF:
            out.append(ch)
    s = "".join(out)
    while "--" in s:
        s = s.replace("--", "-")
    s = s.strip("-")
    if len(s) > 200:
        s = s[:200]
    return s


def suggest_slug(*, title: str = "", page_type: str = "entity", slug: str = "") -> str:
    """有 slug 就规范化；没有就按 page_type/title 拼。"""
    raw = (slug or "").strip()
    if raw:
        return slugify(raw) or raw.strip().strip("/")
    pt = (page_type or "entity").strip() or "entity"
    if pt not in WIKI_PAGE_TYPES:
        pt = "entity"
    body = slugify(title) or "untitled"
    if pt == "index":
        return "index"
    if body.startswith(f"{pt}/"):
        return body
    return f"{pt}/{body}"


def is_valid_page_type(page_type: str) -> bool:
    return (page_type or "") in WIKI_PAGE_TYPES


def is_valid_page_status(status: str) -> bool:
    return (status or "") in WIKI_PAGE_STATUSES


def normalize_edit_source(source: str) -> str:
    src = (source or "").strip()
    return src if src in _EDIT_SOURCES else "pipeline"


def _clean_part(part: str) -> list[str]:
    part = (part or "").strip()
    if not part:
        return []
    part = _SEP_RE.sub("/", part)
    cleaned: list[str] = []
    for raw in part.split("/"):
        label = raw.strip().strip("\"'“”‘’[]（）()")
        label = label.strip()
        if not label:
            continue
        norm = label.lower().rstrip("s")
        if norm in _TYPE_LABELS or label in _TYPE_LABELS:
            continue
        cleaned.append(label)
    return cleaned


def clean_wiki_category_path(parts: list[str] | None) -> list[str]:
    """清洗、去重、最多保留 3 层目录标签。"""
    cleaned: list[str] = []
    for part in parts or []:
        for label in _clean_part(str(part)):
            if label in cleaned:
                continue
            cleaned.append(label)
            if len(cleaned) >= WIKI_CATEGORY_MAX_DEPTH:
                return cleaned
    return cleaned


def build_wiki_path(page_type: str, category_path: list[str] | None, title: str) -> str:
    """拼可排序的 wiki_path：类型 / 目录 / 标题。"""
    segs = [page_type or "entity"]
    segs.extend(category_path or [])
    segs.append((title or "").strip() or "untitled")
    return "/".join(segs)
