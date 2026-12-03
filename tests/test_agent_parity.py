"""Agent 引擎 parity：配置、CRUD、工具目录、SSE、HITL、护栏。"""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from weknora.agent.errors import ConfigError
from weknora.agent.engine import AgentEngine, is_smart_reasoning
from weknora.agent.checkpoint import reset_checkpoints_for_tests
from weknora.agent.hitl import reset_prompts_for_tests
from weknora.agent.stream_queue import reset_resume_hub_for_tests
from weknora.agent.tools.registry import ToolContext, build_registry
from weknora.agent.types import (
    CustomAgentConfig,
    effective_allowed_tools,
    ensure_defaults,
    normalize_allowed_tools,
)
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
    reset_prompts_for_tests()
    reset_checkpoints_for_tests()
    reset_resume_hub_for_tests()
    SessionLocal = make_weknora_session_factory(f"sqlite:///{(tmp_path / 'agent.db').as_posix()}")
    app = FastAPI()
    mount_soft_compat(app)
    mount_weknora_v1(app, SessionLocal, tmp_path)
    mount_page_flow(app, SessionLocal, tmp_path)
    mount_model_routes(app, SessionLocal, tmp_path)
    app.state.session_factory = SessionLocal
    return TestClient(app)


def test_ensure_defaults_and_tool_normalize_null_vs_empty():
    # null / 缺省 → 默认工具
    assert effective_allowed_tools(None) == [
        "search_knowledge",
        "read_document",
        "list_documents",
        "search_conversations",
        "ask_user",
    ]
    # 显式 [] → 不选内置工具
    assert effective_allowed_tools([]) == []

    cfg = ensure_defaults({"agent_mode": "smart-reasoning", "temperature": -1})
    assert cfg["temperature"] == 0.7
    assert cfg["multi_turn_enabled"] is True
    assert cfg["citation_enabled"] is True
    assert cfg["max_iterations"] == 10
    assert is_smart_reasoning(cfg)

    # 旧名归一
    assert normalize_allowed_tools(["knowledge_search", "grep_chunks", "search_knowledge"]) == [
        "search_knowledge"
    ]

    # from_dict 保留 null
    c1 = CustomAgentConfig.from_dict({})
    assert c1.allowed_tools is None
    c2 = CustomAgentConfig.from_dict({"allowed_tools": []})
    assert c2.allowed_tools == []
    c2.ensure_defaults()
    assert c2.allowed_tools == []


def test_crud_and_copy(tmp_path: Path):
    c = _app(tmp_path)
    listed = c.get("/api/v1/agents").json()["data"]
    ids = {a["id"] for a in listed}
    assert "builtin-quick-answer" in ids
    assert "builtin-smart-reasoning" in ids

    created = c.post(
        "/api/v1/agents",
        json={
            "name": "我的助手",
            "description": "测一下",
            "config": {
                "agent_mode": "smart-reasoning",
                "model_id": "local-summary",
                "allowed_tools": ["search_knowledge", "ask_user"],
            },
        },
    )
    assert created.status_code == 200, created.text
    agent = created.json()["data"]
    aid = agent["id"]
    assert agent["description"] == "测一下"
    assert agent["config"]["allowed_tools"] == ["search_knowledge", "ask_user"]

    got = c.get(f"/api/v1/agents/{aid}").json()["data"]
    assert got["name"] == "我的助手"

    patched = c.patch(
        f"/api/v1/agents/{aid}",
        json={"name": "改名助手", "config": {"access_level": "confirm"}},
    )
    assert patched.status_code == 200
    assert patched.json()["data"]["name"] == "改名助手"
    assert patched.json()["data"]["config"]["access_level"] == "confirm"

    copied = c.post(f"/api/v1/agents/{aid}/copy")
    assert copied.status_code == 200
    assert "副本" in copied.json()["data"]["name"]
    assert copied.json()["data"]["id"] != aid

    deleted = c.delete(f"/api/v1/agents/{aid}")
    assert deleted.status_code == 200
    assert c.get(f"/api/v1/agents/{aid}").status_code == 404


def test_type_presets_and_tools_catalog(tmp_path: Path):
    c = _app(tmp_path)
    presets = c.get("/api/v1/agents/type-presets").json()["data"]
    preset_ids = {p["id"] for p in presets}
    assert "rag-qa" in preset_ids
    assert "custom" in preset_ids

    catalog = c.get("/api/v1/agents/tools").json()["data"]
    assert "tools" in catalog
    assert "default_tools" in catalog
    assert "switch_managed_tools" in catalog
    assert "search_knowledge" in catalog["default_tools"]
    assert "web_search" in catalog["switch_managed_tools"] or any(
        t.get("name") == "web_search" for t in catalog["tools"]
    )
    # 工具带 requirement
    sk = next(t for t in catalog["tools"] if t["name"] == "search_knowledge")
    assert "requirement" in sk

    ph = c.get("/api/v1/agents/placeholders").json()["data"]
    assert "agent_system_prompt" in ph


