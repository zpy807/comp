"""分词与集合工具：对齐 metric/common.go。"""

from __future__ import annotations

import re
from typing import Callable, Hashable, Iterable, TypeVar

T = TypeVar("T", bound=Hashable)
Y = TypeVar("Y")

# 中文块 / 英文数字标点块 / 其它标点
_WORD_TOKEN_PATTERN = re.compile(
    r"([\u4e00-\u9fff]+)|([a-zA-Z0-9_.,!?]+)|([^\w\s\u4e00-\u9fff])",
    re.UNICODE,
)


def split_sentences(text: str) -> list[str]:
    """按中文句号或英文句点切句，丢掉空段。"""
    if not text:
        return []
    parts = re.split(r"[。\.]", text)
    return [p.strip() for p in parts if p.strip()]


def _cut_chinese(block: str) -> list[str]:
    """中文分词：有 jieba 就用 jieba，没有就按字切（ASCII 单测不受影响）。"""
    try:
        import jieba  # type: ignore

        return list(jieba.cut(block, HMM=True))
    except Exception:
        return list(block)


def split_into_words(sentences: list[str]) -> list[str]:
    tokens: list[str] = []
    for text in sentences:
        for m in _WORD_TOKEN_PATTERN.finditer(text):
            chinese, english, punct = m.group(1), m.group(2), m.group(3)
            if chinese:
                tokens.extend(_cut_chinese(chinese))
            elif english:
                tokens.extend(english.split())
            elif punct:
                tokens.append(punct)
    return tokens


def to_set(li: Iterable[T]) -> dict[T, None]:
    return {v: None for v in li}


def slice_map(li: list[T], fn: Callable[[T], Y]) -> list[Y]:
    return [fn(x) for x in li]


def hit(li: list[T], s: dict[T, None]) -> int:
    """去重命中：同一个 ID 只算一次。"""
    count = 0
    counted: dict[T, None] = {}
    for v in li:
        if v in s and v not in counted:
            counted[v] = None
            count += 1
    return count
