"""跨引擎向量分归一化，对齐 retriever/normalizer.go。"""

from __future__ import annotations

import math

from weknora.retrieve.types import RetrieverType


def clamp01(s: float) -> float:
    if math.isnan(s):
        return 0.0
    if s <= 0 or (math.isinf(s) and s < 0):
        return 0.0
    if s >= 1 or (math.isinf(s) and s > 0):
        return 1.0
    return s


class EngineAwareNormalizer:
    """仅对向量分做 clamp01；关键词分原样返回。"""

    def Normalize(
        self,
        score: float,
        retriever_type: str,
        engine_type: str = "",
    ) -> float:
        _ = engine_type
        if retriever_type != RetrieverType.VECTOR:
            return score
        return clamp01(score)

    def normalize(self, score: float, retriever_type: str, engine_type: str = "") -> float:
        return self.Normalize(score, retriever_type, engine_type)


def normalize_retrieve_results(results, normalizer: EngineAwareNormalizer | None = None) -> None:
    """就地归一化各 RetrieveResult 中的向量分。"""
    norm = normalizer or EngineAwareNormalizer()
    for rr in results:
        for hit in rr.results:
            hit.score = norm.Normalize(hit.score, rr.retriever_type, rr.engine_type)
            if rr.retriever_type == RetrieverType.VECTOR:
                hit.vector_score = hit.score


def has_mixed_engine_types(results) -> bool:
    types = {rr.engine_type for rr in results if rr.results}
    return len(types) > 1
