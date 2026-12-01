"""长期记忆 parity：对齐官方文档 23-memory。"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from weknora.api.memory_routes import mount_memory_routes
from weknora.agent.tools.memory_tools import search_memory
from weknora.agent.tools.registry import ToolContext, build_registry
from weknora.store.db import make_weknora_session_factory
from weknora.types.memory import (
    detect_explicit_memory,
    memory_fingerprint,
    normalize_memory_config,
    redact_sensitive,
    wrap_memory_for_prompt,
)


def _app(tmp_path: Path) -> TestClient:
    SessionLocal = make_weknora_session_factory(f"sqlite:///{(tmp_path / 'mem.db').as_posix()}")
    app = FastAPI()
    mount_memory_routes(app, SessionLocal)
    return TestClient(app)


def test_memory_config_defaults():
    cfg = normalize_memory_config({})
    assert cfg["enabled"] is False
    assert cfg["write_mode"] == "explicit_only"
    assert cfg["extract_delay_seconds"] == 90
    assert cfg["extract_min_interval_seconds"] == 300
    assert cfg["max_items"] == 200
    assert cfg["vector_recall"] is True
    assert cfg["retrieval_conditioning"] is True


def test_explicit_detect_and_redact():
    assert detect_explicit_memory("记住：我喜欢简洁回答") == "我喜欢简洁回答"
    assert detect_explicit_memory("hello") is None
    text, changed = redact_sensitive("password: secret12345 and ok")
    assert changed
    assert "【已隐藏】" in text
    assert memory_fingerprint("同一句话") == memory_fingerprint("同一句话")
    assert wrap_memory_for_prompt("About the user:\n- a", "")


def test_workspace_and_personal_switches(tmp_path: Path):
    c = _app(tmp_path)
    s = c.get("/api/v1/memory/settings").json()["data"]
    assert s["workspace_enabled"] is False
    assert s["effective"] is False

    # 未开工作区不能写
    bad = c.post("/api/v1/memory/items", json={"kind": "fact", "content": "x" * 5})
    assert bad.status_code == 400

    cfg = c.put(
        "/api/v1/tenants/kv/memory-config",
        json={"enabled": True, "write_mode": "explicit_only", "max_items": 50},
    ).json()["data"]
    assert cfg["enabled"] is True
    assert cfg["extract_delay_seconds"] == 90

    s2 = c.get("/api/v1/memory/settings").json()["data"]
    assert s2["workspace_enabled"] is True
    assert s2["effective"] is True

    c.put("/api/v1/memory/settings", json={"enabled": False})
    s3 = c.get("/api/v1/memory/settings").json()["data"]
    assert s3["user_enabled"] is False
    assert s3["effective"] is False
    c.put("/api/v1/memory/settings", json={"enabled": True})


def test_item_crud_confirm_reject_export(tmp_path: Path):
    c = _app(tmp_path)
    c.put("/api/v1/tenants/kv/memory-config", json={"enabled": True, "write_mode": "auto"})

    created = c.post(
        "/api/v1/memory/items",
        json={"kind": "preference", "content": "回答请简洁直接", "importance": 4},
    ).json()["data"]
    assert created["kind"] == "preference"
    assert created["status"] == "active"
    assert created["origin"] == "manual"

    listed = c.get("/api/v1/memory/items?status=active").json()
    assert listed["total"] >= 1
    assert any(i["id"] == created["id"] for i in listed["data"])

    updated = c.put(
        f"/api/v1/memory/items/{created['id']}",
        json={"content": "回答请更简洁", "importance": 5},
    ).json()["data"]
    assert "更简洁" in updated["content"]
    assert updated["origin"] == "manual"

    # pending 确认 / 拒绝
    pending = c.post(
        "/api/v1/memory/items",
        json={
            "kind": "profile",
            "content": "用户从事医学影像",
            "status": "pending",
            "origin": "extracted",
        },
    ).json()["data"]
    assert pending["status"] == "pending"
    confirmed = c.post(f"/api/v1/memory/items/{pending['id']}/confirm").json()["data"]
    assert confirmed["status"] == "active"

    pending2 = c.post(
        "/api/v1/memory/items",
        json={"kind": "fact", "content": "错误猜测会被拒绝", "status": "pending"},
    ).json()["data"]
    assert c.post(f"/api/v1/memory/items/{pending2['id']}/reject").json()["success"] is True
    gone = c.get("/api/v1/memory/items?status=pending").json()["data"]
    assert all(i["id"] != pending2["id"] for i in gone)

    exported = c.get("/api/v1/memory/export").json()
    assert exported["success"] is True
    assert exported["total"] >= 1
    assert isinstance(exported["data"], list)

    c.delete(f"/api/v1/memory/items/{created['id']}")
    # tombstone 后同内容再写会被拦
    again = c.post(
        "/api/v1/memory/items",
        json={"kind": "preference", "content": "回答请更简洁", "importance": 5},
    )
    assert again.status_code == 400


def test_recall_search_and_consolidate(tmp_path: Path):
    c = _app(tmp_path)
    c.put("/api/v1/tenants/kv/memory-config", json={"enabled": True, "write_mode": "auto"})
    c.post("/api/v1/memory/items", json={"kind": "profile", "content": "我是后端工程师"})
    c.post("/api/v1/memory/items", json={"kind": "preference", "content": "回答请用中文"})
    c.post(
        "/api/v1/memory/items",
        json={"kind": "fact", "content": "生产库已经迁到 PostgreSQL"},
    )
    c.post(
        "/api/v1/memory/items",
        json={"kind": "task", "content": "本周完成连接池调优"},
    )

    recall = c.post("/api/v1/memory/recall", json={"query": "PostgreSQL 怎么样"}).json()["data"]
    assert recall["prompt"]
    assert "<user_memory>" in recall["prompt"]
    assert recall["used"]

    search = c.post("/api/v1/memory/search", json={"query": "连接池", "limit": 5}).json()["data"]
    assert any("连接池" in i["content"] for i in search)

    # 再写几条凑够整理门槛
    for i in range(4):
        c.post("/api/v1/memory/items", json={"kind": "fact", "content": f"临时事实编号 {i} 关于数据库"})
    cons = c.post("/api/v1/memory/consolidate").json()["data"]
    assert "reviewed" in cons
    assert cons["reviewed"] >= 6


def test_topics_promote_and_documents(tmp_path: Path):
    c = _app(tmp_path)
    c.put(
        "/api/v1/tenants/kv/memory-config",
        json={"enabled": True, "write_mode": "auto", "interest_threshold": 3},
    )
    r = c.post(
        "/api/v1/memory/observe-topics",
        json={"topics": ["门店排班", "门店排班", "门店排班"]},
    ).json()["data"]
    assert "门店排班" in (r.get("promoted") or [])

    interests = c.get("/api/v1/memory/items?status=active").json()["data"]
    assert any(i["kind"] == "interest" and "门店排班" in i["content"] for i in interests)

    # 未达阈值的主题
    c.post("/api/v1/memory/observe-topics", json={"topics": ["向量检索"]})
    topics = c.get("/api/v1/memory/topics").json()
    assert topics["total"] >= 1
    tid = topics["data"][0]["id"]
    promoted = c.post(f"/api/v1/memory/topics/{tid}/promote").json()["data"]
    assert promoted["kind"] == "interest"

    docs = c.get("/api/v1/memory/documents").json()
    assert docs["success"] is True
    assert docs["data"] == []


def test_extract_explicit_and_auto(tmp_path: Path):
    c = _app(tmp_path)
    c.put("/api/v1/tenants/kv/memory-config", json={"enabled": True, "write_mode": "auto"})
    r = c.post(
        "/api/v1/memory/extract",
        json={"query": "记住：我偏好用 Go 写服务", "session_id": "s1"},
    ).json()["data"]
    assert any("Go" in i["content"] or "偏好" in i["content"] for i in r)

    r2 = c.post(
        "/api/v1/memory/extract",
        json={"query": "我喜欢用简洁的错误信息", "session_id": "s1"},
    ).json()["data"]
    assert r2  # 启发式抽到 preference pending/active


def test_clear_and_conflict_on_confirm(tmp_path: Path):
    c = _app(tmp_path)
    c.put("/api/v1/tenants/kv/memory-config", json={"enabled": True})
    a = c.post(
        "/api/v1/memory/items",
        json={"kind": "fact", "content": "生产库是 MySQL", "topic": "生产库"},
    ).json()["data"]
    p = c.post(
        "/api/v1/memory/items",
        json={
            "kind": "fact",
            "content": "生产库是 PostgreSQL",
            "topic": "生产库",
            "status": "pending",
        },
    ).json()["data"]
    # 同 topic key 的 pending 确认会 409
    conflict = c.post(f"/api/v1/memory/items/{p['id']}/confirm")
    assert conflict.status_code == 409

    cleared = c.delete("/api/v1/memory/items").json()
    assert cleared["removed"] >= 1
    left = c.get("/api/v1/memory/items?status=active").json()["data"]
    assert left == []
    assert a["id"]


def test_search_memory_tool(tmp_path: Path):
    SessionLocal = make_weknora_session_factory(f"sqlite:///{(tmp_path / 'tool.db').as_posix()}")
    with SessionLocal() as session:
        from weknora.services.memory import MemoryService

        svc = MemoryService(session)
        svc.SetWorkspaceConfig({"enabled": True})
        svc.CreateItem({"kind": "preference", "content": "不要铺垫直接给结论"})
        session.commit()

    with SessionLocal() as session:
        reg = build_registry(["search_memory"])
        assert "search_memory" in reg.names()
        result = search_memory(ToolContext(session=session), {"query": "结论"})
        assert result.success is True
        assert "结论" in result.output
