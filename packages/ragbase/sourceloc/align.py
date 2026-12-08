"""把原文结构单元对齐到解析出的 Markdown（对齐 Go sourceloc/align.go）。"""

from __future__ import annotations

import html
import bisect
from dataclasses import dataclass
from typing import Iterable

from ragbase.sourceloc.types import Unit, block_dict

ALIGN_MIN_RUNES = 2
ALIGN_INDEX_PREFIX_BYTES = 32
_NUMERIC_SYMBOLS = ".,:/+−-%‰<>=≤≥≠"
_LEFT_BOUNDARY = ".,:/+−-"
_RIGHT_BOUNDARY = ".,:/%‰"


@dataclass
class _Normalized:
    text: str
    pos: list[int]
    end: list[int]


def align(markdown: str, units: Iterable[Unit]) -> list[dict]:
    """完整对齐：只放置能唯一对应到原文结构的单元，未知区间保持未知。"""
    units = list(units)
    norm = normalize_markdown(markdown)
    runes = list(markdown)
    blocks: list[dict] = []
    cursor, floor = 0, 0
    counts: dict[str, int] = {}
    for u in units:
        key = normalize_key(u.text)
        counts[key] = counts.get(key, 0) + 1
    matches = index_normalized_matches(norm.text, counts)

    last_occurrence = [-1] * len(units)
    for i, u in enumerate(units):
        key = normalize_key(u.text)
        if _rune_count(key) < ALIGN_MIN_RUNES:
            continue
        positions = matches.get(key) or []
        if len(positions) != counts[key]:
            continue
        last_occurrence[i] = positions[-1]

    suffix_min_last = [-1] * (len(units) + 1)
    for i in range(len(units) - 1, -1, -1):
        m = suffix_min_last[i + 1]
        if last_occurrence[i] >= 0 and (m < 0 or last_occurrence[i] < m):
            m = last_occurrence[i]
        suffix_min_last[i] = m

    for i, u in enumerate(units):
        key = normalize_key(u.text)
        if _rune_count(key) < ALIGN_MIN_RUNES:
            continue
        positions = matches.get(key) or []
        if len(positions) != counts[key]:
            continue
        match_index = bisect.bisect_left(positions, cursor)
        if match_index == len(positions):
            continue
        at = positions[match_index]
        # normalized 文本按字符索引（Go 侧是 UTF-8 字节；投影后等价）
        end_byte = at + len(key)
        nxt = suffix_min_last[i + 1]
        if nxt >= cursor and nxt < end_byte:
            continue
        start = line_lead_start(runes, norm.pos[at], floor)
        end = norm.end[end_byte - 1]
        if end_byte == len(norm.text):
            end = len(runes)
        else:
            next_pos = norm.pos[end_byte]
            lead = next_pos
            while lead > 0 and runes[lead - 1] != "\n":
                lead -= 1
            if lead >= end:
                end = lead
        loc = dict(u.locator)
        loc["mapping"] = "exact"
        blocks.append(block_dict(start, end, loc))
        cursor, floor = end_byte, end
    return blocks


def index_normalized_matches(text: str, counts: dict[str, int]) -> dict[str, list[int]]:
    long: dict[str, list[str]] = {}
    short: dict[str, list[str]] = {}
    for key in counts:
        if _rune_count(key) < ALIGN_MIN_RUNES:
            continue
        if len(key.encode("utf-8")) >= ALIGN_INDEX_PREFIX_BYTES:
            # Go 用字节前缀；Python 用 UTF-8 字节切片后解码
            prefix = key.encode("utf-8")[:ALIGN_INDEX_PREFIX_BYTES].decode("utf-8", errors="ignore")
            # 若截断破坏字符，退回字符前缀以保证可查找
            if not key.startswith(prefix):
                prefix = key[:ALIGN_INDEX_PREFIX_BYTES]
            long.setdefault(prefix, []).append(key)
            continue
        first = key[0] if key else ""
        short.setdefault(first, []).append(key)

    matches: dict[str, list[int]] = {}
    # 按字符扫描；与 Go UTF-8 字节扫描语义等价（normalized 文本几乎全是 BMP）
    i = 0
    while i < len(text):
        first = text[i]
        for key in short.get(first, []):
            if text.startswith(key, i) and normalized_boundary_ok(text, i, key):
                matches.setdefault(key, []).append(i)
        # long keys：用字符前缀近似字节前缀
        for prefix, keys in long.items():
            if text.startswith(prefix, i):
                for key in keys:
                    if text.startswith(key, i) and normalized_boundary_ok(text, i, key):
                        matches.setdefault(key, []).append(i)
        i += 1
    return matches


