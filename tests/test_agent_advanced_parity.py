"""Agent 进阶能力：HITL 真续跑、web/wiki/graph/data/协作。"""

from __future__ import annotations

import json
import time
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from weknora.agent.checkpoint import get_checkpoint_store, reset_checkpoints_for_tests
from weknora.agent.collaboration import reset_collaboration_for_tests
from weknora.agent.engine import AgentEngine
from weknora.agent.events import EventBus
from weknora.agent.hitl import reset_prompts_for_tests
from weknora.agent.stream_queue import reset_resume_hub_for_tests
from weknora.agent.tools.graph_tools import seed_entity, seed_relation
from weknora.agent.tools.registry import ToolContext, build_registry
from weknora.agent.types import CustomAgentConfig, ToolResult
from weknora.api.agent_routes import get_pending_store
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
    reset_collaboration_for_tests()
    SessionLocal = make_weknora_session_factory(f"sqlite:///{(tmp_path / 'adv.db').as_posix()}")
    app = FastAPI()
    mount_soft_compat(app)
    mount_weknora_v1(app, SessionLocal, tmp_path)
    mount_page_flow(app, SessionLocal, tmp_path)
    mount_model_routes(app, SessionLocal, tmp_path)
    app.state.session_factory = SessionLocal
    return TestClient(app)


