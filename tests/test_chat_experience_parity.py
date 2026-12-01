"""会话与对话体验 parity：对齐官方文档 18-chat-experience。"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from weknora.api.chat_experience_routes import mount_chat_experience_routes
from weknora.api.memory_routes import mount_memory_routes
from weknora.api.page_flow_routes import mount_page_flow
from weknora.store.db import make_weknora_session_factory


def _app(tmp_path: Path) -> TestClient:
    SessionLocal = make_weknora_session_factory(f"sqlite:///{(tmp_path / 'chat.db').as_posix()}")
    app = FastAPI()
    mount_page_flow(app, SessionLocal, tmp_path)
    mount_chat_experience_routes(app, SessionLocal, tmp_path)
    mount_memory_routes(app, SessionLocal)
    return TestClient(app)


def test_session_crud_fork_rewind(tmp_path: Path):
    c = _app(tmp_path)
    created = c.post("/api/v1/sessions", json={"title": "主会话"}).json()["data"]
    sid = created["id"]
    c.post(f"/api/v1/sessions/{sid}/_test/seed-turn", json={"query": "问1", "answer": "答1"})
    c.post(f"/api/v1/sessions/{sid}/_test/seed-turn", json={"query": "问2", "answer": "答2"})
    msgs = c.get(f"/api/v1/messages/{sid}/load?limit=50").json()["data"]
    assert len(msgs) == 4
    user1 = msgs[0]["id"]

    forked = c.post(f"/api/v1/sessions/{sid}/fork", json={"message_id": user1}).json()["data"]
    assert forked["session_id"]
    assert forked["degraded"] is True
    # 从用户消息分叉：不包含该问题本身
    fork_msgs = c.get(f"/api/v1/messages/{forked['session_id']}/load?limit=50").json()["data"]
    assert len(fork_msgs) == 0
    assert "分支" in forked["session"]["title"] or forked["session"].get("is_fork")

    # 从助手消息分叉：保留到该回答
    asst1 = msgs[1]["id"]
    forked2 = c.post(f"/api/v1/sessions/{sid}/fork", json={"message_id": asst1}).json()["data"]
    fork_msgs2 = c.get(f"/api/v1/messages/{forked2['session_id']}/load?limit=50").json()["data"]
    assert len(fork_msgs2) == 2

    # 回滚末条助手：删除该助手之后（没有之后则删 0）并保留到助手
    last_asst = msgs[-1]["id"]
    rewind = c.post(f"/api/v1/sessions/{sid}/rewind", json={"message_id": last_asst}).json()["data"]
    assert "deleted_message_ids" in rewind
    left = c.get(f"/api/v1/messages/{sid}/load?limit=50").json()["data"]
    assert len(left) == 4  # 回滚助手时不删该助手本身

    # 回滚用户问2：删掉问2及之后，draft 填回问2
    user2 = left[2]["id"]
    rewind2 = c.post(f"/api/v1/sessions/{sid}/rewind", json={"message_id": user2}).json()["data"]
    assert rewind2["draft_query"] == "问2"
    left2 = c.get(f"/api/v1/messages/{sid}/load?limit=50").json()["data"]
    assert len(left2) == 2


def test_steer_queue_promote_remove(tmp_path: Path):
    c = _app(tmp_path)
    sid = c.post("/api/v1/sessions", json={"title": "s"}).json()["data"]["id"]
    # 无活动回合 → new_run
    r = c.post(f"/api/v1/sessions/{sid}/steer", json={"query": "补一句", "delivery": "after"})
    assert r.status_code == 200
    assert r.json()["status"] == "new_run"

    c.post(f"/api/v1/sessions/{sid}/_test/seed-incomplete", json={"content": "生成中"})
    r2 = c.post(
        f"/api/v1/sessions/{sid}/steer",
        json={"query": "请更短", "delivery": "after", "steer_id": "steer-1"},
    )
    assert r2.json()["status"] == "queued"
    listed = c.get(f"/api/v1/sessions/{sid}/steer").json()["data"]
    assert len(listed) == 1
    c.post(f"/api/v1/sessions/{sid}/steer/steer-1/inject")
    listed2 = c.get(f"/api/v1/sessions/{sid}/steer").json()["data"]
    assert listed2[0]["delivery"] == "inject"
    c.delete(f"/api/v1/sessions/{sid}/steer/steer-1")
    assert c.get(f"/api/v1/sessions/{sid}/steer").json()["data"] == []


def test_temporary_attachment_upload_list(tmp_path: Path):
    c = _app(tmp_path)
    sid = c.post("/api/v1/sessions", json={"title": "att"}).json()["data"]["id"]
    files = {"file": ("note.txt", b"hello attachment", "text/plain")}
    up = c.post(f"/api/v1/sessions/{sid}/attachments", files=files)
    assert up.status_code == 200
    att = up.json()["data"]
    assert att["status"] == "ready"
    assert att["chunk_count"] == 1
    listed = c.get(f"/api/v1/sessions/{sid}/attachments").json()["data"]
    assert len(listed) == 1
    prev = c.get(f"/api/v1/sessions/{sid}/attachments/{att['id']}/preview")
    assert prev.status_code == 200
    assert b"hello" in prev.content


def test_chat_history_search_and_clear(tmp_path: Path):
    c = _app(tmp_path)
    c.put(
        "/api/v1/tenants/kv/chat-history-config",
        json={"enabled": True, "embedding_model_id": "local-embedding"},
    )
    sid = c.post("/api/v1/sessions", json={"title": "hist"}).json()["data"]["id"]
    c.post(f"/api/v1/sessions/{sid}/_test/seed-turn", json={"query": "报销流程", "answer": "先提交单据"})
    stats = c.get("/api/v1/messages/chat-history-stats").json()["data"]
    assert stats["indexed_message_count"] >= 1
    found = c.post("/api/v1/messages/search", json={"query": "报销"}).json()["data"]
    assert found["total"] >= 1
    cleared = c.post("/api/v1/messages/chat-history-index/clear").json()["data"]
    assert cleared["indexed_message_count"] == 0
    assert cleared["enabled"] is False


def test_memory_crud_and_recall(tmp_path: Path):
    c = _app(tmp_path)
    c.put("/api/v1/tenants/kv/memory-config", json={"enabled": True})
    created = c.post(
        "/api/v1/memory/items",
        json={"kind": "preference", "content": "回答请用中文"},
    ).json()["data"]
    assert created["id"]
    items = c.get("/api/v1/memory/items").json()["data"]
    assert any(i["id"] == created["id"] for i in items)
    recalled = c.post("/api/v1/memory/recall", json={"query": "中文"}).json()["data"]
    used = recalled.get("used") or recalled.get("items") or []
    assert recalled.get("prompt")
    assert any(i["id"] == created["id"] for i in used)


def test_voice_transcription_and_artifacts_library(tmp_path: Path):
    c = _app(tmp_path)
    files = {"file": ("voice.wav", b"\x00\x01\x02", "audio/wav")}
    data = {"agent_id": "a1", "locale": "zh-CN"}
    r = c.post("/api/v1/sessions/transcriptions", files=files, data=data)
    assert r.status_code == 200
    assert "text" in r.json()["data"]

    sid = c.post("/api/v1/sessions", json={"title": "art"}).json()["data"]["id"]
    # 通过服务直接加产物较难走 HTTP 上传生成；库列表应为空但接口可用
    lib = c.get("/api/v1/artifacts")
    assert lib.status_code == 200
    assert lib.json()["success"] is True
    _ = sid


def test_reasoning_effort_accepted_on_chat_body(tmp_path: Path):
    """ChatBody 应接受 reasoning_effort 字段（不因校验失败 422）。"""
    c = _app(tmp_path)
    sid = c.post("/api/v1/sessions", json={"title": "re"}).json()["data"]["id"]
    # knowledge-chat SSE：即使模型桩失败，也不应 422
    r = c.post(
        f"/api/v1/knowledge-chat/{sid}",
        json={"query": "hi", "reasoning_effort": "medium", "channel": "web"},
    )
    assert r.status_code == 200
    assert "text/event-stream" in (r.headers.get("content-type") or "")
