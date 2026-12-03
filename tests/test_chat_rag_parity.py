"""第一波对话/RAG 金标：空命中硬兜底、未选库不绑库、假向量门禁、能力位诚实。"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from weknora.agent.quick_answer import run_quick_answer
from weknora.agent.types import CustomAgentConfig
from weknora.api.model_routes import mount_model_routes
from weknora.api.page_flow_routes import mount_page_flow
from weknora.api.soft_compat_routes import mount_soft_compat
from weknora.api.v1_routes import mount_weknora_v1
from weknora.services.model import (
    reset_default_settings_for_tests,
    reset_memory_agents_for_tests,
    reset_memory_config_for_tests,
)
from weknora.store.db import make_weknora_session_factory


def _app(tmp_path: Path) -> TestClient:
    reset_default_settings_for_tests()
    reset_memory_config_for_tests()
    reset_memory_agents_for_tests()
    SessionLocal = make_weknora_session_factory(f"sqlite:///{(tmp_path / 'rag.db').as_posix()}")
    app = FastAPI()
    mount_soft_compat(app)
    mount_weknora_v1(app, SessionLocal, tmp_path)
    mount_page_flow(app, SessionLocal, tmp_path)
    mount_model_routes(app, SessionLocal, tmp_path)
    app.state.session_factory = SessionLocal
    return TestClient(app)


def test_capabilities_org_enabled():
    from fastapi import FastAPI

    app = FastAPI()
    mount_soft_compat(app)
    c = TestClient(app)
    caps = c.get("/api/v1/system/capabilities").json()["data"]["capabilities"]
    # 组织 HTTP 已接真实现；IM/沙箱仍未移植
    assert caps["organizations"]["supported"] is True
    assert caps["integrations.im"]["supported"] is False
    assert caps["settings.sandbox"]["supported"] is False
    assert caps["auth"]["mode"] == "soft-compat-dev"


def test_zero_hit_fallback_fixed_strategy(tmp_path: Path):
    """检索为空走 fixed 兜底；进度条 knowledge_search 仍会发出。"""
    c = _app(tmp_path)
    SessionLocal = c.app.state.session_factory
    kb = c.post("/api/v1/knowledge-bases", json={"name": "empty-kb", "type": "document"}).json()[
        "data"
    ]

    class _EmptyRetrieve:
        def HybridSearch(self, *_a, **_k):
            return []

    chunks: list[str] = []
    with SessionLocal() as session:
        for line in run_quick_answer(
            session=session,
            retrieve=_EmptyRetrieve(),
            config=CustomAgentConfig.from_dict(
                {
                    "agent_mode": "quick-answer",
                    "model_id": "local-summary",
                    "fallback_strategy": "fixed",
                    "fallback_response": "知识库未命中固定回复",
                }
            ),
            query="装备保障部的职责是什么",
            knowledge_base_ids=[kb["id"]],
        ):
            chunks.append(line)
    text = "".join(chunks)
    assert "知识库未命中固定回复" in text
    # 官方进度工具名 knowledge_search（前端可映射为 search_knowledge）
    assert "knowledge_search" in text or "search_knowledge" in text


def test_pipeline_assembles_rag_stages():
    from weknora.chat_pipeline.runner import assemble_pipeline, chat_manage_from_agent
    from weknora.chat_pipeline.types import EventType

    chat = chat_manage_from_agent(
        query="q",
        config=CustomAgentConfig.from_dict(
            {
                "model_id": "local-summary",
                "agent_mode": "quick-answer",
                "multi_turn_enabled": True,
                "history_turns": 5,
            }
        ),
        knowledge_base_ids=["kb1"],
    )
    stages = assemble_pipeline(chat)
    assert stages == [
        EventType.LOAD_HISTORY,
        EventType.MEMORY_RECALL,
        EventType.QUERY_UNDERSTAND,
        EventType.CHUNK_SEARCH_PARALLEL,
        EventType.CHUNK_RERANK,
        EventType.CHUNK_MERGE,
        EventType.FILTER_TOP_K,
        EventType.INTO_CHAT_MESSAGE,
        EventType.CHAT_COMPLETION_STREAM,
    ]
    pure = chat_manage_from_agent(
        query="hi",
        config=CustomAgentConfig.from_dict(
            {"model_id": "local-summary", "multi_turn_enabled": False}
        ),
        knowledge_base_ids=[],
    )
    assert assemble_pipeline(pure) == [
        EventType.MEMORY_RECALL,
        EventType.CHAT_COMPLETION_STREAM,
    ]


def test_references_event_emitted_before_answer(tmp_path: Path):
    """官方：references 在 answer 之前。"""
    c = _app(tmp_path)
    SessionLocal = c.app.state.session_factory
    kb = c.post("/api/v1/knowledge-bases", json={"name": "kb-ref", "type": "document"}).json()[
        "data"
    ]

    class Hit:
        def to_dict(self):
            return {
                "id": "c1",
                "chunk_id": "c1",
                "knowledge_id": "k1",
                "chunk_type": "text",
                "chunk_index": 0,
                "content": "装备保障部负责装备调配",
                "score": 0.9,
                "knowledge_title": "doc",
            }

    class _One:
        def HybridSearch(self, *_a, **_k):
            return [Hit()]

    types_order: list[str] = []
    with SessionLocal() as session:
        for line in run_quick_answer(
            session=session,
            retrieve=_One(),
            config=CustomAgentConfig.from_dict(
                {
                    "model_id": "local-summary",
                    "multi_turn_enabled": False,
                    "enable_rewrite": False,
                }
            ),
            query="装备保障",
            knowledge_base_ids=[kb["id"]],
        ):
            if not line.startswith("data:"):
                continue
            import json

            payload = json.loads(line[len("data:") :].strip())
            rt = payload.get("response_type")
            if rt in {"references", "answer", "complete"} and (
                not types_order or types_order[-1] != rt
            ):
                types_order.append(rt)
    assert "references" in types_order
    assert "answer" in types_order
    assert types_order.index("references") < types_order.index("answer")


def test_conversation_defaults_then_agent_override():
    """官方：先 conversation（top_k=30 等），智能体 >0 才覆盖。"""
    from weknora.config.conversation import load_conversation_config, reset_conversation_config_for_tests
    from weknora.services.session_qa_helpers import (
        apply_agent_overrides_to_chat_manage,
        chat_manage_from_conversation,
    )

    reset_conversation_config_for_tests()
    from weknora.config.prompt_templates import reset_prompt_templates_for_tests

    reset_prompt_templates_for_tests()
    conv = load_conversation_config(force=True)
    assert conv.embedding_top_k == 30
    assert conv.rerank_top_k == 30
    assert conv.vector_threshold == 0.2
    assert conv.rerank_threshold == 0.3
    assert conv.fallback_strategy == "model"
    assert "{{query}}" in (conv.fallback_prompt or "")

    cm = chat_manage_from_conversation(
        query="q",
        knowledge_base_ids=["kb"],
        chat_model_id="local-summary",
        conv=conv,
    )
    assert cm.embedding_top_k == 30
    assert cm.rerank_top_k == 30
    assert cm.vector_threshold == 0.2

    agent = CustomAgentConfig.from_dict(
        {
            "model_id": "local-summary",
            "embedding_top_k": 10,
            "rerank_top_k": 5,
            "vector_threshold": 0.5,
        }
    )
    apply_agent_overrides_to_chat_manage(cm, agent)
    assert cm.embedding_top_k == 10
    assert cm.rerank_top_k == 5
    assert cm.vector_threshold == 0.5


def test_no_kb_ids_skips_search_tool_events(tmp_path: Path):
    """未选库 = 纯聊天：不发 search_knowledge 步骤。"""
    c = _app(tmp_path)
    SessionLocal = c.app.state.session_factory
    # 先建一个库，确保「默默绑第一个」若还在会踩坑
    c.post("/api/v1/knowledge-bases", json={"name": "other", "type": "document"})

    class _Boom:
        def HybridSearch(self, *_a, **_k):
            raise AssertionError("未选库时不应检索")

    chunks: list[str] = []
    with SessionLocal() as session:
        for line in run_quick_answer(
            session=session,
            retrieve=_Boom(),
            config=CustomAgentConfig.from_dict(
                {"agent_mode": "quick-answer", "model_id": "local-summary"}
            ),
            query="你好",
            knowledge_base_ids=[],
        ):
            chunks.append(line)
    text = "".join(chunks)
    assert "search_knowledge" not in text
    assert "knowledge_search" not in text
    assert "answer" in text or "complete" in text


def test_resolve_kb_ids_mode_all_binds_all_not_first_only(tmp_path: Path):
    """官方：请求空库 + 智能体 kb_selection_mode=all → 解析为租户下全部库，不是默默绑第一个。"""
    c = _app(tmp_path)
    c.post("/api/v1/knowledge-bases", json={"name": "kb-a", "type": "document"})
    c.post("/api/v1/knowledge-bases", json={"name": "kb-b", "type": "document"})
    sess = c.post("/api/v1/sessions", json={"title": "t"}).json()["data"]
    with c.stream(
        "POST",
        f"/api/v1/agent-chat/{sess['id']}",
        json={"query": "你好", "agent_id": "builtin-quick-answer", "knowledge_base_ids": []},
    ) as resp:
        assert resp.status_code == 200
        text = "".join(resp.iter_text())
    # mode=all 会检索，进度工具名对齐官方 knowledge_search
    assert "knowledge_search" in text or "search_knowledge" in text


def test_resolve_kb_ids_mode_none_is_pure_chat(tmp_path: Path):
    """官方：kb_selection_mode=none 且请求未点名库 → 纯聊天，不发检索进度。"""
    c = _app(tmp_path)
    c.post("/api/v1/knowledge-bases", json={"name": "kb-a", "type": "document"})
    created = c.post(
        "/api/v1/agents",
        json={
            "name": "no-kb",
            "config": {
                "agent_mode": "quick-answer",
                "model_id": "local-summary",
                "kb_selection_mode": "none",
                "multi_turn_enabled": True,
                "history_turns": 5,
            },
        },
    )
    assert created.status_code == 200, created.text
    agent_id = created.json()["data"]["id"]
    sess = c.post("/api/v1/sessions", json={"title": "t"}).json()["data"]
    with c.stream(
        "POST",
        f"/api/v1/agent-chat/{sess['id']}",
        json={"query": "你好", "agent_id": agent_id, "knowledge_base_ids": []},
    ) as resp:
        assert resp.status_code == 200
        text = "".join(resp.iter_text())
    assert "search_knowledge" not in text
    assert "knowledge_search" not in text
    assert "answer" in text or "complete" in text


def test_bag_embedding_gate_skips_vector_pass(tmp_path: Path):
    c = _app(tmp_path)
    SessionLocal = c.app.state.session_factory
    kb = c.post("/api/v1/knowledge-bases", json={"name": "kb-vec", "type": "document"}).json()[
        "data"
    ]
    calls: list[bool] = []

    class _Spy:
        def HybridSearch(self, _kb, params):
            calls.append(bool(getattr(params, "disable_vector_match", False)))
            return []

    with SessionLocal() as session:
        list(
            run_quick_answer(
                session=session,
                retrieve=_Spy(),
                config=CustomAgentConfig.from_dict({"model_id": "local-summary"}),
                query="测试",
                knowledge_base_ids=[kb["id"]],
            )
        )
    # 官方 PluginSearch 不再「先关键词再向量」双趟；本地 bag 向量由 HybridSearch 内部处理
    assert len(calls) >= 1
    assert calls[0] is False


def test_rerank_top_k_truncates(tmp_path: Path):
    c = _app(tmp_path)
    SessionLocal = c.app.state.session_factory
    kb = c.post("/api/v1/knowledge-bases", json={"name": "kb-rr", "type": "document"}).json()[
        "data"
    ]

    class Hit:
        def __init__(self, i: int):
            self._i = i

        def to_dict(self):
            # 不同 knowledge_id + 非相邻 index，避免 Merge 顺序合并后只剩 1 条；
            # 正文要足够不同，避免 removePartialOverlaps 跨库近重复剔除。
            return {
                "id": f"c{self._i}",
                "chunk_id": f"c{self._i}",
                "knowledge_id": f"k{self._i}",
                "chunk_type": "text",
                "chunk_index": self._i * 10,
                "content": (
                    f"专属段落{self._i}："
                    f"关于装备保障方案编号 A{self._i}00 的独立要求与指标集合，"
                    f"不与其它命中共享关键条款。"
                ),
                "score": 1.0 - self._i * 0.01,
                "knowledge_title": "doc",
            }

    class _Many:
        def HybridSearch(self, *_a, **_k):
            return [Hit(i) for i in range(8)]

    refs_n = 0
    with SessionLocal() as session:
        for line in run_quick_answer(
            session=session,
            retrieve=_Many(),
            config=CustomAgentConfig.from_dict(
                {
                    "model_id": "local-summary",
                    "embedding_top_k": 10,
                    "rerank_top_k": 2,
                }
            ),
            query="装备保障",
            knowledge_base_ids=[kb["id"]],
        ):
            if "knowledge_references" in line or '"refs"' in line:
                pass
            if line.startswith("data:") and "complete" in line:
                import json

                payload = json.loads(line[len("data:") :].strip())
                data = payload.get("data") or payload
                refs = data.get("knowledge_references") or data.get("refs") or []
                if refs:
                    refs_n = len(refs)
    assert refs_n == 2
