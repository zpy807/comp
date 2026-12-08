"""对照官方 Merge 阶段：去重、父块扩展、邻块扩展、FAQ、顺序合并。"""

from __future__ import annotations

from pathlib import Path

from ragbase.chat_pipeline.merge import (
    PluginMerge,
    expand_short_context_with_neighbors,
    group_and_merge_current_content,
    populate_faq_answers,
    remove_duplicate_results,
    resolve_parent_chunks,
    select_input_results,
)
from ragbase.chat_pipeline.types import ChatManage
from ragbase.searchutil.content import build_content_signature, join_chunk_content
from ragbase.store.db import RagbaseChunk, RagbaseKnowledge, RagbaseKnowledgeBase, make_ragbase_session_factory
from ragbase.services.util import new_id


def test_build_content_signature_matches_normalize_md5():
    a = build_content_signature("Hello   World")
    b = build_content_signature("hello world")
    assert a == b
    assert a != ""


def test_join_chunk_content_collapses_contained():
    # 官方：短于 12 字符的子串不当作包含；完整相等或足够长才折叠
    long_a = "abcdefghijkl"  # 12
    long_b = long_a + "mnop"
    assert join_chunk_content(long_b, long_a, "\n\n") == long_b
    assert join_chunk_content(long_a, long_b, "\n\n") == long_b
    assert join_chunk_content("aaa", "bbb", "\n\n") == "aaa\n\nbbb"
    # 过短子串不折叠
    assert "\n\n" in join_chunk_content("abc def", "abc", "\n\n")


def test_remove_duplicate_by_id_and_signature():
    rows = [
        {"id": "1", "content": "Same Text"},
        {"id": "1", "content": "Same Text"},
        {"id": "2", "content": "same   text"},
        {"id": "3", "content": "other"},
    ]
    out = remove_duplicate_results(rows)
    assert [r["id"] for r in out] == ["1", "3"]


def test_select_input_prefers_rerank_and_cuts_search():
    chat = ChatManage(
        knowledge_base_ids=["kb"],
        rerank_top_k=2,
        search_result=[
            {"id": "a", "score": 0.9, "content": "a"},
            {"id": "b", "score": 0.8, "content": "b"},
            {"id": "c", "score": 0.7, "content": "c"},
        ],
    )
    got = select_input_results(chat)
    assert [x["id"] for x in got] == ["a", "b"]
    chat.rerank_result = [{"id": "r1", "score": 1.0, "content": "r"}]
    assert select_input_results(chat)[0]["id"] == "r1"


def test_group_merge_joins_adjacent_indexes():
    rows = [
        {"id": "1", "knowledge_id": "k", "chunk_type": "text", "chunk_index": 0, "content": "A", "score": 0.5},
        {"id": "2", "knowledge_id": "k", "chunk_type": "text", "chunk_index": 1, "content": "B", "score": 0.9},
    ]
    merged = group_and_merge_current_content(rows)
    assert len(merged) == 1
    assert "A" in merged[0]["content"] and "B" in merged[0]["content"]
    assert merged[0]["score"] == 0.9


def test_parent_neighbor_faq_with_db(tmp_path: Path):
    SessionLocal = make_ragbase_session_factory(f"sqlite:///{(tmp_path / 'm.db').as_posix()}")
    with SessionLocal() as session:
        kb = RagbaseKnowledgeBase(id=new_id(), name="kb", type="document", tenant_id=1)
        session.add(kb)
        kid = new_id()
        session.add(
            RagbaseKnowledge(
                id=kid,
                knowledge_base_id=kb.id,
                tenant_id=1,
                title="doc",
                type="file",
                parse_status="completed",
                enable_status="enabled",
            )
        )
        parent_id = new_id()
        c0 = new_id()
        c1 = new_id()
        c2 = new_id()
        session.add_all(
            [
                RagbaseChunk(
                    id=parent_id,
                    tenant_id=1,
                    knowledge_base_id=kb.id,
                    knowledge_id=kid,
                    content="父块全文上下文ABCDEFG",
                    chunk_type="parent_text",
                    chunk_index=0,
                ),
                RagbaseChunk(
                    id=c0,
                    tenant_id=1,
                    knowledge_base_id=kb.id,
                    knowledge_id=kid,
                    content="短",
                    chunk_type="text",
                    chunk_index=0,
                    parent_chunk_id=parent_id,
                    next_chunk_id=c1,
                ),
                RagbaseChunk(
                    id=c1,
                    tenant_id=1,
                    knowledge_base_id=kb.id,
                    knowledge_id=kid,
                    content="邻块补充内容足够长" * 20,
                    chunk_type="text",
                    chunk_index=1,
                    pre_chunk_id=c0,
                    next_chunk_id=c2,
                ),
                RagbaseChunk(
                    id=c2,
                    tenant_id=1,
                    knowledge_base_id=kb.id,
                    knowledge_id=kid,
                    content="再下一段",
                    chunk_type="text",
                    chunk_index=2,
                    pre_chunk_id=c1,
                ),
            ]
        )
        faq_id = new_id()
        session.add(
            RagbaseChunk(
                id=faq_id,
                tenant_id=1,
                knowledge_base_id=kb.id,
                knowledge_id=kid,
                content="Q: 旧\nA: 旧答",
                chunk_type="faq",
                chunk_index=0,
                metadata_json={"question": "标准问", "answer": "标准答", "standard_answer": "标准答"},
            )
        )
        session.commit()

        # 父块扩展
        hits = [
            {
                "id": c0,
                "knowledge_id": kid,
                "chunk_type": "text",
                "chunk_index": 0,
                "parent_chunk_id": parent_id,
                "content": "短",
                "score": 1.0,
            }
        ]
        resolved = resolve_parent_chunks(session, hits)
        assert "父块全文" in resolved[0]["content"]
        assert "短" in resolved[0]["content"]

        # 邻块扩展（短内容）
        short_hit = {
            "id": c0,
            "knowledge_id": kid,
            "chunk_type": "text",
            "chunk_index": 0,
            "content": "短",
            "score": 1.0,
        }
        expanded = expand_short_context_with_neighbors(session, [short_hit])
        assert "邻块补充" in expanded[0]["content"]

        # FAQ
        faq_hits = [{"id": faq_id, "chunk_type": "faq", "content": "Q: 旧\nA: 旧答"}]
        faq_out = populate_faq_answers(session, faq_hits)
        assert "标准问" in faq_out[0]["content"]
        assert "标准答" in faq_out[0]["content"]

        # 整插件
        chat = ChatManage(
            knowledge_base_ids=[kb.id],
            rerank_top_k=10,
            search_result=[
                {
                    "id": c0,
                    "knowledge_id": kid,
                    "chunk_type": "text",
                    "chunk_index": 0,
                    "parent_chunk_id": parent_id,
                    "content": "短",
                    "score": 0.8,
                }
            ],
        )
        err = PluginMerge().on_event(
            "chunk_merge",
            chat,
            lambda: None,
            session=session,
        )
        assert err is None
        assert chat.merge_result
        body = chat.merge_result[0]["content"]
        assert "父块全文" in body or "邻块补充" in body
