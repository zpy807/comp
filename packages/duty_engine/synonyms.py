"""职责近义归一：把常见同义说法压成同一骨架，便于聚类。

对标调研「句向量近义聚类」的轻量内网版：不依赖外网模型，用领域同义表 + 去噪。
"""

from __future__ import annotations

import re

# 短语替换（长的优先）
_PHRASE_MAP = (
    ("年度军事训练计划统筹拟制", "军区年度训练计划拟制"),
    ("年度军事训练计划统筹", "军区年度训练计划拟制"),
    ("军事训练计划统筹拟制", "军区年度训练计划拟制"),
    ("军事训练计划统筹", "军区年度训练计划拟制"),
    ("年度训练计划拟制", "军区年度训练计划拟制"),
    ("统筹拟制", "拟制"),
    ("组织下达", "下达"),
    ("并下达执行", "下达"),
    ("并组织下达", "下达"),
    ("主办部门", "主办"),
    ("主责部门", "主责"),
)

_CHAR_SWAP = (
    ("编制", "拟制"),
    ("协办", "配合"),
    ("牵头", "主办"),
    ("负责", ""),
)


def normalize_matter(text: str) -> str:
    """事项标题归一，便于近义归并。"""
    t = "".join((text or "").split())
    if not t:
        return ""
    for a, b in _PHRASE_MAP:
        t = t.replace(a, b)
    for a, b in _CHAR_SWAP:
        t = t.replace(a, b)
    t = re.sub(r"[，。；、（）()【】\[\]《》]", "", t)
    return t


def near_duplicate(a: str, b: str, *, threshold: float = 0.72) -> bool:
    """归一后相等，或字符重合够高，视为近义。"""
    na, nb = normalize_matter(a), normalize_matter(b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    sa, sb = set(na), set(nb)
    if not sa or not sb:
        return False
    return len(sa & sb) / len(sa | sb) >= threshold
