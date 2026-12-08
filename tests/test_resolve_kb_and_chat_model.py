"""对照官方 resolveKnowledgeBases / resolveChatModelID。"""

from __future__ import annotations

import pytest

from ragbase.agent.types import CustomAgentConfig
from ragbase.services.session_qa_helpers import (
    BUILTIN_WIKI_FIXER_ID,
    resolve_chat_model_id,
    resolve_knowledge_bases,
    resolve_knowledge_bases_from_agent,
    uses_workspace_model_fallback,
)
from ragbase.types.caller_context import (
    TenantAPIKeyScope,
    clear_access_context,
    with_tenant_api_key_scope,
)


def setup_function():
    clear_access_context()


def teardown_function():
    clear_access_context()


def test_explicit_mention_wins():
    agent = CustomAgentConfig.from_dict(
        {
            "kb_selection_mode": "selected",
            "knowledge_bases": ["agent-kb"],
            "retrieve_kb_only_when_mentioned": True,
        }
    )
    kb_ids, kn_ids = resolve_knowledge_bases(
        knowledge_base_ids=["mention-kb"],
        knowledge_ids=["doc-1"],
        agent=agent,
    )
    assert kb_ids == ["mention-kb"]
    assert kn_ids == ["doc-1"]


def test_retrieve_only_when_mentioned_clears_without_mention():
    agent = CustomAgentConfig.from_dict(
        {
            "kb_selection_mode": "selected",
            "knowledge_bases": ["agent-kb"],
            "retrieve_kb_only_when_mentioned": True,
        }
    )
    kb_ids, kn_ids = resolve_knowledge_bases(agent=agent)
    assert kb_ids == []
    assert kn_ids == []


def test_retrieve_only_when_mentioned_uses_question_origin_anchor():
    agent = CustomAgentConfig.from_dict(
        {
            "kb_selection_mode": "selected",
            "knowledge_bases": ["anchor-kb", "other"],
            "retrieve_kb_only_when_mentioned": True,
        }
    )
    kb_ids, _ = resolve_knowledge_bases(
        agent=agent, question_origin_kb_id="anchor-kb"
    )
    assert kb_ids == ["anchor-kb"]


def test_agent_selected_and_none_modes():
    selected = CustomAgentConfig.from_dict(
        {"kb_selection_mode": "selected", "knowledge_bases": ["a", "b"]}
    )
    assert resolve_knowledge_bases_from_agent(selected) == ["a", "b"]
    none = CustomAgentConfig.from_dict({"kb_selection_mode": "none", "knowledge_bases": ["a"]})
    assert resolve_knowledge_bases_from_agent(none) == []


def test_agent_all_mode_lists_own_and_shared():
    agent = CustomAgentConfig.from_dict({"kb_selection_mode": "all"})
    got = resolve_knowledge_bases_from_agent(
        agent,
        agent_tenant_id=1,
        session_tenant_id=1,
        list_own_kb_ids=lambda: ["own-1"],
        list_shared_kb_ids=lambda: ["shared-1", "own-1"],
    )
    assert got == ["own-1", "shared-1"]


def test_shared_agent_all_skips_caller_shared_kbs():
    agent = CustomAgentConfig.from_dict({"kb_selection_mode": "all"})
    got = resolve_knowledge_bases_from_agent(
        agent,
        agent_tenant_id=2,
        session_tenant_id=1,
        list_own_kb_ids=lambda: ["agent-own"],
        list_shared_kb_ids=lambda: ["caller-shared"],
    )
    assert got == ["agent-own"]


def test_api_key_scope_intersects_implicit_kbs():
    token = with_tenant_api_key_scope(
        TenantAPIKeyScope(full_access=False, knowledge_base_ids=("kb-a",))
    )
    try:
        agent = CustomAgentConfig.from_dict(
            {"kb_selection_mode": "selected", "knowledge_bases": ["kb-a", "kb-b"]}
        )
        kb_ids, _ = resolve_knowledge_bases(agent=agent)
        assert kb_ids == ["kb-a"]
    finally:
        from ragbase.types.caller_context import reset_tenant_api_key_scope

        reset_tenant_api_key_scope(token)


def test_api_key_rejects_knowledge_ids():
    token = with_tenant_api_key_scope(
        TenantAPIKeyScope(full_access=False, knowledge_base_ids=("kb-a",))
    )
    try:
        with pytest.raises(PermissionError):
            resolve_knowledge_bases(knowledge_ids=["doc-1"])
    finally:
        from ragbase.types.caller_context import reset_tenant_api_key_scope

        reset_tenant_api_key_scope(token)


def test_chat_model_priority_override_then_agent(tmp_path):
    from ragbase.services.model import ModelService
    from ragbase.store.db import make_ragbase_session_factory

    factory = make_ragbase_session_factory(f"sqlite:///{tmp_path / 'm.db'}")
    session = factory()
    ModelService(session).EnsureSeedBuiltins(1)
    session.commit()

    agent = CustomAgentConfig.from_dict({"model_id": "local-summary"})
    mid, tid = resolve_chat_model_id(
        session=session,
        agent=agent,
        summary_model_id="local-summary",
        tenant_id=1,
    )
    assert mid == "local-summary"
    assert tid == 1

    # 无覆盖时用智能体
    mid2, _ = resolve_chat_model_id(session=session, agent=agent, tenant_id=1)
    assert mid2 == "local-summary"
    session.close()


def test_chat_model_requires_model_for_custom_agent():
    agent = CustomAgentConfig.from_dict({"model_id": ""})
    with pytest.raises(ValueError, match="not configured"):
        resolve_chat_model_id(agent=agent, agent_id="custom-1", is_builtin=False)


def test_builtin_allows_workspace_fallback():
    assert uses_workspace_model_fallback(
        agent_id=BUILTIN_WIKI_FIXER_ID, is_builtin=True
    )
    agent = CustomAgentConfig.from_dict({"model_id": ""})
    mid, _ = resolve_chat_model_id(
        agent=agent,
        agent_id=BUILTIN_WIKI_FIXER_ID,
        is_builtin=True,
        summary_model_id="fallback-model",
    )
    assert mid == "fallback-model"


def test_resolve_knowledge_qa_rerank_keeps_override(tmp_path):
    from ragbase.retrieve.types import RetrievalConfig
    from ragbase.services.model import ModelService
    from ragbase.services.session_qa_helpers import resolve_knowledge_qa_rerank_model
    from ragbase.store.db import make_ragbase_session_factory

    factory = make_ragbase_session_factory(f"sqlite:///{tmp_path / 'rr.db'}")
    session = factory()
    ModelService(session).EnsureSeedBuiltins(1)
    session.commit()

    assert (
        resolve_knowledge_qa_rerank_model(
            session=session, current="agent-rerank", tenant_id=1
        )
        == "agent-rerank"
    )
    filled = resolve_knowledge_qa_rerank_model(
        session=session,
        current="",
        tenant_id=1,
        retrieval_config=RetrievalConfig(rerank_model_id="tenant-rerank"),
    )
    assert filled == "tenant-rerank"
    auto = resolve_knowledge_qa_rerank_model(session=session, current="", tenant_id=1)
    assert auto == "local-rerank"
    session.close()