def test_quick_answer_sse_answer_complete(tmp_path: Path):
    c = _app(tmp_path)
    # 建库 + 会话
    kb = c.post("/api/v1/knowledge-bases", json={"name": "kb1", "type": "document"}).json()["data"]
    sess = c.post("/api/v1/sessions", json={"title": "t"}).json()["data"]
    # 用内置快速问答
    with c.stream(
        "POST",
        f"/api/v1/agent-chat/{sess['id']}",
        json={
            "query": "你好",
            "agent_id": "builtin-quick-answer",
            "knowledge_base_ids": [kb["id"]],
        },
    ) as resp:
        assert resp.status_code == 200
        text = "".join(resp.iter_text())
    assert "response_type" in text
    assert '"answer"' in text or "answer" in text
    assert "complete" in text
    # 快速问答走 KnowledgeQA 进度条：官方工具名 knowledge_search（可映射 search_knowledge）
    assert "knowledge_search" in text or "search_knowledge" in text
    assert "tool_call" in text


def test_smart_reasoning_mocked_chat_tool_events(tmp_path: Path):
    c = _app(tmp_path)
    SessionLocal = c.app.state.session_factory
    kb = c.post("/api/v1/knowledge-bases", json={"name": "kb2", "type": "document"}).json()["data"]
    # 手动入库一点内容方便检索
    c.post(
        f"/api/v1/knowledge-bases/{kb['id']}/knowledge/manual",
        json={"title": "产品说明", "content": "WeKnora 是知识库问答系统，支持智能体推理。"},
    )

    calls = {"n": 0}

    def chat_fn(*, messages, tools=None):
        calls["n"] += 1
        if calls["n"] == 1:
            return {
                "content": "我先检索一下",
                "tool_calls": [
                    {
                        "id": "call_sk_1",
                        "name": "search_knowledge",
                        "arguments": {"query": "WeKnora", "knowledge_base_ids": [kb["id"]]},
                    }
                ],
                "finish_reason": "tool_calls",
            }
        return {
            "content": "WeKnora 支持智能体推理。",
            "tool_calls": [],
            "finish_reason": "stop",
        }

    with SessionLocal() as session:
        from common.adapters import LocalFileStore
        from weknora.services.chunk import ChunkService
        from weknora.services.knowledge import KnowledgeService
        from weknora.services.retriever import HybridSearchService

        store = LocalFileStore(tmp_path / "weknora_files")
        engine = AgentEngine(
            session=session,
            knowledge=KnowledgeService(session, store),
            chunks=ChunkService(session),
            retrieve=HybridSearchService(session),
            config=CustomAgentConfig.from_dict(
                {
                    "agent_mode": "smart-reasoning",
                    "model_id": "local-summary",
                    "allowed_tools": ["search_knowledge", "read_document", "ask_user"],
                    "max_iterations": 5,
                }
            ),
            knowledge_base_ids=[kb["id"]],
            chat_fn=chat_fn,
        )
        lines = list(engine.run("WeKnora 是什么", req_id="r1", assistant_message_id="a1"))

    blob = "".join(lines)
    assert "tool_call" in blob
    assert "tool_result" in blob
    assert "answer" in blob or "complete" in blob
    assert "search_knowledge" in blob
    assert "complete" in blob


def test_agent_forces_knowledge_search_before_direct_answer(tmp_path: Path):
    """有知识库时，即使模型想直接答，也必须先跑 search_knowledge。"""
    c = _app(tmp_path)
    SessionLocal = c.app.state.session_factory
    kb = c.post("/api/v1/knowledge-bases", json={"name": "force-kb", "type": "document"}).json()["data"]

    calls = {"n": 0}

    def chat_fn(*, messages, tools=None):
        calls["n"] += 1
        # 预检索后仍想跳过工具直接答
        return {
            "content": "装备保障部负责装备全寿命管理……",
            "tool_calls": [],
            "finish_reason": "stop",
        }

    with SessionLocal() as session:
        from common.adapters import LocalFileStore
        from weknora.services.chunk import ChunkService
        from weknora.services.knowledge import KnowledgeService
        from weknora.services.retriever import HybridSearchService

        engine = AgentEngine(
            session=session,
            knowledge=KnowledgeService(session, LocalFileStore(tmp_path / "files")),
            chunks=ChunkService(session),
            retrieve=HybridSearchService(session),
            config=CustomAgentConfig.from_dict(
                {
                    "agent_mode": "smart-reasoning",
                    "model_id": "local-summary",
                    "allowed_tools": ["search_knowledge", "ask_user"],
                    "max_iterations": 5,
                }
            ),
            knowledge_base_ids=[kb["id"]],
            chat_fn=chat_fn,
        )
        lines = list(engine.run("装备保障部的职责", req_id="r-force", assistant_message_id="a-force"))

    blob = "".join(lines)
    assert "search_knowledge" in blob
    assert "tool_call" in blob
    assert "tool_result" in blob
    assert calls["n"] >= 1


