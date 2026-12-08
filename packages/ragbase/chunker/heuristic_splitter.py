"""启发式边界分块 Tier 2（对齐 Go heuristic_splitter.go）。"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from ragbase.chunker.patterns import (
    AllCapsHeadingPattern,
    ChapterPatternsForLangs,
    ExcessiveBlanksPattern,
    NumberedSectionPattern,
    PageFooterPattern,
    PrioAllCapsHeading,
    PrioBlankBlock,
    PrioChapterMarker,
    PrioFormFeed,
    PrioNumberedHead,
    PrioPageFooter,
    PrioVisualSep,
    VisualSeparatorPattern,
)
from ragbase.chunker.profiler import DocProfile
from ragbase.chunker.types import Chunk, SplitterConfig

# 受保护区间：表格/代码/公式等，边界落在内部要丢掉
_PROTECTED_PATTERNS = [
    re.compile(r"\$\$.*?\$\$", re.S),
    re.compile(r"!\[[^\]\n]{0,200}\]\([^)\n]{1,500}\)"),
    re.compile(r"\[[^\]\n]{1,200}\]\([^)\n]{1,500}\)"),
    re.compile(
        r"[ ]*(?:\|[^|\n]*)+\|[\r\n]+\s*(?:\|\s*:?-{3,}:?\s*)+\|[\r\n]+",
        re.M,
    ),
    re.compile(r"[ ]*(?:\|[^|\n]*)+\|[\r\n]+", re.M),
    re.compile(r"```(?:\w+)?[\r\n].*?```", re.S),
    re.compile(r"`[^`\r\n]+`"),
]


@dataclass
class _Boundary:
    rune_start: int
    priority: int = 0


@dataclass
class _Span:
    start: int
    end: int


def split_by_heuristics_impl(
    text: str, cfg: SplitterConfig, _profile: Optional[DocProfile]
) -> list[Chunk]:
    from ragbase.chunker.splitter import SplitText

    if not text:
        return []
    total = len(text)
    if total <= cfg.chunk_size:
        return SplitText(text, cfg)

    bounds = _find_heuristic_boundaries(text, cfg.languages)
    prot = _protected_spans(text)
    if prot:
        bounds = _drop_bounds_inside_spans(bounds, prot)
    if not bounds:
        return SplitText(text, cfg)

    bounds.append(_Boundary(rune_start=total))
    if bounds[0].rune_start != 0:
        bounds = [_Boundary(rune_start=0)] + bounds

    out: list[Chunk] = []
    seq = 0
    chunk_start = bounds[0].rune_start
    cur_end = chunk_start
    min_chunk = max(cfg.chunk_size // 4, 50)

    for i in range(1, len(bounds)):
        next_end = bounds[i].rune_start
        block_len = next_end - cur_end

        if block_len > cfg.chunk_size:
            if cur_end - chunk_start > 0:
                out, seq = _append_chunk(out, text, chunk_start, cur_end, seq)
                chunk_start = cur_end
            out, seq = _append_oversize(out, text, cur_end, next_end, cfg, seq)
            cur_end = next_end
            chunk_start = next_end
            continue

        accumulated = next_end - chunk_start
        if accumulated > cfg.chunk_size and cur_end - chunk_start >= min_chunk:
            out, seq = _append_chunk(out, text, chunk_start, cur_end, seq)
            chunk_start = _apply_overlap_aligned(text, cur_end, cfg.chunk_overlap, bounds)
        cur_end = next_end

    if cur_end > chunk_start:
        out, seq = _append_chunk(out, text, chunk_start, cur_end, seq)
    return out


def _find_heuristic_boundaries(text: str, langs: list[str] | None) -> list[_Boundary]:
    bounds: list[_Boundary] = []
    for idx in _all_rune_indices(text, "\f"):
        bounds.append(_Boundary(rune_start=idx, priority=PrioFormFeed))

    lines = text.split("\n")
    chapter_patterns = ChapterPatternsForLangs(langs)
    pos = 0
    in_fence = False
    for i, line in enumerate(lines):
        trimmed = line.strip()
        if trimmed.startswith("```"):
            in_fence = not in_fence
        elif not in_fence:
            rune_start = pos
            added = False
            for pat in chapter_patterns:
                if pat.match(line):
                    bounds.append(
                        _Boundary(rune_start=rune_start, priority=PrioChapterMarker)
                    )
                    added = True
                    break
            if not added and NumberedSectionPattern.match(line):
                bounds.append(
                    _Boundary(rune_start=rune_start, priority=PrioNumberedHead)
                )
                added = True
            if not added and AllCapsHeadingPattern.match(line):
                bounds.append(
                    _Boundary(rune_start=rune_start, priority=PrioAllCapsHeading)
                )
                added = True
            if not added and VisualSeparatorPattern.match(line):
                bounds.append(_Boundary(rune_start=rune_start, priority=PrioVisualSep))
                added = True
            if not added and PageFooterPattern.match(line):
                bounds.append(_Boundary(rune_start=rune_start, priority=PrioPageFooter))
        pos += len(line)
        if i < len(lines) - 1:
            pos += 1

    byte_pos = rune_pos = 0
    for m in ExcessiveBlanksPattern.finditer(text):
        rune_pos += len(text[byte_pos : m.end()])
        byte_pos = m.end()
        bounds.append(_Boundary(rune_start=rune_pos, priority=PrioBlankBlock))

    if not bounds:
        return []

    bounds.sort(key=lambda b: (b.rune_start, -b.priority))
    deduped: list[_Boundary] = []
    prev = -1
    for b in bounds:
        if b.rune_start != prev:
            deduped.append(b)
            prev = b.rune_start
    return deduped


def _protected_spans(text: str) -> list[_Span]:
    matches: list[tuple[int, int]] = []
    for pat in _PROTECTED_PATTERNS:
        for m in pat.finditer(text):
            if m.end() > m.start():
                matches.append((m.start(), m.end()))
    if not matches:
        return []
    matches.sort(key=lambda x: (x[0], -x[1]))
    result: list[_Span] = []
    last_end = 0
    for start, end in matches:
        if start >= last_end:
            result.append(_Span(start=start, end=end))
            last_end = end
    return result


def _drop_bounds_inside_spans(
    bounds: list[_Boundary], spans: list[_Span]
) -> list[_Boundary]:
    if not spans:
        return bounds
    out: list[_Boundary] = []
    for b in bounds:
        drop = False
        for s in spans:
            if s.start >= b.rune_start:
                break
            if b.rune_start < s.end:
                drop = True
                break
        if not drop:
            out.append(b)
    return out


def _all_rune_indices(text: str, needle: str) -> list[int]:
    if not needle:
        return []
    out: list[int] = []
    for i, ch in enumerate(text):
        if ch == needle:
            out.append(i)
    return out


def _append_chunk(
    out: list[Chunk], text: str, start: int, end: int, seq: int
) -> tuple[list[Chunk], int]:
    if end <= start:
        return out, seq
    raw = text[start:end]
    if not raw.strip():
        return out, seq
    out.append(Chunk(content=raw, seq=seq, start=start, end=end))
    return out, seq + 1


def _append_oversize(
    out: list[Chunk],
    text: str,
    start: int,
    end: int,
    cfg: SplitterConfig,
    seq: int,
) -> tuple[list[Chunk], int]:
    from ragbase.chunker.splitter import SplitText

    if end <= start:
        return out, seq
    subs = SplitText(text[start:end], cfg)
    for s in subs:
        out.append(
            Chunk(
                content=s.content,
                seq=seq,
                start=start + s.start,
                end=start + s.end,
            )
        )
        seq += 1
    return out, seq


def _apply_overlap_aligned(
    text: str, cur_end: int, overlap: int, bounds: list[_Boundary]
) -> int:
    if overlap <= 0:
        return cur_end
    target = max(cur_end - overlap, 0)
    window_start = max(cur_end - 2 * overlap, 0)

    # 找 < cur_end 的最近边界
    idx = -1
    for i, b in enumerate(bounds):
        if b.rune_start >= cur_end:
            break
        idx = i
    if idx >= 0 and bounds[idx].rune_start >= window_start:
        return bounds[idx].rune_start

    i = target
    while i > window_start and i < len(text):
        if text[i] == "\n":
            return i + 1
        i -= 1
    return target
