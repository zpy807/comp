from __future__ import annotations

from collections import defaultdict

from common.models import DutyItem
from duty_engine.synonyms import near_duplicate, normalize_matter


def _char_ngrams(text: str, n: int = 2) -> set[str]:
    t = "".join((text or "").split())
    if len(t) < n:
        return {t} if t else set()
    return {t[i : i + n] for i in range(len(t) - n + 1)}


def jaccard(a: str, b: str) -> float:
    sa, sb = _char_ngrams(a), _char_ngrams(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def cluster_items(
    items: list[DutyItem],
    *,
    threshold: float = 0.55,
    enabled: bool = True,
) -> dict[str, list[DutyItem]]:
    """近义聚类：关则按事项标题精确分组；开则同义归一 + 字二元组相似度并组。"""
    if not enabled:
        groups: dict[str, list[DutyItem]] = defaultdict(list)
        for item in items:
            key = item.matter_title or f"empty:{item.id}"
            groups[key].append(item)
        return dict(groups)

    # 并查集
    ids = [i.id for i in items]
    parent = {i: i for i in ids}
    item_by_id = {i.id: i for i in items}

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    lead_or_all = list(items)
    for i in range(len(lead_or_all)):
        for j in range(i + 1, len(lead_or_all)):
            a, b = lead_or_all[i], lead_or_all[j]
            if near_duplicate(a.matter_title or "", b.matter_title or ""):
                union(a.id, b.id)
                continue
            score = max(
                jaccard(a.matter_title, b.matter_title),
                jaccard(normalize_matter(a.matter_title), normalize_matter(b.matter_title)),
                jaccard(a.matter_title + a.duty_text[:40], b.matter_title + b.duty_text[:40]) * 0.9,
            )
            if score >= threshold:
                union(a.id, b.id)

    clusters: dict[str, list[DutyItem]] = defaultdict(list)
    for item in items:
        root = find(item.id)
        root_item = item_by_id[root]
        key = root_item.matter_title or f"cluster:{root}"
        clusters[key].append(item)
    return dict(clusters)


def flatten_cluster_keys(clusters: dict[str, list[DutyItem]]) -> dict[int, str]:
    """item_id → cluster_key"""
    out: dict[int, str] = {}
    for key, group in clusters.items():
        for item in group:
            out[item.id] = key
    return out