def test_allowed_tools_empty_blocks_retrieval():
    reg = build_registry([])
    # 空白名单不注册 search_knowledge 实现；命中 stub/未知应失败
    assert not any(
        n == "search_knowledge" and n in effective_allowed_tools([])
        for n in ["search_knowledge"]
    )
    # 引擎侧：白名单空时不应自动发起检索
    engine = AgentEngine(
        config=CustomAgentConfig.from_dict(
            {"agent_mode": "smart-reasoning", "allowed_tools": [], "max_iterations": 2}
        ),
        tool_registry=reg,
    )
    # 无模型时 extractive：没有 search_knowledge → 直接文本回答
    bus_events = []
    from weknora.agent.events import EventBus

    bus = EventBus(request_id="x")
    bus.subscribe(bus_events.append)
    state = engine.Execute("随便问", event_bus=bus, llm_context=[])
    assert state.is_complete
    tool_calls = [
        e for e in bus_events if e.get("response_type") == "tool_call"
    ]
    assert not any(
        (e.get("data") or {}).get("tool_name") == "search_knowledge" for e in tool_calls
    )


def test_mcp_sandbox_execute_raises_config_error():
    reg = build_registry(None)
    ctx = ToolContext(
        session=None,
        knowledge=None,
        chunks=None,
        retrieve=None,
    )
    for name in ("shell_exec", "discover_mcp_tools", "call_mcp_tool"):
        try:
            reg.execute(ctx, name, {"query": "x"})
            raise AssertionError(f"{name} should raise ConfigError")
        except ConfigError as exc:
            assert name.split("_")[0] in str(exc).lower() or "Scope A" in str(exc) or "不在" in str(exc)
    # web_search 已实现：未授权时返回失败结果，而不是 ConfigError 桩
    web = reg.execute(ctx, "web_search", {"query": "x"})
    assert web.success is False
    msg = f"{web.error or ''}{web.output or ''}"
    assert "allowed_tools" in msg or "未授权" in msg


def test_access_level_confirm_creates_pending_prompt(tmp_path: Path):
    reset_prompts_for_tests()
    SessionLocal = make_weknora_session_factory(f"sqlite:///{(tmp_path / 'hitl.db').as_posix()}")
    from weknora.api.agent_routes import get_pending_store

    store = get_pending_store()

    def chat_fn(*, messages, tools=None):
        return {
            "content": "",
            "tool_calls": [
                {
                    "id": "call_ask",
                    "name": "ask_user",
                    "arguments": {"question": "需要我继续吗？"},
                }
            ],
            "finish_reason": "tool_calls",
        }

    with SessionLocal() as session:
        from common.adapters import LocalFileStore
        from weknora.services.chunk import ChunkService
        from weknora.services.knowledge import KnowledgeService
        from weknora.services.retriever import HybridSearchService

        store_fs = LocalFileStore(tmp_path / "files")
        engine = AgentEngine(
            session=session,
            knowledge=KnowledgeService(session, store_fs),
            chunks=ChunkService(session),
            retrieve=HybridSearchService(session),
            config=CustomAgentConfig.from_dict(
                {
                    "agent_mode": "smart-reasoning",
                    "access_level": "confirm",
                    "allowed_tools": ["ask_user"],
                    "max_iterations": 3,
                }
            ),
            pending_store=store,
            chat_fn=chat_fn,
        )
        lines = list(engine.run("问一下", req_id="r2", assistant_message_id="a2"))

    blob = "".join(lines)
    assert "agent_prompt_required" in blob
    pending = store.list_pending()
    assert len(pending) >= 1
    pid = pending[0]["pending_id"]

    # 先起 HTTP 再答复（注意 _app 会清空 prompt，需重新挂一条）
    c = _app(tmp_path)
    from weknora.api.agent_routes import get_pending_store as gps

    gps().create(
        {
            "pending_id": pid,
            "kind": "ask_user",
            "question": "需要我继续吗？",
            "status": "pending",
        }
    )
    resp = c.post(
        f"/api/v1/agent/prompts/{pid}",
        json={"kind": "ask_user", "response": {"answer": "继续"}},
    )
    assert resp.status_code == 200, resp.text
    # 无挂起快照时不能伪称已续跑
    assert resp.json().get("resumed") is False


def test_delete_model_blocked_when_agent_references(tmp_path: Path):
    c = _app(tmp_path)
    mid = c.post(
        "/api/v1/models",
        json={
            "name": "agent-chat-model",
            "type": "KnowledgeQA",
            "source": "remote",
            "parameters": {"provider": "openai", "base_url": "https://api.openai.com/v1"},
        },
    ).json()["data"]["id"]
    agent = c.post(
        "/api/v1/agents",
        json={"name": "绑定模型", "config": {"model_id": mid, "agent_mode": "quick-answer"}},
    )
    assert agent.status_code == 200, agent.text
    d = c.delete(f"/api/v1/models/{mid}").json()
    assert d["error"]["code"] == 2300
    assert d["error"]["details"]["agent_total"] >= 1
