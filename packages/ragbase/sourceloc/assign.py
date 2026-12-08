"""把 Markdown 区间映射到原文 locator（对齐 Go sourceloc/assign.go）。"""

from __future__ import annotations

import html
import re
from typing import Any

from ragbase.sourceloc.align import normalize_markdown, sort_blocks
from ragbase.sourceloc.types import (
    SOURCE_LOCATOR_PDF,
    SOURCE_LOCATOR_QUOTE_MAX,
    SOURCE_LOCATOR_SECTION,
    SOURCE_LOCATOR_SHEET,
    SOURCE_LOCATOR_SLIDE,
    SOURCE_LOCATOR_TEXT,
)

_QUOTE_IMAGE_RE = re.compile(r"!\[[^\]\n]*\]\([^)\n]*\)")
_QUOTE_LINK_RE = re.compile(r"\[([^\]\n]*)\]\([^)\n]*\)")
_QUOTE_TAG_RE = re.compile(r"</?[a-zA-Z][^>\n]*>|<!--.*?-->")
_QUOTE_SPACE_RE = re.compile(r"\s+")


class Index:
    """回答：最终 Markdown 的某段覆盖了原文哪些位置。"""

    def __init__(self, markdown: str, blocks: list[dict]):
        sorted_blocks = [dict(b) for b in blocks]
        sort_blocks(sorted_blocks)
        max_end: list[int] = []
        for k, b in enumerate(sorted_blocks):
            end = int(b["end"])
            if k > 0 and max_end[k - 1] > end:
                end = max_end[k - 1]
            max_end.append(end)
        self.runes = list(markdown)
        self.blocks = sorted_blocks
        self.max_end = max_end

    def locators(self, start: int, end: int) -> list[dict[str, Any]]:
        if end <= start:
            return []
        start = max(start, 0)
        end = min(end, len(self.runes))
        # max_end[k] > start 的第一个 k
        i = 0
        while i < len(self.blocks) and self.max_end[i] <= start:
            i += 1
        out: list[dict[str, Any]] = []
        covered = start
        partial = False
        while i < len(self.blocks) and int(self.blocks[i]["start"]) < end:
            b = self.blocks[i]
            lo = max(int(b["start"]), start)
            hi = min(int(b["end"]), end)
            i += 1
            if hi <= lo:
                continue
            if lo > covered:
                gap = "".join(self.runes[covered:lo])
                if normalize_markdown(full_quote(gap)).text:
                    partial = True
            covered = max(covered, hi)
            quote = full_quote("".join(self.runes[lo:hi]))
            loc = dict(b.get("locator") or {})
            if not quote and loc.get("type") != SOURCE_LOCATOR_PDF:
                continue
            if "bbox" in loc and isinstance(loc["bbox"], list):
                loc["bbox"] = list(loc["bbox"])
            loc["quote"] = quote
            out = append_locator(out, loc)
        if covered < end:
            gap = "".join(self.runes[covered:end])
            if normalize_markdown(full_quote(gap)).text:
                partial = True
        if partial:
            for loc in out:
                loc["partial"] = True
        return out

    def locators_at(self, pos: int) -> list[dict[str, Any]]:
        if pos < 0:
            return []
        i = 0
        while i < len(self.blocks) and self.max_end[i] <= pos:
            i += 1
        out: list[dict[str, Any]] = []
        while i < len(self.blocks) and int(self.blocks[i]["start"]) <= pos:
            b = self.blocks[i]
            i += 1
            if int(b["end"]) > pos:
                loc = dict(b.get("locator") or {})
                if "bbox" in loc and isinstance(loc["bbox"], list):
                    loc["bbox"] = list(loc["bbox"])
                loc["quote"] = ""
                out.append(loc)
        return out


def new_index(markdown: str, blocks: list[dict]) -> Index | None:
    if not blocks:
        return None
    return Index(markdown, blocks)


def append_locator(lst: list[dict[str, Any]], loc: dict[str, Any]) -> list[dict[str, Any]]:
    if lst and _fold_into(lst[-1], loc):
        return lst
    lst.append(dict(loc))
    return lst


def _fold_into(last: dict[str, Any], loc: dict[str, Any]) -> bool:
    if (
        last.get("type") != loc.get("type")
        or bool(last.get("partial")) != bool(loc.get("partial"))
        or last.get("mapping") != loc.get("mapping")
        or last.get("source_hash") != loc.get("source_hash")
        or last.get("source_id") != loc.get("source_id")
    ):
        return False
    typ = loc.get("type")
    if typ == SOURCE_LOCATOR_PDF:
        if last.get("page") != loc.get("page") or last.get("bbox") or loc.get("bbox"):
            return False
    elif typ == SOURCE_LOCATOR_SLIDE:
        if last.get("slide") != loc.get("slide"):
            return False
    elif typ == SOURCE_LOCATOR_SECTION:
        if last.get("section") != loc.get("section"):
            return False
    elif typ == SOURCE_LOCATOR_SHEET:
        if last.get("sheet") != loc.get("sheet"):
            return False
        if int(loc.get("row_start") or 0) > int(last.get("row_end") or 0) + 1:
            return False
        if int(loc.get("row_end") or 0) < int(last.get("row_start") or 0):
            return False
        last["row_start"] = min(int(last.get("row_start") or 0), int(loc.get("row_start") or 0))
        last["row_end"] = max(int(last.get("row_end") or 0), int(loc.get("row_end") or 0))
    elif typ == SOURCE_LOCATOR_TEXT:
        if int(loc.get("start") or 0) > int(last.get("end") or 0) + 2:
            return False
        if int(loc.get("end") or 0) < int(last.get("start") or 0):
            return False
        last["start"] = min(int(last.get("start") or 0), int(loc.get("start") or 0))
        last["end"] = max(int(last.get("end") or 0), int(loc.get("end") or 0))
    else:
        return False
    last["quote"] = _join_quote(last.get("quote") or "", loc.get("quote") or "")
    return True


def merge_locators(a: list[dict], b: list[dict]) -> list[dict]:
    if not b:
        return list(a or [])
    if not a:
        return list(b or [])
    out = [dict(x) for x in a]
    for loc in b:
        if any(_same_locator(have, loc) for have in out):
            continue
        out.append(dict(loc))
    return out


def _same_locator(a: dict, b: dict) -> bool:
    keys = (
        "partial",
        "quote",
        "source_id",
        "source_hash",
        "mapping",
        "type",
        "page",
        "block",
        "slide",
        "sheet",
        "row_start",
        "row_end",
        "start",
        "end",
        "start_ms",
        "end_ms",
        "section",
    )
    for k in keys:
        if a.get(k) != b.get(k):
            return False
    return list(a.get("bbox") or []) == list(b.get("bbox") or [])


def clean_quote(text: str) -> str:
    return _cap_runes(full_quote(text), SOURCE_LOCATOR_QUOTE_MAX)


def full_quote(text: str) -> str:
    text = _QUOTE_IMAGE_RE.sub(" ", text)
    text = _QUOTE_LINK_RE.sub(r"\1", text)
    text = _QUOTE_TAG_RE.sub(" ", text)
    text = html.unescape(text)
    text = _QUOTE_SPACE_RE.sub(" ", text).strip()
    return text


def _join_quote(a: str, b: str) -> str:
    if not a:
        return b
    if not b:
        return a
    return a + " " + b


def _cap_runes(s: str, n: int) -> str:
    if len(s) <= n:
        return s
    return s[:n]
