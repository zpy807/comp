"""对照 CHUNK_SEARCH_PARALLEL：chunk + entity 合并、图命中 score=0。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ragbase.chat_pipeline.errors import ErrSearchNothing
from ragbase.chat_pipeline.manager import EventManager
from ragbase.chat_pipeline.merge import remove_duplicate_results
from ragbase.chat_pipeline.runner import assemble_pipeline, _build_manager
from ragbase.chat_pipeline.search_entity import MATCH_TYPE_GRAPH, PluginSearchEntity
from ragbase.chat_pipeline.search_parallel import PluginSearchParallel
from ragbase.chat_pipeline.types import ChatManage, EventType
from ragbase.services.util import new_id
from ragbase.store.db import RagbaseChunk, RagbaseKnowledge, RagbaseKnowledgeBase, make_ragbase_session_factory
from ragbase.types.search_scope import build_search_targets


class _FakeRetrieve:
    def __init__(self, hits: list[dict[str, Any]]):
        self._hits = hits

    def HybridSearch(self, *args, **kwargs):  # noqa: N802
        _ = args, kwargs
        return list(self._hits)


def test_assemble_pipeline_uses_parallel_search():
    chat = ChatManage(knowledge_base_ids=["kb1"], query="q", max_rounds=0)
    stages = assemble_pipeline(chat)
    assert EventType.CHUNK_SEARCH_PARALLEL in stages
    assert EventType.CHUNK_SEARCH not in stages
    assert stages.index(EventType.QUERY_UNDERSTAND) < stages.index(
        EventType.CHUNK_SEARCH_PARALLEL
    )


def test_build_manager_registers_parallel_and_entity():
    mgr = _build_manager()
    assert EventType.CHUNK_SEARCH_PARALLEL in mgr._listeners
    assert EventType.ENTITY_SEARCH in mgr._listeners
    assert EventType.CHUNK_SEARCH in mgr._listeners
    # PARALLEL 不应再挂 PluginSearch（避免双跑）
    names = [type(p).__name__ for p in mgr._listeners[EventType.CHUNK_SEARCH_PARALLEL]]
    assert names == ["PluginSearchParallel"]


def test_parallel_merges_chunk_and_entity_hits(tmp_path: Path):
    SessionLocal = make_ragbase_session_factory(f"sqlite:///{(tmp_path / 'sp.db').as_posix()}")
    with SessionLocal() as session:
        kb_id = new_id()
        kid = new_id()
        chunk_hit_id = new_id()
        entity_chunk_id = new_id()
        session.add(RagbaseKnowledgeBase(id=kb_id, name="kb", type="document", tenant_id=1))
        session.add(
            RagbaseKnowledge(
                id=kid,
                knowledge_base_id=kb_id,
                title="doc",
                file_name="a.md",
                source="local",
                channel="web",
                tenant_id=1,
            )
        )
        session.add(
            RagbaseChunk(
                id=chunk_hit_id,
                knowledge_id=kid,
                knowledge_base_id=kb_id,
                content="vector hit text",
                chunk_index=0,
                chunk_type="text",
                tenant_id=1,
            )
        )
        session.add(
            RagbaseChunk(
                id=entity_chunk_id,
                knowledge_id=kid,
                knowledge_base_id=kb_id,
                content="graph entity evidence",
                chunk_index=1,
                chunk_type="text",
                tenant_id=1,
            )
        )
        session.commit()

        chat = ChatManage(
            query="Docker 是什么",
            rewrite_query="Docker 是什么",
            knowledge_base_ids=[kb_id],
            search_targets=build_search_targets(knowledge_base_ids=[kb_id]),
            entity=["Docker"],
            entity_kb_ids=[kb_id],
            embedding_top_k=5,
        )

        # 必须 patch 插件模块内已绑定的符号，不能只改 graphrag 包属性
        import ragbase.chat_pipeline.search_entity as se_mod

        def _fake_search(**kwargs):
            _ = kwargs
            return {
                "nodes": [
                    {
                        "id": "n1",
                        "name": "Docker",
                        "knowledge_id": kid,
                        "chunks": [entity_chunk_id],
                    }
                ],
                "relations": [],
                "chunk_ids": [entity_chunk_id],
                "hits": [],
                "graph": {},
            }

        orig = se_mod.search_entities_into_hits
        se_mod.search_entities_into_hits = _fake_search  # type: ignore[assignment]
        try:
            mgr = EventManager()
            mgr.register(PluginSearchEntity())

            class _ChunkPlugin:
                def activation_events(self):
                    return [EventType.CHUNK_SEARCH]

                def on_event(self, event_type, chat, next_fn, *, session=None, retrieve=None):
                    _ = event_type, session, retrieve
                    chat.search_result = [
                        {
                            "id": chunk_hit_id,
                            "content": "vector hit text",
                            "knowledge_id": kid,
                            "knowledge_base_id": kb_id,
                            "score": 0.88,
                            "match_type": "vector",
                        }
                    ]
                    return next_fn()

            mgr.register(_ChunkPlugin())
            mgr.register(PluginSearchParallel(mgr))

            err = mgr.trigger(
                EventType.CHUNK_SEARCH_PARALLEL,
                chat,
                session=session,
                retrieve=_FakeRetrieve([]),
            )
            assert err is None
            ids = [h["id"] for h in chat.search_result]
            assert chunk_hit_id in ids
            assert entity_chunk_id in ids
            entity_hit = next(h for h in chat.search_result if h["id"] == entity_chunk_id)
            assert entity_hit["score"] == 0.0
            assert entity_hit["match_type"] == MATCH_TYPE_GRAPH
        finally:
            se_mod.search_entities_into_hits = orig


def test_parallel_empty_entity_keeps_chunk_only():
    mgr = EventManager()

    class _ChunkPlugin:
        def activation_events(self):
            return [EventType.CHUNK_SEARCH]

        def on_event(self, event_type, chat, next_fn, *, session=None, retrieve=None):
            _ = event_type, session, retrieve
            chat.search_result = [{"id": "c1", "content": "x", "score": 0.5}]
            return next_fn()

    mgr.register(_ChunkPlugin())
    mgr.register(PluginSearchEntity())
    mgr.register(PluginSearchParallel(mgr))

    chat = ChatManage(
        query="hi",
        knowledge_base_ids=["kb"],
        search_targets=build_search_targets(knowledge_base_ids=["kb"]),
        entity=[],
    )
    err = mgr.trigger(EventType.CHUNK_SEARCH_PARALLEL, chat, session=None, retrieve=None)
    assert err is None
    assert [h["id"] for h in chat.search_result] == ["c1"]


def test_parallel_both_empty_returns_search_nothing():
    mgr = EventManager()

    class _ChunkPlugin:
        def activation_events(self):
            return [EventType.CHUNK_SEARCH]

        def on_event(self, event_type, chat, next_fn, *, session=None, retrieve=None):
            _ = event_type, chat, next_fn, session, retrieve
            return ErrSearchNothing

    mgr.register(_ChunkPlugin())
    mgr.register(PluginSearchEntity())
    mgr.register(PluginSearchParallel(mgr))

    chat = ChatManage(
        query="q",
        knowledge_base_ids=["kb"],
        search_targets=build_search_targets(knowledge_base_ids=["kb"]),
        entity=[],
    )
    err = mgr.trigger(EventType.CHUNK_SEARCH_PARALLEL, chat)
    assert err is ErrSearchNothing or (
        isinstance(err, type(ErrSearchNothing)) and err.error_type == "search_nothing"
    )


def test_remove_duplicate_keeps_first_across_sources():
    rows = [
        {"id": "same", "content": "A", "score": 0.9, "match_type": "vector"},
        {"id": "same", "content": "A", "score": 0.0, "match_type": "graph"},
    ]
    out = remove_duplicate_results(rows)
    assert len(out) == 1
    assert out[0]["match_type"] == "vector"
