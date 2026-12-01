"""从 Markdown 正文解析 [[slug]] / [[slug|标题]] 出链。"""

from __future__ import annotations

import re

# 对齐 Go wikiLinkRE：[[slug]] 或 [[slug|display]]
_WIKI_LINK_RE = re.compile(r"\[\[([^\[\]\|\s]+)(?:\|([^\]]+))?\]\]")

# 粗略跳过围栏代码块与行内代码里的链接
_FENCE_RE = re.compile(r"```[\s\S]*?```")
_INLINE_CODE_RE = re.compile(r"`[^`]+`")


def _masked_ranges(content: str) -> list[tuple[int, int]]:
    ranges: list[tuple[int, int]] = []
    for rx in (_FENCE_RE, _INLINE_CODE_RE):
        for m in rx.finditer(content or ""):
            ranges.append((m.start(), m.end()))
    ranges.sort()
    return ranges


def _in_range(pos: int, ranges: list[tuple[int, int]]) -> bool:
    for start, end in ranges:
        if start <= pos < end:
            return True
        if start > pos:
            break
    return False


def extract_out_links(content: str) -> list[str]:
    """扫描正文，返回去重后的出链 slug 列表。"""
    text = content or ""
    masked = _masked_ranges(text)
    seen: set[str] = set()
    links: list[str] = []
    for m in _WIKI_LINK_RE.finditer(text):
        if _in_range(m.start(), masked):
            continue
        slug = (m.group(1) or "").strip()
        if not slug or slug in seen:
            continue
        seen.add(slug)
        links.append(slug)
    return links


def rewrite_slug_in_content(content: str, old_slug: str, new_slug: str) -> str:
    """把正文里指向 old_slug 的 wiki 链接改成 new_slug。"""
    if not content or not old_slug or old_slug == new_slug:
        return content or ""

    def _repl(m: re.Match[str]) -> str:
        slug = (m.group(1) or "").strip()
        if slug != old_slug:
            return m.group(0)
        disp = m.group(2)
        if disp is not None:
            return f"[[{new_slug}|{disp}]]"
        return f"[[{new_slug}]]"

    return _WIKI_LINK_RE.sub(_repl, content)
