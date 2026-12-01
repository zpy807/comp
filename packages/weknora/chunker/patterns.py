"""多语言边界正则与优先级（对齐 Go patterns.go）。"""

from __future__ import annotations

import re

from weknora.chunker.types import LangChinese, LangEnglish, LangGerman

PrioFormFeed = 100
PrioNumberedHead = 90
PrioChapterMarker = 85
PrioAllCapsHeading = 70
PrioVisualSep = 60
PrioPageFooter = 50
PrioBlankBlock = 40

MarkdownHeadingPattern = re.compile(r"^(#{1,6})\s+(.+?)(?:[ \t]+#+)?\s*$", re.M)
FormFeedPattern = re.compile(r"\f")
NumberedSectionPattern = re.compile(
    r"^[ \t]*(?:\d+(?:\.\d+){1,3}\.?|(?:\d+|[IVX]{1,5})\.)[ \t]+\S.{0,200}$",
    re.M,
)
AllCapsHeadingPattern = re.compile(
    r"^[ \t]*([A-ZÄÖÜ][A-ZÄÖÜ \-]{3,80}):?\s*$",
    re.M,
)
VisualSeparatorPattern = re.compile(
    r"^[ \t]*(?:-{3,}|={3,}|\*{3,}|_{3,})[ \t]*$",
    re.M,
)
ExcessiveBlanksPattern = re.compile(r"\n{3,}")
PageFooterPattern = re.compile(
    r"^[ \t]*(?:Seite|Page|页码?)\s+\d+(?:\s*(?:von|of|/)\s*\d+)?[ \t]*$",
    re.M | re.I,
)
GermanChapterPattern = re.compile(
    r"^[ \t]*(?:Kapitel|Abschnitt|Teil)\s+(?:[0-9]+|[IVX]{1,5})[\.: ].{0,200}$",
    re.M,
)
EnglishChapterPattern = re.compile(
    r"^[ \t]*(?:Chapter|Section|Part)\s+(?:[0-9]+|[IVX]{1,5})[\.: ].{0,200}$",
    re.M,
)
ChineseChapterPattern = re.compile(
    r"^[ \t]*第[ \t]*[一二三四五六七八九十百千零〇0-9]+[ \t]*(?:章|节|節|部分|篇)[ \t]?.{0,200}$",
    re.M,
)


def SentenceSeparators(lang: str) -> list[str]:
    if lang == LangChinese:
        return ["。", "！", "？", "；", "\n"]
    if lang in (LangGerman, LangEnglish):
        return [". ", "! ", "? ", "; ", "\n"]
    return ["。", "！", "？", "；", ". ", "! ", "? ", "; ", "\n"]


def ChapterPatternsForLangs(langs: list[str] | None) -> list[re.Pattern[str]]:
    if not langs:
        return [GermanChapterPattern, EnglishChapterPattern, ChineseChapterPattern]
    out: list[re.Pattern[str]] = []
    for l in langs:
        if l == LangGerman:
            out.append(GermanChapterPattern)
        elif l == LangEnglish:
            out.append(EnglishChapterPattern)
        elif l == LangChinese:
            out.append(ChineseChapterPattern)
    if not out:
        return [GermanChapterPattern, EnglishChapterPattern, ChineseChapterPattern]
    return out
