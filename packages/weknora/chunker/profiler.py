"""文档画像：扫一遍结构信号，决定走哪条分块链（对齐 Go profiler.go）。"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional

from weknora.chunker.fenced_code import MarkdownFence
from weknora.chunker.patterns import (
    AllCapsHeadingPattern,
    ChineseChapterPattern,
    EnglishChapterPattern,
    GermanChapterPattern,
    MarkdownHeadingPattern,
    NumberedSectionPattern,
    PageFooterPattern,
    VisualSeparatorPattern,
)
from weknora.chunker.tokens import DetectLanguage
from weknora.chunker.types import (
    LangChinese,
    LangEnglish,
    LangGerman,
    LangMixed,
    TierHeading,
    TierHeuristic,
    TierLegacy,
)


@dataclass
class DocProfile:
    total_chars: int = 0
    total_lines: int = 0
    avg_line_len: float = 0.0
    std_line_len: float = 0.0
    md_heading_counts: dict[int, int] = field(default_factory=dict)
    md_heading_total: int = 0
    numbered_section_count: int = 0
    all_caps_short_line_count: int = 0
    blank_paragraph_breaks: int = 0
    form_feed_count: int = 0
    visual_sep_count: int = 0
    german_chapter_count: int = 0
    english_chapter_count: int = 0
    chinese_chapter_count: int = 0
    repeated_footer_count: int = 0
    has_tables: bool = False
    has_code: bool = False
    code_ratio: float = 0.0
    detected_langs: list[str] = field(default_factory=list)

    def HeadingDensity(self) -> float:
        if self.total_lines == 0:
            return 0.0
        return float(self.md_heading_total) / float(self.total_lines)

    def DominantHeadingLevel(self) -> int:
        if self.md_heading_total == 0:
            return 0
        for level in range(1, 7):
            if self.md_heading_counts.get(level, 0) >= 3:
                return level
        for level in range(6, 0, -1):
            if self.md_heading_counts.get(level, 0) > 0:
                return level
        return 0

    def HeuristicMarkerTotal(self) -> int:
        return (
            self.numbered_section_count
            + self.german_chapter_count
            + self.english_chapter_count
            + self.chinese_chapter_count
            + self.all_caps_short_line_count
            + self.visual_sep_count
            + self.form_feed_count
        )

    def to_dict(self) -> dict:
        return {
            "total_chars": self.total_chars,
            "total_lines": self.total_lines,
            "avg_line_len": self.avg_line_len,
            "std_line_len": self.std_line_len,
            "md_heading_counts": {str(k): v for k, v in self.md_heading_counts.items()},
            "md_heading_total": self.md_heading_total,
            "numbered_section_count": self.numbered_section_count,
            "all_caps_short_line_count": self.all_caps_short_line_count,
            "blank_paragraph_breaks": self.blank_paragraph_breaks,
            "form_feed_count": self.form_feed_count,
            "visual_sep_count": self.visual_sep_count,
            "german_chapter_count": self.german_chapter_count,
            "english_chapter_count": self.english_chapter_count,
            "chinese_chapter_count": self.chinese_chapter_count,
            "repeated_footer_count": self.repeated_footer_count,
            "has_tables": self.has_tables,
            "has_code": self.has_code,
            "code_ratio": self.code_ratio,
            "detected_langs": list(self.detected_langs),
        }


def ProfileDocument(text: str) -> DocProfile:
    p = DocProfile(md_heading_counts={})
    if not text:
        return p

    p.total_chars = len(text)
    p.form_feed_count = text.count("\f")

    line_count = 0
    squared_deviations = 0.0
    fence = MarkdownFence()
    code_chars = 0
    for line in text.split("\n"):
        p.total_lines += 1
        trimmed = line.strip()
        code, delimiter = fence.consume(line)
        if code:
            p.has_code = True
            if not delimiter:
                code_chars += len(line)
            continue

        length = float(len(line))
        line_count += 1
        delta = length - p.avg_line_len
        p.avg_line_len += delta / float(line_count)
        squared_deviations += delta * (length - p.avg_line_len)

        if _match_heading(line, p.md_heading_counts):
            p.md_heading_total += 1
            continue
        if NumberedSectionPattern.match(line):
            p.numbered_section_count += 1
        if GermanChapterPattern.match(line):
            p.german_chapter_count += 1
        if EnglishChapterPattern.match(line):
            p.english_chapter_count += 1
        if ChineseChapterPattern.match(line):
            p.chinese_chapter_count += 1
        if AllCapsHeadingPattern.match(line):
            p.all_caps_short_line_count += 1
        if VisualSeparatorPattern.match(line):
            p.visual_sep_count += 1
        if PageFooterPattern.match(line):
            p.repeated_footer_count += 1
        if trimmed.startswith("|") and trimmed.endswith("|"):
            p.has_tables = True

    if line_count > 0:
        p.std_line_len = math.sqrt(squared_deviations / float(line_count))
    if p.total_chars > 0:
        p.code_ratio = float(code_chars) / float(p.total_chars)

    p.blank_paragraph_breaks = text.count("\n\n\n")

    sample = text[:4096] if len(text) > 4096 else text
    lang = DetectLanguage(sample)
    p.detected_langs = [lang]
    if lang == LangMixed:
        p.detected_langs = [LangEnglish, LangGerman, LangChinese]
    return p


def _match_heading(line: str, counts: dict[int, int]) -> bool:
    m = MarkdownHeadingPattern.match(line)
    if not m:
        return False
    level = len(m.group(1))
    if level < 1 or level > 6:
        return False
    counts[level] = counts.get(level, 0) + 1
    return True


def SelectStrategy(p: Optional[DocProfile]) -> list[str]:
    if p is None:
        return [TierLegacy]
    chain: list[str] = []
    if (
        p.md_heading_total >= 3
        and p.HeadingDensity() > 0.005
        and p.DominantHeadingLevel() > 0
    ):
        chain.append(TierHeading)
    if (
        p.HeuristicMarkerTotal() >= 5
        or p.form_feed_count > 0
        or (p.german_chapter_count + p.english_chapter_count + p.chinese_chapter_count) > 0
    ):
        chain.append(TierHeuristic)
    chain.append(TierLegacy)
    return chain
