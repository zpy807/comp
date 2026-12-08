"""对照官方 SearchTargets / HasKnowledgeRetrievalScope。"""

from ragbase.types.search_scope import (
    SEARCH_TARGET_KB,
    SEARCH_TARGET_KNOWLEDGE,
    build_search_targets,
    has_knowledge_retrieval_scope,
)


def test_has_scope_kb_or_knowledge_or_targets():
    assert has_knowledge_retrieval_scope(None, ["kb1"], None) is True
    assert has_knowledge_retrieval_scope(None, [], ["k1"]) is True
    assert has_knowledge_retrieval_scope(None, [], []) is False
    targets = build_search_targets(knowledge_base_ids=["kb1"])
    assert has_knowledge_retrieval_scope(targets, [], []) is True


def test_build_targets_full_kb_and_file_scope():
    targets = build_search_targets(knowledge_base_ids=["kb1", "kb2"])
    assert len(targets) == 2
    assert all(t.type == SEARCH_TARGET_KB for t in targets)

    file_targets = build_search_targets(
        knowledge_base_ids=["kb1"],
        knowledge_ids=["doc1", "doc2"],
    )
    # 全库已覆盖 kb1 且无 tag → 不再单独建文件目标（官方跳过已全库搜索的 KB）
    assert all(t.type == SEARCH_TARGET_KB for t in file_targets)

    only_files = build_search_targets(
        knowledge_base_ids=[],
        knowledge_ids=["doc1"],
        knowledge_rows=[{"id": "doc1", "knowledge_base_id": "kb9"}],
    )
    assert len(only_files) == 1
    assert only_files[0].type == SEARCH_TARGET_KNOWLEDGE
    assert only_files[0].knowledge_ids == ["doc1"]
    assert only_files[0].disable_recall_thresholds is True


def test_document_tag_scope_needs_resolved_knowledge_ids():
    # 官方：文档库标签未解析到文档则跳过目标
    empty = build_search_targets(
        knowledge_base_ids=["kb1"],
        tag_scopes=[{"knowledge_base_id": "kb1", "tag_ids": ["t1", "t2"]}],
        kb_rows=[{"id": "kb1", "type": "document", "tenant_id": 1}],
        resolved_tag_knowledge_ids={"kb1": []},
    )
    assert empty == []

    targets = build_search_targets(
        knowledge_base_ids=["kb1"],
        tag_scopes=[{"knowledge_base_id": "kb1", "tag_ids": ["t1", "t2"]}],
        kb_rows=[{"id": "kb1", "type": "document", "tenant_id": 1}],
        resolved_tag_knowledge_ids={"kb1": ["doc-a"]},
    )
    assert len(targets) == 1
    assert targets[0].type == SEARCH_TARGET_KNOWLEDGE
    assert targets[0].knowledge_ids == ["doc-a"]
    assert targets[0].scope_tag_ids == ["t1", "t2"]
    assert targets[0].disable_recall_thresholds is True


def test_faq_tag_scope_keeps_tag_ids():
    targets = build_search_targets(
        knowledge_base_ids=["kb1"],
        tag_scopes=[{"knowledge_base_id": "kb1", "tag_ids": ["t1", "t2"]}],
        kb_rows=[{"id": "kb1", "type": "faq", "tenant_id": 1}],
    )
    assert len(targets) == 1
    assert targets[0].type == SEARCH_TARGET_KB
    assert targets[0].tag_ids == ["t1", "t2"]
    assert targets[0].disable_recall_thresholds is True
