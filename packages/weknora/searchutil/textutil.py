"""对照 WeKnora searchutil/textutil.go：分词与重叠系数。"""

from __future__ import annotations

import re
import unicodedata

_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def _contains_chinese(text: str) -> bool:
    return bool(_CJK_RE.search(text or ""))


def _is_all_punct(word: str) -> bool:
    for ch in word or "":
        if not (
            unicodedata.category(ch).startswith("P")
            or ch.isspace()
            or unicodedata.category(ch).startswith("S")
        ):
            return False
    return bool(word)


def _rune_len(word: str) -> int:
    return len(word or "")


def tokenize_simple(text: str) -> set[str]:
    """对照 TokenizeSimple：小写 token 集，rune 长度 > 1。"""
    raw = (text or "").lower().strip()
    if not raw:
        return set()

    if _contains_chinese(raw):
        words: list[str] = []
        try:
            import jieba  # type: ignore

            words = [w.strip() for w in jieba.cut_for_search(raw, True) if w and w.strip()]
        except Exception:
            words = []
        if not words:
            words = re.findall(r"[\u4e00-\u9fff]{2,}|[a-z0-9_]{2,}", raw)
    else:
        words = raw.split()

    out: set[str] = set()
    for w in words:
        w = w.strip()
        if _rune_len(w) > 1 and not _is_all_punct(w):
            out.add(w)
    return out


def normalize_content(text: str) -> str:
    """对照 NormalizeContent。"""
    c = (text or "").lower().strip()
    if not c:
        return ""
    return " ".join(c.split())


def is_content_contained(normalized_short: str, normalized_long: str) -> bool:
    """对照 IsContentContained；输入须已 normalize。"""
    if not normalized_short or not normalized_long:
        return False
    if len(normalized_short) > len(normalized_long):
        return False
    return normalized_short in normalized_long


def token_overlap_ratio(tok_a: set[str], tok_b: set[str]) -> float:
    """对照 TokenOverlapRatio：|交集| / |较小集|。"""
    if not tok_a or not tok_b:
        return 0.0
    small, large = tok_a, tok_b
    if len(tok_a) > len(tok_b):
        small, large = tok_b, tok_a
    inter = sum(1 for k in small if k in large)
    return inter / len(small)


def shorter_only_fraction(short: set[str], long: set[str]) -> float:
    """对照 shorterOnlyFraction。"""
    if not short:
        return 1.0
    only = sum(1 for tok in short if tok not in long)
    return only / len(short)