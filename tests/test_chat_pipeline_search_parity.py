"""对照官方 Search：分组整库检索、低召回后置 expansion、无 provider 跳过联网。"""

from __future__ import annotations

from typing import Any

from ragbase.chat_pipeline.errors import ErrSearchNothing
from ragbase.chat_pipeline.query_expansion import expand_queries
from ragbase.chat_pipeline.search import PluginSearch
from ragbase.chat_pipeline.types import ChatManage
from ragbase.types.models import SearchParams
from ragbase.types.search_scope import SEARCH_TARGET_KB, SearchTarget, build_search_targets


class _CaptureRetrieve:
    def __init__(self) -> None:
        self.calls: list[tuple[str, SearchParams]] = []

    def HybridSearch(self, knowledge_base_id: str, params: SearchParams):  # noqa: N802
        self.calls.append((knowledge_base_id, params))
        return [
            {
                "id": f"{knowledge_base_id}-hit",
                "content": "hit",
                "knowledge_id": "k1",
                "knowledge_base_id": knowledge_base_id,
                "score": 0.9,
            }
        ]


def test_expand_queries_local_variants():
    got = expand_queries("什么是 Docker 容器", "什么是 Docker 容器")
    assert got
    assert all(x != "什么是 Docker 容器" for x in got)


def test_combined_full_kb_search_one_call_per_model_group():
    retrieve = _CaptureRetrieve()
    chat = ChatManage(
        query="docker",
        rewrite_query="docker",
        knowledge_base_ids=["kb1", "kb2"],
        search_targets=[
            SearchTarget(type=SEARCH_TARGET_KB, knowledge_base_id="kb1", tenant_id=1),
            SearchTarget(type=SEARCH_TARGET_KB, knowledge_base_id="kb2", tenant_id=1),
        ],
        embedding_top_k=5,
        enable_query_expansion=False,
    )
    err = PluginSearch().on_event(
        "chunk_search", chat, lambda: None, session=None, retrieve=retrieve
    )
    assert err is None
    # 无 session 时 model key 都为空，同组整库目标合并成一次 HybridSearch
    assert any(len(c[1].knowledge_base_ids or []) >= 2 for c in retrieve.calls)


def test_query_expansion_only_when_recall_low():
    class _LowRecall:
        def __init__(self) -> None:
            self.calls = 0

        def HybridSearch(self, knowledge_base_id: str, params: SearchParams):  # noqa: N802
            self.calls += 1
            if params.disable_vector_match:
                return [
                    {
                        "id": f"exp-{self.calls}",
                        "content": "exp",
                        "knowledge_id": "k",
                        "knowledge_base_id": knowledge_base_id,
                        "score": 0.4,
                    }
                ]
            # 主检索故意返回 0 条，触发 expansion
            return []

    retrieve = _LowRecall()
    chat = ChatManage(
        query="什么是 Docker",
        rewrite_query="什么是 Docker",
        knowledge_base_ids=["kb1"],
        search_targets=build_search_targets(knowledge_base_ids=["kb1"]),
        embedding_top_k=5,
        enable_query_expansion=True,
        keyword_threshold=0.3,
    )
    err = PluginSearch().on_event(
        "chunk_search", chat, lambda: None, session=None, retrieve=retrieve
    )
    assert err is None
    assert chat.search_result
    assert any(str(h.get("id") or "").startswith("exp-") for h in chat.search_result)


def test_web_search_skipped_without_provider_yields_nothing():
    chat = ChatManage(
        query="q",
        rewrite_query="q",
        knowledge_base_ids=[],
        search_targets=[],
        web_search_enabled=True,
        web_search_provider_id="",
    )
    # 官方：开了联网但无 provider → web 跳过；无 KB 命中 → ErrSearchNothing
    err = PluginSearch().on_event(
        "chunk_search", chat, lambda: None, session=None, retrieve=None
    )
    assert err is ErrSearchNothing


def test_no_scope_continues_without_search_nothing():
    # 官方：既无 KB 范围也没开联网 → 不报错，继续后续阶段
    chat = ChatManage(
        query="hi",
        rewrite_query="hi",
        knowledge_base_ids=[],
        web_search_enabled=False,
    )
    err = PluginSearch().on_event(
        "chunk_search", chat, lambda: None, session=None, retrieve=None
    )
    assert err is None