def normalized_boundary_ok(text: str, at: int, key: str) -> bool:
    first = key[0]
    last = key[-1]
    before = text[at - 1] if at > 0 else ""
    after = text[at + len(key)] if at + len(key) < len(text) else ""
    left = first.isdigit() and (before.isdigit() or before in _LEFT_BOUNDARY)
    right = last.isdigit() and (after.isdigit() or after in _RIGHT_BOUNDARY)
    return not left and not right


def line_lead_start(runes: list[str], pos: int, floor: int) -> int:
    max_lead = 16
    start = pos
    while start > floor and runes[start - 1] != "\n":
        if pos - start >= max_lead or runes[start - 1].isalpha():
            return pos
        start -= 1
    return start


def normalize_markdown(markdown: str) -> _Normalized:
    buf: list[str] = []
    pos: list[int] = []
    ends: list[int] = []
    runes = list(markdown)

    def emit(r: str, start: int, end: int) -> None:
        buf.append(r)
        pos.append(start)
        ends.append(end)

    i = 0
    while i < len(runes):
        r = runes[i]
        if r == "<" and i + 1 < len(runes) and (
            _is_ascii_letter(runes[i + 1]) or runes[i + 1] in "/!"
        ):
            end = _index_rune(runes, ">", i + 1, 4096)
            if end > 0:
                i = end
                i += 1
                continue
        if r == "]" and i + 1 < len(runes) and runes[i + 1] == "(":
            end = _index_rune(runes, ")", i + 2, 1 << 20)
            if end > 0:
                i = end
                i += 1
                continue
        if r == "&":
            end = _index_rune(runes, ";", i + 1, 32)
            if end > 0:
                raw = "".join(runes[i : end + 1])
                decoded = html.unescape(raw)
                if decoded != raw:
                    context = [" "]
                    if i > 0:
                        context[0] = runes[i - 1]
                    context.extend(list(decoded))
                    context.append(" ")
                    if end + 1 < len(runes):
                        context[-1] = runes[end + 1]
                    for j in range(1, len(context) - 1):
                        nr = match_rune(context, j)
                        if nr is not None:
                            emit(nr, i, end + 1)
                    i = end
                    i += 1
                    continue
        nr = match_rune(runes, i)
        if nr is not None:
            emit(nr, i, i + 1)
        i += 1
    return _Normalized(text="".join(buf), pos=pos, end=ends)


def normalize_key(text: str) -> str:
    runes = list(text)
    out: list[str] = []
    for i in range(len(runes)):
        nr = match_rune(runes, i)
        if nr is not None:
            out.append(nr)
    return "".join(out)


def match_rune(rs: list[str], i: int) -> str | None:
    r = rs[i]
    code = ord(r)
    if 0xFF01 <= code <= 0xFF5E:
        r = chr(code - 0xFEE0)
    if r not in _NUMERIC_SYMBOLS:
        return fold_rune(r)
    before, after = i - 1, i + 1
    while before >= 0 and rs[before] in " \t":
        before -= 1
    while after < len(rs) and rs[after] in " \t":
        after += 1
    prev_digit = before >= 0 and rs[before].isdigit()
    next_digit = after < len(rs) and rs[after].isdigit()
    keep = (
        (r in ".,/:" and prev_digit and next_digit)
        or (r in "-+−" and next_digit)
        or (r in "%‰" and prev_digit)
        or r in "<>=≤≥≠"
    )
    if keep:
        return "-" if r == "−" else r
    return fold_rune(r)


def fold_rune(r: str) -> str | None:
    code = ord(r)
    if 0xFF01 <= code <= 0xFF5E:
        r = chr(code - 0xFEE0)
    if not (r.isalpha() or r.isdigit()):
        return None
    return r.lower()


def sort_blocks(blocks: list[dict]) -> None:
    blocks.sort(key=lambda b: int(b.get("start") or 0))


def _is_ascii_letter(r: str) -> bool:
    return ("a" <= r <= "z") or ("A" <= r <= "Z")


def _index_rune(runes: list[str], r: str, frm: int, limit: int) -> int:
    end = min(len(runes), frm + limit)
    for i in range(frm, end):
        if runes[i] == r:
            return i
        if runes[i] == "\n" and i + 1 < len(runes) and runes[i + 1] == "\n":
            return -1
    return -1


def _rune_count(s: str) -> int:
    return len(s)
