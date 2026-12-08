"""对照 chat_pipeline/rerank.go。"""

from __future__ import annotations

from typing import Any, Callable

from ragbase.chat_pipeline.errors import ErrSearchNothing, PluginError
from ragbase.chat_pipeline.types import ChatManage, EventType
from ragbase.reranking.core import (
    DEFAULT_MAX_CANDIDATES,
    FallbackMinScore,
    ImageKeepScoreFor,
    Options,
    RerankOutcome,
    rerank,
)
from ragbase.types.search_scope import has_recall_threshold_override

RETRIEVAL_STAGE_RERANK = "rerank"


def _init_diagnostics(chat: ChatManage) -> dict[str, Any]:
    diag: dict[str, Any] = {
        "model_id": (chat.rerank_model_id or "").strip(),
        "threshold": float(chat.rerank_threshold or 0.0),
        "effective_threshold": float(chat.rerank_threshold or 0.0),
        "candidate_count": len(chat.search_result or []),
        "result_count": len(chat.search_result or []),
        "applied": False,
        "top_score": 0.0,
    }
    chat.rerank_diagnostics = diag
    return diag


class PluginRerank:
    def activation_events(self) -> list[str]:
        return [EventType.CHUNK_RERANK]

    def on_event(
        self,
        event_type: str,
        chat: ChatManage,
        next_fn: Callable[[], PluginError | None],
        *,
        session: Any = None,
        retrieve: Any = None,
    ) -> PluginError | None:
        _ = event_type, retrieve
        if not chat.needs_retrieval():
            return next_fn()

        diag = _init_diagnostics(chat)
        search = list(chat.search_result or [])
        diag["candidate_count"] = len(search)
        diag["result_count"] = len(search)

        if not search:
            diag["outcome"] = RerankOutcome.NO_CANDIDATES
            return next_fn()

        query = (chat.rewrite_query or "").strip()
        if not query:
            diag["outcome"] = RerankOutcome.NO_QUERY
            return next_fn()

        mid = (chat.rerank_model_id or "").strip()
        if not mid:
            diag["outcome"] = RerankOutcome.NO_MODEL
            return next_fn()

        if session is None:
            diag["outcome"] = RerankOutcome.MODEL_UNAVAILABLE
            diag["error"] = "session unavailable"
            return next_fn()

        try:
            from ragbase.models.runtime import get_reranker
            from ragbase.services.model import ModelService

            row = ModelService(session).GetModelByID(mid)
            reranker = get_reranker(row)
        except Exception as exc:
            diag["outcome"] = RerankOutcome.MODEL_UNAVAILABLE
            diag["error"] = str(exc)
            return next_fn()

        top_k = max(1, int(chat.rerank_top_k or 5))
        max_candidates = max(DEFAULT_MAX_CANDIDATES, top_k)
        faq_boost = 0.0
        if chat.faq_priority_enabled:
            faq_boost = float(chat.faq_score_boost or 0.0)
        opts = Options(
            threshold=float(chat.rerank_threshold or 0.0),
            top_k=top_k,
            max_candidates=max_candidates,
            fallback_min_score=FallbackMinScore(
                has_recall_threshold_override(chat.search_targets)
            ),
            image_keep_score=ImageKeepScoreFor(float(chat.vector_threshold or 0.0)),
            faq_score_boost=faq_boost,
        )

        def model_rerank(q: str, passages: list[str]) -> list[dict[str, Any]]:
            return reranker.rerank(q, passages, top_n=None)

        res = rerank(query, search, opts, model_rerank=model_rerank)
        d = res.diagnostics.to_dict()
        d["model_id"] = mid
        chat.rerank_diagnostics = d

        if d.get("outcome") == RerankOutcome.MODEL_ERROR:
            chat.search_result = res.results
            return next_fn()

        chat.rerank_result = res.results
        dropped = len(search) - len(chat.rerank_result)
        if dropped > 0:
            chat.record_retrieval_cut(RETRIEVAL_STAGE_RERANK, len(search))

        if not chat.rerank_result:
            return ErrSearchNothing

        return next_fn()