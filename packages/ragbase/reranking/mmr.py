"""对照 reranking/mmr.go：MMR 选 top-k。"""

from __future__ import annotations

import math
from typing import Any

from ragbase.reranking.passage import enriched_passage
from ragbase.services.util import tokenize

DEFAULT_MMR_LAMBDA = 0.7


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a and not b:
        return 0.0
    inter = len(a & b)
    union = len(a | b)
    if union == 0:
        return 0.0
    return inter / union


def select_mmr(
    results: list[dict[str, Any]],
    k: int,
    *,
    lamb: float = DEFAULT_MMR_LAMBDA,
) -> list[int]:
    """返回被选中的下标列表（对照 SelectMMR）。"""
    if k <= 0 or not results:
        return []
    if k == 1:
        best, best_score = 0, -math.inf
        for i, r in enumerate(results):
            score = lamb * float(r.get("score") or 0.0)
            if score > best_score:
                best, best_score = i, score
        return [best]

    tokens = [set(tokenize(enriched_passage(r))) for r in results]
    max_redundancy = [0.0] * len(results)
    selected: list[int] = []
    remaining = list(range(len(results)))

    while len(selected) < k and remaining:
        best_pos = 0
        best_score = -math.inf
        for pos, i in enumerate(remaining):
            mmr = lamb * float(results[i].get("score") or 0.0) - (1.0 - lamb) * max_redundancy[i]
            if mmr > best_score:
                best_score = mmr
                best_pos = pos
        chosen = remaining.pop(best_pos)
        selected.append(chosen)
        chosen_tokens = tokens[chosen]
        for i in remaining:
            max_redundancy[i] = max(max_redundancy[i], _jaccard(tokens[i], chosen_tokens))
    return selected