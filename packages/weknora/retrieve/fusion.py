"""混合检索融合，对齐 knowledgebase_search_fusion.go（加权 RRF + 单路去重/缩放）。"""

from __future__ import annotations

import math
from typing import Iterable

from weknora.retrieve.types import IndexWithScore, RetrievalConfig, RetrieveResult, RetrieverType


def classify_retrieval_results(
    retrieve_results: list[RetrieveResult],
) -> tuple[list[list[IndexWithScore]], list[list[IndexWithScore]]]:
    """每个 RetrieveResult 单独成列表，不跨列表拼接下标。"""
    vector_lists: list[list[IndexWithScore]] = []
    keyword_lists: list[list[IndexWithScore]] = []
    for rr in retrieve_results:
        if not rr.results:
            continue
        if rr.retriever_type == RetrieverType.VECTOR:
            vector_lists.append(list(rr.results))
        else:
            keyword_lists.append(list(rr.results))
    return vector_lists, keyword_lists


def flatten_lists(lists: list[list[IndexWithScore]]) -> list[IndexWithScore]:
    out: list[IndexWithScore] = []
    for lst in lists:
        out.extend(lst)
    return out


def sort_by_score_desc(items: list[IndexWithScore]) -> list[IndexWithScore]:
    return sorted(items, key=lambda r: (-r.score, r.chunk_id or r.id))


def deduplicate_by_score(results: Iterable[IndexWithScore]) -> list[IndexWithScore]:
    """按 chunk_id 去重，保留最高分。"""
    best: dict[str, IndexWithScore] = {}
    for r in results:
        cid = r.chunk_id or r.id
        existing = best.get(cid)
        if existing is None or r.score > existing.score:
            best[cid] = r
    return sort_by_score_desc(list(best.values()))


def rescale_unbounded_scores(results: list[IndexWithScore]) -> None:
    """关键词 BM25 无上界：按本列表最高分折到 [0,1]；已在 [0,1] 则不动。"""
    max_score = 0.0
    for r in results:
        if r is None:
            continue
        if math.isnan(r.score) or math.isinf(r.score):
            continue
        if r.score > max_score:
            max_score = r.score
    if max_score <= 1:
        return
    for r in results:
        if r is None:
            continue
        s = r.score
        if math.isnan(s) or s <= 0 or (math.isinf(s) and s < 0):
            r.score = 0.0
        elif math.isinf(s) and s > 0:
            r.score = 1.0
        else:
            r.score = s / max_score


def best_ranks(lists: list[list[IndexWithScore]]) -> dict[str, int]:
    """每个 chunk 在各列表中的最好名次（1-based）。"""
    ranks: dict[str, int] = {}
    for lst in lists:
        for i, r in enumerate(deduplicate_by_score(lst)):
            cid = r.chunk_id or r.id
            rank = i + 1
            cur = ranks.get(cid)
            if cur is None or rank < cur:
                ranks[cid] = rank
    return ranks


def fuse_with_rrf(
    vector_lists: list[list[IndexWithScore]],
    keyword_lists: list[list[IndexWithScore]],
    retrieval_cfg: RetrievalConfig | None = None,
) -> list[IndexWithScore]:
    cfg = retrieval_cfg or RetrievalConfig()
    rrf_k = cfg.GetEffectiveRRFK()
    vector_weight, keyword_weight = cfg.GetEffectiveRRFWeights()
    max_rrf = (vector_weight + keyword_weight) / float(rrf_k + 1)

    vector_ranks = best_ranks(vector_lists)
    keyword_ranks = best_ranks(keyword_lists)

    chunk_info: dict[str, IndexWithScore] = {}
    for r in flatten_lists(vector_lists):
        cid = r.chunk_id or r.id
        existing = chunk_info.get(cid)
        if existing is None or r.score > existing.score:
            chunk_info[cid] = r
    for r in flatten_lists(keyword_lists):
        cid = r.chunk_id or r.id
        if cid not in chunk_info:
            chunk_info[cid] = r

    result: list[IndexWithScore] = []
    for cid, info in chunk_info.items():
        rrf_score = 0.0
        if cid in vector_ranks:
            rrf_score += vector_weight / float(rrf_k + vector_ranks[cid])
        if cid in keyword_ranks:
            rrf_score += keyword_weight / float(rrf_k + keyword_ranks[cid])
        info.score = rrf_score / max_rrf if max_rrf else 0.0
        # 两路都有名次则标混合
        if cid in vector_ranks and cid in keyword_ranks:
            from weknora.types.models import MatchType

            info.match_type = int(MatchType.HYBRID)
        result.append(info)
    return sort_by_score_desc(result)


def fuse_or_deduplicate(
    vector_lists: list[list[IndexWithScore]],
    keyword_lists: list[list[IndexWithScore]],
    retrieval_cfg: RetrievalConfig | None = None,
) -> list[IndexWithScore]:
    """单路去重/缩放，双路加权 RRF；输出分数均在 [0,1]。"""
    if not keyword_lists:
        return deduplicate_by_score(flatten_lists(vector_lists))
    if not vector_lists:
        for lst in keyword_lists:
            rescale_unbounded_scores(lst)
        return deduplicate_by_score(flatten_lists(keyword_lists))
    return fuse_with_rrf(vector_lists, keyword_lists, retrieval_cfg)