def test_hitl_ask_user_resolve_continue_stream(tmp_path: Path):
    # 先起 HTTP（会 reset），再挂起，避免 checkpoint 被清掉
    c = _app(tmp_path)
    SessionLocal = c.app.state.session_factory
    store = get_pending_store()
    calls = {"n": 0}

    def chat_fn(*, messages, tools=None):
        calls["n"] += 1
        if calls["n"] == 1:
            return {
                "content": "",
                "tool_calls": [
                    {
                        "id": "call_ask",
                        "name": "ask_user",
                        "arguments": {"question": "继续吗？"},
                    }
                ],
                "finish_reason": "tool_calls",
            }
        return {
            "content": "好的，已根据你的回答继续。",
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
                    "access_level": "confirm",
                    "allowed_tools": ["ask_user"],
                    "max_iterations": 5,
                }
            ),
            session_id="sess-hitl",
            pending_store=store,
            chat_fn=chat_fn,
        )
        lines = list(engine.run("问一下", req_id="r1", assistant_message_id="asst-1"))

    blob = "".join(lines)
    assert "agent_prompt_required" in blob
    assert "run_suspended" in blob

    pending = store.list_pending()
    assert pending
    pid = pending[0]["pending_id"]
    assert get_checkpoint_store().get(pid) is not None

    resp = c.post(
        f"/api/v1/agent/prompts/{pid}",
        json={"kind": "ask_user", "response": {"answer": "继续吧"}},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json().get("resumed") is True

    stream = c.get(
        "/api/v1/sessions/continue-stream/sess-hitl",
        params={"message_id": "asst-1", "resume_pending_id": pid},
    )
    assert stream.status_code == 200, stream.text
    body = stream.text
    assert "run_resumed" in body or "agent_prompt_resolved" in body
    assert "tool_result" in body or "answer" in body
    assert "complete" in body


def test_confirm_write_approve_and_reject(tmp_path: Path):
    reset_prompts_for_tests()
    reset_checkpoints_for_tests()
    SessionLocal = make_weknora_session_factory(f"sqlite:///{(tmp_path / 'write.db').as_posix()}")
    store = get_pending_store()

    # 准备一条可编辑分块
    with SessionLocal() as session:
        from common.adapters import LocalFileStore
        from weknora.services.chunk import ChunkService
        from weknora.services.knowledge import KnowledgeService
        from weknora.services.knowledge_base import KnowledgeBaseService
        from weknora.services.retriever import HybridSearchService

        kb = KnowledgeBaseService(session).CreateKnowledgeBase("kb-write")
        kn = KnowledgeService(session, LocalFileStore(tmp_path / "files")).CreateManualKnowledge(
            kb.id, "doc", "hello world"
        )
        chunks = ChunkService(session).ListKnowledgeChunks(kn.id)
        assert chunks
        chunk_id = chunks[0].id
        session.commit()

        approve_calls = {"n": 0}

        def chat_approve(*, messages, tools=None):
            approve_calls["n"] += 1
            if approve_calls["n"] == 1:
                return {
                    "content": "",
                    "tool_calls": [
                        {
                            "id": "call_edit",
                            "name": "propose_chunk_edit",
                            "arguments": {"chunk_id": chunk_id, "content": "edited"},
                        }
                    ],
                    "finish_reason": "tool_calls",
                }
            return {"content": "改完了", "tool_calls": [], "finish_reason": "stop"}

        engine = AgentEngine(
            session=session,
            knowledge=KnowledgeService(session, LocalFileStore(tmp_path / "files")),
            chunks=ChunkService(session),
            retrieve=HybridSearchService(session),
            config=CustomAgentConfig.from_dict(
                {
                    "agent_mode": "smart-reasoning",
                    "access_level": "confirm",
                    "allowed_tools": ["propose_chunk_edit"],
                    "max_iterations": 5,
                }
            ),
            session_id="s-write",
            pending_store=store,
            chat_fn=chat_approve,
        )
        lines = list(engine.run("改分块", req_id="rw", assistant_message_id="aw"))
        assert "tool_approval_required" in "".join(lines)
        assert "run_suspended" in "".join(lines)
        pid = store.list_pending()[0]["pending_id"]

        # approve via engine.resume 直测
        snap = get_checkpoint_store().get(pid)
        assert snap is not None
        bus = EventBus(request_id="rw", assistant_message_id="aw")
        events = []
        bus.subscribe(events.append)
        state = engine.resume(snap, {"kind": "tool_approval", "decision": "approve"}, event_bus=bus)
        assert state.is_complete
        types = [e.get("response_type") for e in events]
        assert "tool_approval_resolved" in types
        assert "run_resumed" in types
        assert "complete" in types
        ch = ChunkService(session).GetChunkByIDOnly(chunk_id)
        assert ch.content == "edited"
        session.commit()
        knowledge_id = kn.id

    # reject 路径
    reset_prompts_for_tests()
    reset_checkpoints_for_tests()
    with SessionLocal() as session:
        from common.adapters import LocalFileStore
        from weknora.services.chunk import ChunkService
        from weknora.services.knowledge import KnowledgeService
        from weknora.services.retriever import HybridSearchService

        chunks = ChunkService(session).ListKnowledgeChunks(knowledge_id)
        chunk_id = chunks[0].id
        reject_calls = {"n": 0}

        def chat_reject(*, messages, tools=None):
            reject_calls["n"] += 1
            if reject_calls["n"] == 1:
                return {
                    "content": "",
                    "tool_calls": [
                        {
                            "id": "call_edit2",
                            "name": "propose_chunk_edit",
                            "arguments": {"chunk_id": chunk_id, "content": "should-not"},
                        }
                    ],
                    "finish_reason": "tool_calls",
                }
            # 拒绝后仍继续回答
            return {"content": "用户拒绝了修改", "tool_calls": [], "finish_reason": "stop"}

        engine = AgentEngine(
            session=session,
            knowledge=KnowledgeService(session, LocalFileStore(tmp_path / "files")),
            chunks=ChunkService(session),
            retrieve=HybridSearchService(session),
            config=CustomAgentConfig.from_dict(
                {
                    "agent_mode": "smart-reasoning",
                    "access_level": "confirm",
                    "allowed_tools": ["propose_chunk_edit"],
                    "max_iterations": 5,
                }
            ),
            session_id="s-rej",
            pending_store=get_pending_store(),
            chat_fn=chat_reject,
        )
        list(engine.run("再改", req_id="rr", assistant_message_id="ar"))
        pid = get_pending_store().list_pending()[0]["pending_id"]
        snap = get_checkpoint_store().get(pid)
        bus = EventBus(request_id="rr", assistant_message_id="ar")
        events = []
        bus.subscribe(events.append)
        engine.resume(snap, {"kind": "tool_approval", "decision": "reject"}, event_bus=bus)
        tool_results = [e for e in events if e.get("response_type") == "tool_result"]
        assert tool_results
        assert tool_results[0]["data"].get("success") is False
        ch = ChunkService(session).GetChunkByIDOnly(chunk_id)
        assert ch.content != "should-not"


def test_web_search_and_fetch_mocked():
    reg = build_registry(["web_search", "web_fetch"])
    ctx = ToolContext()

    def fake_search(query, *, max_results=5):
        return [{"title": "T", "url": "https://example.com/a", "snippet": "S"}]

    def fake_get(url, *, timeout=15.0):
        return 200, url, "<html><body><p>Hello Page</p></body></html>"

    with patch("weknora.agent.tools.web.duckduckgo_search", side_effect=fake_search):
        r = reg.execute(ctx, "web_search", {"query": "weknora"})
    assert r.success
    assert "example.com" in r.output

    with patch("weknora.agent.tools.web._http_get", side_effect=fake_get):
        f = reg.execute(ctx, "web_fetch", {"url": "https://example.com/a"})
    assert f.success
    assert "Hello Page" in f.output


def test_wiki_write_search_read_roundtrip(tmp_path: Path):
    SessionLocal = make_weknora_session_factory(f"sqlite:///{(tmp_path / 'wiki.db').as_posix()}")
    reg = build_registry(
        [
            "wiki_write_page",
            "wiki_search",
            "wiki_read_page",
        ]
    )
    with SessionLocal() as session:
        ctx = ToolContext(session=session, access_level="auto_write", knowledge_base_ids=["kb1"])
        w = reg.execute(
            ctx,
            "wiki_write_page",
            {"title": "入门", "content": "这是 wiki 正文", "knowledge_base_id": "kb1"},
        )
        assert w.success, w.error
        s = reg.execute(ctx, "wiki_search", {"query": "wiki", "knowledge_base_id": "kb1"})
        assert s.success
        assert "入门" in s.output
        page_id = (w.data or {}).get("id")
        r = reg.execute(ctx, "wiki_read_page", {"page_id": page_id})
        assert r.success
        assert "wiki 正文" in r.output
        session.commit()


def test_graph_seed_and_query(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("WEKNORA_GRAPH_BACKEND", "memory")
    from weknora.graph.client import reset_memory_repository
    from weknora.graph.repository import reset_graph_repository, set_graph_repository

    reset_graph_repository()
    set_graph_repository(reset_memory_repository())
    SessionLocal = make_weknora_session_factory(f"sqlite:///{(tmp_path / 'graph.db').as_posix()}")
    reg = build_registry(["query_knowledge_graph"])
    with SessionLocal() as session:
        a = seed_entity(session, name="Alice", entity_type="person", knowledge_base_id="kb-g")
        b = seed_entity(session, name="Bob", entity_type="person", knowledge_base_id="kb-g")
        seed_relation(
            session,
            from_entity_id=a["id"],
            to_entity_id=b["id"],
            relation_type="knows",
            knowledge_base_id="kb-g",
        )
        session.commit()
        ctx = ToolContext(session=session, knowledge_base_ids=["kb-g"])
        r = reg.execute(ctx, "query_knowledge_graph", {"query": "Alice"})
        assert r.success
        data = r.data or {}
        assert data.get("entities")
        assert data.get("relations")
        empty = reg.execute(ctx, "query_knowledge_graph", {"query": "zzz-no-match"})
        assert empty.success
        assert empty.data.get("note") or empty.data.get("entities") == []


def test_data_schema_and_select_csv(tmp_path: Path):
    SessionLocal = make_weknora_session_factory(f"sqlite:///{(tmp_path / 'data.db').as_posix()}")
    csv_bytes = b"name,score\nAda,10\nBob,20\n"
    with SessionLocal() as session:
        from common.adapters import LocalFileStore
        from weknora.services.knowledge import KnowledgeService
        from weknora.services.knowledge_base import KnowledgeBaseService

        store = LocalFileStore(tmp_path / "files")
        kb = KnowledgeBaseService(session).CreateKnowledgeBase("kb-data")
        kn = KnowledgeService(session, store).CreateKnowledgeFromFile(
            kb.id, "scores.csv", csv_bytes
        )
        session.commit()
        reg = build_registry(["data_schema", "data_analysis"])
        ctx = ToolContext(
            session=session,
            knowledge=KnowledgeService(session, store),
            access_level="auto_write",
        )
        schema = reg.execute(ctx, "data_schema", {"knowledge_id": kn.id})
        assert schema.success, schema.error
        assert schema.data.get("row_count") == 2
        analysis = reg.execute(
            ctx,
            "data_analysis",
            {"knowledge_id": kn.id, "sql": "SELECT name, score FROM dataset WHERE score > 15"},
        )
        assert analysis.success, analysis.error
        rows = (analysis.data or {}).get("rows") or []
        assert any(str(r.get("name")) == "Bob" for r in rows)


def test_spawn_wait_collaboration_status():
    reset_collaboration_for_tests()
    reg = build_registry(["spawn_agent", "list_agents", "wait_agent"])
    bus = EventBus(request_id="c1")
    events = []
    bus.subscribe(events.append)
    ctx = ToolContext(session_id="parent-sess", event_bus=bus, access_level="auto_write")
    spawned = reg.execute(
        ctx, "spawn_agent", {"name": "research", "query": "整理要点"}
    )
    assert spawned.success, spawned.error
    waited = reg.execute(ctx, "wait_agent", {"name": "research", "timeout": 5})
    assert waited.success, waited.error
    listed = reg.execute(ctx, "list_agents", {})
    assert listed.success
    rev1 = (listed.data or {}).get("revision") or 0
    assert rev1 >= 1
    statuses = [e for e in events if e.get("response_type") == "collaboration_status"]
    assert statuses
    revisions = [e["data"]["revision"] for e in statuses]
    assert revisions == sorted(revisions)
    assert revisions[-1] >= revisions[0]


def test_system_capabilities_websearch_on(tmp_path: Path):
    c = _app(tmp_path)
    caps = c.get("/api/v1/system/capabilities").json()["data"]["capabilities"]
    assert caps["settings.websearch"]["supported"] is True
