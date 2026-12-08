"""对照 searchutil BuildContentSignature / JoinChunkContent / AppendWith*Overlap。"""

from __future__ import annotations

import hashlib

_MIN_OVERLAP_RUNES = 12
_DEFAULT_SEARCH_SPAN = 400


def rune_len(text: str) -> int:
    return len(text or "")


def build_content_signature(content: str) -> str:
    c = " ".join((content or "").lower().split())
    if not c:
        return ""
    return hashlib.md5(c.encode("utf-8")).hexdigest()


def contains_chunk_content(container: str, contained: str) -> bool:
    """对照 ContainsChunkContent：完整正文包含；过短子串不当作包含。"""
    if not container or not contained:
        return False
    if container == contained:
        return True
    return len(contained) >= _MIN_OVERLAP_RUNES and contained in container


def _index_runes(haystack: str, needle: str, max_start: int) -> int:
    if not needle or len(needle) > len(haystack):
        return -1
    limit = len(haystack) - len(needle)
    if max_start < limit:
        limit = max_start
    for i in range(limit + 1):
        if haystack[i : i + len(needle)] == needle:
            return i
    return -1


def append_with_exact_overlap(acc: str, nxt: str, overlap: int) -> tuple[str, bool]:
    """对照 AppendWithExactOverlap：坐标可信时按精确重叠裁剪。"""
    if not acc:
        return nxt or "", True
    if not nxt:
        return acc, True
    if overlap < 0:
        return "", False
    if overlap == 0:
        return acc + nxt, True
    if overlap > len(acc) or overlap > len(nxt):
        return "", False
    if acc[-overlap:] != nxt[:overlap]:
        return "", False
    return acc + nxt[overlap:], True


def append_with_overlap(acc: str, nxt: str, position_overlap: int) -> str:
    """对照 AppendWithOverlap：按文本搜索重叠；位置仅估窗口。"""
    if not acc:
        return nxt or ""
    if not nxt:
        return acc
    if position_overlap <= 0:
        return acc + nxt

    span = int(position_overlap)
    max_k = min(len(acc), len(nxt))
    cap = max(span * 3, _DEFAULT_SEARCH_SPAN)
    if max_k > cap:
        max_k = cap
    head_slack = max(span * 2, 320)

    for k in range(max_k, _MIN_OVERLAP_RUNES - 1, -1):
        needle = acc[-k:]
        pos = _index_runes(nxt, needle, head_slack)
        if pos >= 0:
            return acc + nxt[pos + k :]
    return acc + nxt


def append_trusted_content(acc: str, nxt: str, position_overlap: int) -> str:
    """对照 appendTrustedContent。"""
    merged, ok = append_with_exact_overlap(acc, nxt, position_overlap)
    if ok:
        return merged
    return append_with_overlap(acc, nxt, position_overlap)


def join_chunk_content(acc: str, nxt: str, separator: str = "\n\n") -> str:
    """对照 JoinChunkContent。"""
    if not acc:
        return nxt or ""
    if not nxt:
        return acc
    if contains_chunk_content(acc, nxt):
        return acc
    if contains_chunk_content(nxt, acc):
        return nxt

    # 只在有界后缀/前缀窗口里找重叠
    acc_window = acc[-_DEFAULT_SEARCH_SPAN:] if len(acc) > _DEFAULT_SEARCH_SPAN else acc
    nxt_window = nxt[:_DEFAULT_SEARCH_SPAN] if len(nxt) > _DEFAULT_SEARCH_SPAN else nxt
    max_overlap = min(len(acc_window), len(nxt_window))
    for overlap in range(max_overlap, _MIN_OVERLAP_RUNES - 1, -1):
        if acc_window[-overlap:] == nxt_window[:overlap]:
            return acc + nxt[overlap:]
    return f"{acc}{separator}{nxt}"
