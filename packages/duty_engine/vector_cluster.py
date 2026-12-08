"""职责近义：本地哈希向量袋 + 余弦近似，不依赖外网模型。"""

from __future__ import annotations

import hashlib
import math
import re
from collections import defaultdict

from common.models import DutyItem
from duty_engine.synonyms import near_duplicate, normalize_matter


_TOKEN_RE = re.compile(r"[\u4e00-\u9fff]{1,}|[A-Za-z0-9]+")


def _tokenize(text: str) -> list[str]:
    return _TOKEN_RE.findall(text or "")


def embed_text(text: str, dims: int = 64) -> list[float]:
    """简易可复现嵌入：先近义归一，再 token md5 投影到固定维稀疏袋。"""
    vec = [0.0] * dims
    normalized = normalize_matter(text)
    toks = _tokenize(normalized) or _tokenize(text)
    if not toks:
        return vec
    for t in toks:
        h = int(hashlib.md5(t.encode("utf-8")).hexdigest(), 16)
        idx = h % dims
        sign = 1.0 if (h >> 8) & 1 else -1.0
        vec[idx] += sign
    # 加字二元组
    compact = "".join(toks)
    for i in range(max(0, len(compact) - 1)):
        bg = compact[i : i + 2]
        h = int(hashlib.md5(bg.encode("utf-8")).hexdigest(), 16)
        idx = h % dims
        vec[idx] += 0.5
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


def cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


def cluster_by_vector(items: list[DutyItem], threshold: float = 0.62) -> dict[str, list[DutyItem]]:
    ids = [i.id for i in items]
    parent = {i: i for i in ids}
    item_by = {i.id: i for i in items}
    # 聚类以事项标题为主；正文只作极轻补充，避免短正文把近义标题相似度拉垮
    vectors = {
        i.id: embed_text(
            f"{i.matter_title} {(i.duty_text or '')[:12]}".strip()
        )
        for i in items
    }

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    arr = list(items)
    for i in range(len(arr)):
        for j in range(i + 1, len(arr)):
            a, b = arr[i], arr[j]
            if near_duplicate(a.matter_title or "", b.matter_title or ""):
                union(a.id, b.id)
                continue
            if cosine(vectors[a.id], vectors[b.id]) >= threshold:
                union(a.id, b.id)

    clusters: dict[str, list[DutyItem]] = defaultdict(list)
    for item in items:
        root = find(item.id)
        key = item_by[root].matter_title or f"cluster:{root}"
        clusters[key].append(item)
    return dict(clusters)
