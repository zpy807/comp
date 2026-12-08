"""Rerank 对照 Ragbase：诊断、FAQ 加权、图像保留、parent_slot 默认。"""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

from ragbase.chat_pipeline.errors import ErrSearchNothing
from ragbase.chat_pipeline.filter_top_k import PluginFilterTopK, collapse_parent_slots
from ragbase.chat_pipeline.rerank import PluginRerank
from ragbase.chat_pipeline.types import ChatManage
from ragbase.reranking.core import Options, PreBoostScore, RerankOutcome, rerank


class FixedReranker:
    def __init__(self, scores: list[float]):
        self.scores = scores

    def rerank(self, query: str, docs: list[str], top_n=None):
        out = []
        for i in range(len(docs)):
            score = self.scores[i] if i < len(self.scores) else 0.0
            out.append({"index": i, "relevance_score": score})
        return out


class ScoreByContentReranker:
    def __init__(self, table: dict[str, float]):
        self.table = table

    def rerank(self, query: str, docs: list[str], top_n=None):
        return [
            {"index": i, "relevance_score": self.table.get(d, 0.0)} for i, d in enumerate(docs)
        ]


def _image_hit(hit_id: str, caption: str, vector_score: float, ocr_runes: int) -> dict:
    info = [{"caption": caption, "ocr_text": "字" * ocr_runes}]
    return {
        "id": hit_id,
        "content": caption,
        "chunk_type": "image_vector",
        "vector_score": vector_score,
        "score": vector_score,
        "image_info": json.dumps(info),
    }


def test_chat_manage_parent_slot_aggregation_default_false():
    assert ChatManage().parent_slot_aggregation is False


def test_filter_top_k_default_skips_parent_collapse():
    rows = [
        {"id": "c1", "parent_chunk_id": "p1", "score": 0.5, "content": "a"},
        {"id": "c2", "parent_chunk_id": "p1", "score": 0.9, "content": "b"},
    ]
    chat = ChatManage(
        query="q",
        knowledge_base_ids=["kb"],
        rerank_top_k=2,
        rerank_result=[dict(r) for r in rows],
    )
    PluginFilterTopK().on_event("filter_top_k", chat, lambda: None)
    assert {r["id"] for r in chat.rerank_result} == {"c1", "c2"}
    collapsed = collapse_parent_slots(rows)
    assert len(collapsed) == 1


def test_rerank_faq_score_boost_ranks_first():
    rows = [
        {"id": "c1", "content": "alpha beta", "score": 0.5, "chunk_type": "text"},
        {"id": "c2", "content": "gamma delta", "score": 0.5, "chunk_type": "text"},
        {"id": "c3", "content": "epsilon zeta", "score": 0.5, "chunk_type": "faq"},
    ]
    res = rerank(
        "q",
        rows,
        Options(threshold=0.3, top_k=2, faq_score_boost=1.5),
        model_rerank=FixedReranker([0.9, 0.8, 0.7]).rerank,
    )
    assert res.results[0]["id"] == "c3"
    assert (res.results[0].get("metadata") or {}).get("faq_boosted") == "true"
    assert abs(float(res.results[0]["score"]) - 1.0) < 1e-6
    assert abs(PreBoostScore(res.results[0]) - 0.67) < 0.02


def test_rerank_keeps_pictorial_images_rejected_by_threshold():
    rows = [
        {"id": "t1", "content": "refund policy text", "score": 0.5, "chunk_type": "text"},
        _image_hit("photo-strong", "another photo", 0.55, 0),
        _image_hit("photo-mid", "a third photo", 0.45, 0),
        _image_hit("photo-weak", "a photo", 0.30, 0),
    ]
    res = rerank(
        "q",
        rows,
        Options(threshold=0.5, top_k=5, image_keep_score=0.4),
        model_rerank=ScoreByContentReranker({"refund policy text": 0.8}).rerank,
    )
    ids = [r["id"] for r in res.results]
    assert ids[0] == "t1"
    kept = [r for r in res.results if (r.get("metadata") or {}).get("kept_by") == "image_vector"]
    assert len(kept) == 2
    assert {r["id"] for r in kept} == {"photo-strong", "photo-mid"}
    assert res.diagnostics.images_kept == 2


@patch("ragbase.services.model.ModelService")
@patch("ragbase.models.runtime.get_reranker")
def test_plugin_rerank_sets_diagnostics_and_err_search_nothing(mock_get, mock_ms):
    mock_ms.return_value.GetModelByID.return_value = object()
    mock_get.return_value = FixedReranker([0.05, 0.1])

    chat = ChatManage(
        query="q",
        rewrite_query="q",
        knowledge_base_ids=["kb"],
        rerank_model_id="rr-1",
        rerank_threshold=0.3,
        rerank_top_k=5,
        search_result=[
            {"id": "c1", "content": "first", "score": 0.5},
            {"id": "c2", "content": "second", "score": 0.4},
        ],
    )
    plugin = PluginRerank()
    err = plugin.on_event("chunk_rerank", chat, lambda: None, session=MagicMock())

    assert err is ErrSearchNothing
    diag = chat.rerank_diagnostics or {}
    assert diag.get("outcome") == RerankOutcome.ALL_BELOW_THRESHOLD
    assert diag.get("model_id") == "rr-1"
    assert diag.get("candidate_count") == 2


@patch("ragbase.services.model.ModelService")
@patch("ragbase.models.runtime.get_reranker")
def test_plugin_rerank_records_retrieval_cut(mock_get, mock_ms):
    mock_ms.return_value.GetModelByID.return_value = object()
    mock_get.return_value = FixedReranker([0.9, 0.85, 0.82])

    chat = ChatManage(
        query="q",
        rewrite_query="q",
        knowledge_base_ids=["kb"],
        rerank_model_id="rr-1",
        rerank_threshold=0.3,
        rerank_top_k=1,
        search_result=[
            {"id": f"c{i}", "content": f"doc {i}", "score": 0.5} for i in range(3)
        ],
    )
    plugin = PluginRerank()
    err = plugin.on_event("chunk_rerank", chat, lambda: None, session=MagicMock())
    assert err is None
    assert chat.retrieval_cuts == [{"stage": "rerank", "candidates": 3, "before": 3}]


def test_plugin_rerank_empty_query_outcome():
    chat = ChatManage(
        query="q",
        rewrite_query="  ",
        knowledge_base_ids=["kb"],
        rerank_model_id="rr-1",
        search_result=[{"id": "c1", "content": "x", "score": 0.5}],
    )
    err = PluginRerank().on_event("chunk_rerank", chat, lambda: None, session=MagicMock())
    assert err is None
    assert (chat.rerank_diagnostics or {}).get("outcome") == RerankOutcome.NO_QUERY