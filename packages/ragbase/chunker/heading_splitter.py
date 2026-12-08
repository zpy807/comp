"""标题感知分块 Tier 1（对齐 Go heading_splitter.go）。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from ragbase.chunker.fenced_code import MarkdownFence
from ragbase.chunker.heading_hierarchy import HeadingHierarchy, NewHeadingHierarchy
from ragbase.chunker.patterns import MarkdownHeadingPattern
from ragbase.chunker.profiler import DocProfile, ProfileDocument
from ragbase.chunker.types import Chunk, SplitterConfig


@dataclass
class _HeadingBoundary:
    rune_start: int
    line: str = ""


@dataclass
class _SectionBreadcrumb:
    rune_start: int
    breadcrumb: str


def split_by_headings_impl(
    text: str, cfg: SplitterConfig, profile: Optional[DocProfile]
) -> list[Chunk]:
    from ragbase.chunker.splitter import SplitText

    if not text:
        return []
    if profile is None:
        profile = ProfileDocument(text)
    primary_level = profile.DominantHeadingLevel()
    if primary_level == 0:
        return SplitText(text, cfg)

    bounds = _find_heading_boundaries(text, primary_level)
    if len(bounds) <= 1:
        return SplitText(text, cfg)

    hierarchy = NewHeadingHierarchy()
    out: list[Chunk] = []
    seq = 0

    for i, b in enumerate(bounds):
        end_rune = len(text) if i + 1 >= len(bounds) else bounds[i + 1].rune_start
        if b.line:
            hierarchy.Observe(b.line)
        breadcrumb = hierarchy.BreadcrumbWithHashes()
        section_start = hierarchy.copy()
        _observe_sub_headings(text[b.rune_start : end_rune], primary_level, hierarchy)

        section_content = text[b.rune_start : end_rune]
        sec_len = len(section_content)
        if sec_len == 0:
            continue

        bc_len = len(breadcrumb)
        if bc_len + 2 + sec_len <= cfg.chunk_size:
            out.append(
                Chunk(
                    content=section_content,
                    context_header=breadcrumb,
                    seq=seq,
                    start=b.rune_start,
                    end=end_rune,
                )
            )
            seq += 1
            continue

        sub_breadcrumbs = _section_breadcrumbs(
            section_content, primary_level, section_start
        )
        sub_chunks = SplitText(section_content, cfg)
        for sub in sub_chunks:
            out.append(
                Chunk(
                    content=sub.content,
                    context_header=_breadcrumb_at_offset(
                        sub_breadcrumbs, sub.start, breadcrumb
                    ),
                    seq=seq,
                    start=b.rune_start + sub.start,
                    end=b.rune_start + sub.end,
                )
            )
            seq += 1

    return _coalesce_tiny_chunks(out, cfg.chunk_size)


def _coalesce_tiny_chunks(inp: list[Chunk], chunk_size: int) -> list[Chunk]:
    if len(inp) <= 1 or chunk_size <= 0:
        return inp
    target = max(chunk_size // 2, 200)
    out: list[Chunk] = []
    cur = inp[0]
    cur_len = len(cur.content)
    for i in range(1, len(inp)):
        nxt = inp[i]
        next_len = len(nxt.content)
        shared = _common_heading_prefix(cur.context_header, nxt.context_header)
        if (
            shared
            and cur.end == nxt.start
            and cur_len < target
            and cur_len + next_len <= chunk_size
        ):
            cur = Chunk(
                content=cur.content + nxt.content,
                context_header=shared,
                seq=cur.seq,
                start=cur.start,
                end=nxt.end,
            )
            cur_len += next_len
            continue
        out.append(cur)
        cur = nxt
        cur_len = next_len
    out.append(cur)
    for i, c in enumerate(out):
        c.seq = i
    return out


def _common_heading_prefix(a: str, b: str) -> str:
    if a == b:
        return a
    la = a.split("\n")
    lb = b.split("\n")
    n = min(len(la), len(lb))
    common = 0
    for i in range(n):
        if la[i] != lb[i]:
            break
        common = i + 1
    if common == 0:
        return ""
    return "\n".join(la[:common])


def _find_heading_boundaries(text: str, primary_level: int) -> list[_HeadingBoundary]:
    bounds = [_HeadingBoundary(rune_start=0)]
    if not text:
        return bounds
    pos = 0
    fence = MarkdownFence()
    lines = text.split("\n")
    for i, line in enumerate(lines):
        code, _ = fence.consume(line)
        if not code:
            m = MarkdownHeadingPattern.match(line)
            if m:
                level = len(m.group(1))
                if 1 <= level <= primary_level and pos > 0:
                    bounds.append(_HeadingBoundary(rune_start=pos, line=line))
                if 1 <= level <= primary_level and pos == 0:
                    bounds[0].line = line
        pos += len(line)
        if i < len(lines) - 1:
            pos += 1
    return bounds


def _observe_sub_headings(
    section: str, primary_level: int, h: HeadingHierarchy
) -> None:
    if not section:
        return
    fence = MarkdownFence()
    for line in section.split("\n"):
        code, _ = fence.consume(line)
        if code:
            continue
        m = MarkdownHeadingPattern.match(line)
        if not m:
            continue
        level = len(m.group(1))
        if level > primary_level:
            h.Observe(line)


def _section_breadcrumbs(
    section: str, primary_level: int, seed: HeadingHierarchy
) -> list[_SectionBreadcrumb]:
    h = seed.copy()
    result = [_SectionBreadcrumb(rune_start=0, breadcrumb=h.BreadcrumbWithHashes())]
    pos = 0
    fence = MarkdownFence()
    lines = section.split("\n")
    for i, line in enumerate(lines):
        code, _ = fence.consume(line)
        if not code:
            m = MarkdownHeadingPattern.match(line)
            if m and len(m.group(1)) > primary_level:
                h.Observe(line)
                result.append(
                    _SectionBreadcrumb(
                        rune_start=pos, breadcrumb=h.BreadcrumbWithHashes()
                    )
                )
        pos += len(line)
        if i < len(lines) - 1:
            pos += 1
    return result


def _breadcrumb_at_offset(
    bcs: list[_SectionBreadcrumb], offset: int, fallback: str
) -> str:
    bc = fallback
    for e in bcs:
        if e.rune_start > offset:
            break
        bc = e.breadcrumb
    return bc
