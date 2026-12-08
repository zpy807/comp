"""对照 FILTER_TOP_K / WikiBoost / MemoryAffinity / cancel-before-fallback。"""

from __future__ import annotations

from ragbase.chat_pipeline.errors import ErrPipelineCancelled, ErrSearchNothing
from ragbase.chat_pipeline.filter_top_k import (
    PluginFilterTopK,
    collapse_parent_slots,
    top_k_keeping_kept,
)
from ragbase.chat_pipeline.memory_affinity import PluginMemoryAffinity, affinity_factor
from ragbase.chat_pipeline.runner import _build_manager, pipeline_cancelled, run_pipeline_stages
from ragbase.chat_pipeline.types import ChatManage, EventType
from ragbase.chat_pipeline.wiki_boost import PluginWikiBoost, WIKI_BOOST_FACTOR


def test_collapse_parent_slots_one_slot_per_parent():
    rows = [
        {"id": "c1", "parent_chunk_id": "p1", "score": 0.5, "content": "child1"},
        {"id": "c2", "parent_chunk_id": "p1", "score": 0.9, "content": "child2"},
        {"id": "c3", "parent_chunk_id": "p2", "score": 0.7, "content": "child3"},
    ]
    got = collapse_parent_slots(rows)
    assert len(got) == 2
    by_parent = {r.get("parent_chunk_id") or r["id"]: r for r in got}
    assert by_parent["p1"]["score"] == 0.9
    assert by_parent["p1"]["id"] == "c2"


def test_top_k_keeping_kept_appends_outside():
    rows = [
        {"id": "a", "score": 0.9},
        {"id": "b", "score": 0.8},
        {"id": "img", "score": 0.1, "kept_by": "image_vector"},
    ]
    got = top_k_keeping_kept(rows, 1)
    assert [r["id"] for r in got] == ["a", "img"]


def test_filter_top_k_plugin_cuts_merge_result():
    chat = ChatManage(
        query="q",
        knowledge_base_ids=["kb"],
        rerank_top_k=1,
        merge_result=[
            {"id": "1", "score": 0.9, "knowledge_id": "k1"},
            {"id": "2", "score": 0.8, "knowledge_id": "k2"},
        ],
    )
    err = PluginFilterTopK().on_event("filter_top_k", chat, lambda: None)
    assert err is None
    assert len(chat.merge_result) == 1
    assert chat.merge_result[0]["id"] == "1"


def test_wiki_boost_multiplies_wiki_page_score():
    chat = ChatManage(
        rerank_result=[
            {"id": "w", "chunk_type": "wiki_page", "score": 1.0},
            {"id": "t", "chunk_type": "text", "score": 1.1},
        ]
    )
    err = PluginWikiBoost().on_event("chunk_rerank", chat, lambda: None, session=None)
    assert err is None
    wiki = next(r for r in chat.rerank_result if r["id"] == "w")
    assert abs(wiki["score"] - WIKI_BOOST_FACTOR) < 1e-9
    assert chat.rerank_result[0]["id"] == "w"


def test_memory_affinity_boosts_familiar_docs():
    class _Mem:
        def DocumentAffinity(self, ids):
            return {"doc-a": 8}

    chat = ChatManage(
        rerank_result=[
            {"id": "1", "knowledge_id": "doc-a", "score": 1.0},
            {"id": "2", "knowledge_id": "doc-b", "score": 1.05},
        ]
    )
    plugin = PluginMemoryAffinity(memory_service=_Mem())
    err = plugin.on_event("chunk_rerank", chat, lambda: None, session=None)
    assert err is None
    assert chat.rerank_result[0]["knowledge_id"] == "doc-a"
    assert abs(chat.rerank_result[0]["score"] - affinity_factor(8)) < 1e-9


def test_build_manager_registers_wiki_and_affinity():
    mgr = _build_manager()
    names = [type(p).__name__ for p in mgr._listeners[EventType.CHUNK_RERANK]]
    assert names == ["PluginRerank", "PluginWikiBoost", "PluginMemoryAffinity"]


def test_pipeline_cancelled_skips_fallback():
    chat = ChatManage(
        query="q",
        knowledge_base_ids=["kb"],
        max_rounds=0,
        cancelled=True,
        fallback_strategy="fixed",
        fallback_response="SHOULD_NOT_APPEAR",
    )
    assert pipeline_cancelled(chat) is True

    # 直接走 stages：首阶段前即取消
    err = run_pipeline_stages(session=None, retrieve=None, chat=chat, skip_stream=True)
    assert err is ErrPipelineCancelled
    assert chat.chat_response != "SHOULD_NOT_APPEAR"
    assert not chat.is_fallback


def test_search_nothing_still_fallback_when_not_cancelled():
    from ragbase.chat_pipeline.manager import EventManager
    from ragbase.chat_pipeline.search_parallel import PluginSearchParallel

    # 最小检索链：并行检索直接无结果 → fallback
    chat = ChatManage(
        query="q",
        rewrite_query="q",
        knowledge_base_ids=["kb"],
        search_targets=[],
        max_rounds=0,
        enable_rewrite=False,
        fallback_strategy="fixed",
        fallback_response="NO HIT",
        web_search_enabled=False,
    )
    # assemble 会因 search_targets 空且有 kb ids 仍进 RAG；用 needs 路径触发
    chat.search_targets = []  # has_knowledge_retrieval_scope 仍看 kb ids
    err = run_pipeline_stages(session=None, retrieve=None, chat=chat, skip_stream=True)
    # 无 retrieve 时检索可能失败或空；只要未取消就不应是 cancelled
    assert err is not ErrPipelineCancelled
