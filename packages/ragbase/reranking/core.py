"""对照 reranking/rerank.go。"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Any, Callable

from ragbase.reranking.image import KEPT_BY_IMAGE_VECTOR, METADATA_KEPT_BY, kept_images
from ragbase.reranking.mmr import select_mmr
from ragbase.reranking.passage import CHUNK_TYPE_FAQ, model_passage

DEFAULT_THRESHOLD = 0.2
DEFAULT_FALLBACK_MIN_SCORE = 0.15
DEFAULT_MAX_CANDIDATES = 200
DEFAULT_MMR_LAMBDA = 0.7  # re-exported via mmr

DEGRADE_FLOOR = 0.3
DEGRADE_FACTOR = 0.7

COMPOSITE_SCORE_KEY = "composite_score"

_MATCH_GRAPH = frozenset({5, "graph", "Graph"})


class RerankOutcome:
    OK = "ok"
    THRESHOLD_DEGRADED = "threshold_degraded"
    FALLBACK_TOP1 = "fallback_top1"
    ALL_BELOW_THRESHOLD = "all_below_threshold"
    MODEL_ERROR = "model_error"
    MODEL_UNAVAILABLE = "model_unavailable"
    NO_MODEL = "no_model"
    NO_CANDIDATES = "no_candidates"
    NO_QUERY = "no_query"


@dataclass
class RerankDiagnostics:
    applied: bool = False
    outcome: str = ""
    model_id: str = ""
    threshold: float = 0.0
    effective_threshold: float = 0.0
    top_score: float = 0.0
    candidate_count: int = 0
    result_count: int = 0
    images_scored: int = 0
    images_kept: int = 0
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        if not d.get("error"):
            d.pop("error", None)
        if not d.get("images_scored"):
            d.pop("images_scored", None)
        if not d.get("images_kept"):
            d.pop("images_kept", None)
        return d


@dataclass
class Options:
    threshold: float = 0.0
    top_k: int = 0
    fallback_min_score: float = DEFAULT_FALLBACK_MIN_SCORE
    max_candidates: int = 0
    faq_score_boost: float = 0.0
    image_keep_score: float = 0.0


@dataclass
class ChunkRerankOptions(Options):
    """别名，方便测试里引用。"""


@dataclass
class RerankResult:
    results: list[dict[str, Any]] = field(default_factory=list)
    indices: list[int] = field(default_factory=list)
    diagnostics: RerankDiagnostics = field(default_factory=RerankDiagnostics)
    scored: list[dict[str, Any]] = field(default_factory=list)


def FallbackMinScore(explicit_scope: bool) -> float:
    if explicit_scope:
        return -math.inf
    return DEFAULT_FALLBACK_MIN_SCORE


def ImageKeepScoreFor(vector_threshold: float) -> float:
    from ragbase.reranking.image import image_keep_score_for

    return image_keep_score_for(vector_threshold)


def _is_graph_hit(hit: dict[str, Any]) -> bool:
    mt = hit.get("match_type")
    if mt in _MATCH_GRAPH:
        return True
    return str(hit.get("match_type_name") or "").lower() == "graph"


def composite_score(hit: dict[str, Any], model_score: float, base_score: float) -> float:
    source_weight = 0.95 if str(hit.get("knowledge_source") or "").lower() == "web_search" else 1.0
    if _is_graph_hit(hit):
        base_score = model_score
    composite = 0.6 * model_score + 0.3 * base_score + 0.1 * source_weight
    return min(max(composite, 0.0), 1.0)


def scored_copy(
    hit: dict[str, Any],
    model_score: float,
    faq_boost: float,
) -> dict[str, Any]:
    out = dict(hit)
    meta = dict(out.get("metadata") or {})
    base = float(hit.get("score") or 0.0)
    meta["base_score"] = f"{base:.4f}"
    meta["model_score"] = f"{model_score:.4f}"
    score = composite_score(hit, model_score, base)
    meta[COMPOSITE_SCORE_KEY] = f"{score:.4f}"
    ctype = str(hit.get("chunk_type") or "").lower()
    if faq_boost > 1.0 and ctype == CHUNK_TYPE_FAQ:
        meta["faq_boosted"] = "true"
        meta["faq_original_score"] = f"{score:.4f}"
        score = min(score * faq_boost, 1.0)
    out["metadata"] = meta
    out["score"] = score
    return out


def PreBoostScore(hit: dict[str, Any] | None) -> float:
    if not hit:
        return 0.0
    meta = hit.get("metadata") or {}
    if isinstance(meta, dict):
        raw = meta.get(COMPOSITE_SCORE_KEY)
        if raw is not None:
            try:
                return float(raw)
            except (TypeError, ValueError):
                pass
    try:
        return float(hit.get("score") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _top_by_score(results: list[dict[str, Any]], limit: int) -> set[int] | None:
    if limit <= 0 or len(results) <= limit:
        return None
    keep: set[int] = set()
    order: list[int] = []
    for i, r in enumerate(results):
        if r is None:
            continue
        if _is_graph_hit(r):
            keep.add(i)
        else:
            order.append(i)
    if len(order) <= limit:
        return None
    order.sort(key=lambda i: float(results[i].get("score") or 0.0), reverse=True)
    for i in order[:limit]:
        keep.add(i)
    return keep


def _filter_scores(scores: list[dict[str, Any]], threshold: float) -> list[dict[str, Any]]:
    return [s for s in scores if float(s.get("relevance_score") or 0.0) >= threshold]


def _best_score(scores: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, bool]:
    if not scores:
        return None, False
    top = max(scores, key=lambda s: float(s.get("relevance_score") or 0.0))
    return top, True


def _apply_threshold(
    scores: list[dict[str, Any]],
    opts: Options,
) -> tuple[list[dict[str, Any]], str, float]:
    threshold = opts.threshold
    passing = _filter_scores(scores, threshold)
    if passing:
        return passing, RerankOutcome.OK, threshold
    if threshold > DEGRADE_FLOOR:
        threshold = max(threshold * DEGRADE_FACTOR, DEGRADE_FLOOR)
        passing = _filter_scores(scores, threshold)
        if passing:
            return passing, RerankOutcome.THRESHOLD_DEGRADED, threshold
    top, ok = _best_score(scores)
    if ok and top is not None and float(top.get("relevance_score") or 0.0) >= opts.fallback_min_score:
        return [top], RerankOutcome.FALLBACK_TOP1, threshold
    return [], RerankOutcome.ALL_BELOW_THRESHOLD, threshold


def _preboost_sort_key(hit: dict[str, Any]) -> float:
    meta = hit.get("metadata") or {}
    if isinstance(meta, dict):
        raw = meta.get("faq_original_score") or meta.get(COMPOSITE_SCORE_KEY)
        if raw is not None:
            try:
                return float(raw)
            except (TypeError, ValueError):
                pass
    return PreBoostScore(hit)


def rerank(
    query: str,
    results: list[dict[str, Any]],
    opts: Options,
    *,
    model_rerank: Callable[[str, list[str]], list[dict[str, Any]]],
) -> RerankResult:
    """对照 reranking.Rerank；model_rerank 签名为 (query, passages) -> [{index, relevance_score}]。"""
    res = RerankResult(
        diagnostics=RerankDiagnostics(
            threshold=opts.threshold,
            effective_threshold=opts.threshold,
        )
    )
    if not results:
        res.diagnostics.outcome = RerankOutcome.NO_CANDIDATES
        res.diagnostics.candidate_count = 0
        res.diagnostics.result_count = 0
        return res

    candidate_idx: list[int] = []
    candidates: list[dict[str, Any]] = []
    passages: list[str] = []

    for i, hit in enumerate(results):
        if not hit:
            continue
        passage = model_passage(hit)
        if not passage.strip():
            continue
        candidate_idx.append(i)
        candidates.append(hit)
        passages.append(passage)

    keep = _top_by_score(candidates, opts.max_candidates)
    if keep is not None:
        new_cands: list[dict[str, Any]] = []
        new_pass: list[str] = []
        new_idx: list[int] = []
        for i, (c, p) in enumerate(zip(candidates, passages)):
            if i in keep:
                new_cands.append(c)
                new_pass.append(p)
                new_idx.append(candidate_idx[i])
        candidates, passages, candidate_idx = new_cands, new_pass, new_idx

    res.diagnostics.candidate_count = len(candidates)
    if not candidates:
        res.diagnostics.outcome = RerankOutcome.NO_CANDIDATES
        res.diagnostics.result_count = 0
        return res

    try:
        model_scores = model_rerank(query, passages)
    except Exception as exc:
        res.diagnostics.outcome = RerankOutcome.MODEL_ERROR
        res.diagnostics.error = str(exc)
        res.results = [dict(r) for r in results if r]
        res.indices = list(range(len(res.results)))
        res.diagnostics.result_count = len(res.results)
        return res

    valid: list[dict[str, Any]] = []
    for s in model_scores or []:
        idx = int(s.get("index", -1))
        if 0 <= idx < len(candidates):
            valid.append(
                {
                    "index": idx,
                    "relevance_score": float(s.get("relevance_score") or s.get("score") or 0.0),
                }
            )

    res.diagnostics.applied = True
    top, has_top = _best_score(valid)
    if has_top and top is not None:
        res.diagnostics.top_score = float(top.get("relevance_score") or 0.0)

    passing, outcome, effective = _apply_threshold(valid, opts)
    res.diagnostics.outcome = outcome
    res.diagnostics.effective_threshold = effective

    scored: list[dict[str, Any]] = []
    scored_idx: list[int] = []
    for s in passing:
        idx = int(s["index"])
        scored.append(scored_copy(candidates[idx], float(s["relevance_score"]), opts.faq_score_boost))
        scored_idx.append(candidate_idx[idx])

    scored.sort(key=lambda h: (-float(h.get("score") or 0.0), -_preboost_sort_key(h)))
    res.scored = scored

    picks = list(range(len(scored)))
    if opts.top_k > 0:
        picks = select_mmr(scored, min(opts.top_k, len(scored)))

    final: list[dict[str, Any]] = []
    final_idx: list[int] = []
    for p in picks:
        final.append(scored[p])
        final_idx.append(scored_idx[p])

    image_kept = kept_images(
        candidates,
        valid,
        passing,
        image_keep_score=opts.image_keep_score,
        scored_as_image=set(),
    )
    for s in image_kept:
        idx = int(s["index"])
        kept = scored_copy(candidates[idx], float(s["relevance_score"]), opts.faq_score_boost)
        meta = dict(kept.get("metadata") or {})
        meta[METADATA_KEPT_BY] = KEPT_BY_IMAGE_VECTOR
        kept["metadata"] = meta
        kept["kept_by"] = KEPT_BY_IMAGE_VECTOR
        final.append(kept)
        final_idx.append(candidate_idx[idx])
        res.diagnostics.images_kept += 1

    res.results = final
    res.indices = final_idx
    res.diagnostics.result_count = len(final)
    return res