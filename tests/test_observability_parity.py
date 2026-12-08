"""可观测性与审计 parity：对齐官方文档 16-observability。"""

from __future__ import annotations

import os
from datetime import timedelta
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from common.models import _utcnow
from ragbase.api.observability_routes import mount_observability_routes
from ragbase.api.soft_compat_routes import mount_soft_compat
from ragbase.logger.llm_logger import (
    LLMCallRecord,
    LLMDebugLog,
    RecordSection,
    configure_llm_debug_log,
    set_request_id,
)
from ragbase.middleware.auth_public_ratelimit import (
    PublicAuthRateLimitMiddleware,
    reset_public_auth_limiter_for_tests,
)
from ragbase.middleware.request_logger import RequestIDMiddleware
from ragbase.runtime.server import MarkServerStarted, ServerUptime
from ragbase.services.audit_log import AuditLogService
from ragbase.services.audit_log_retention import resolve_retention_days
from ragbase.services.kb_activity import KBActivityService
from ragbase.services.model_usage import ModelUsageService
from ragbase.services.runtime_queue import RuntimeQueueService
from ragbase.store.db import RagbaseKnowledgeBase, make_ragbase_session_factory
from ragbase.tracing.langfuse import Init as InitLangfuse
from ragbase.tracing.langfuse.config import load_config_from_env
from ragbase.tracing.langfuse.manager import GetManager
from ragbase.tracing.langfuse.middleware import should_trace
from ragbase.types.audit_log import AUDIT_ACTION_KB_CREATED, AUDIT_ACTION_SYSTEM_SETTING_CHANGED
from ragbase.types.task_queues import known_queue_names


def _app(tmp_path: Path) -> tuple[TestClient, object]:
    SessionLocal = make_ragbase_session_factory(f"sqlite:///{(tmp_path / 'obs.db').as_posix()}")
    MarkServerStarted()
    app = FastAPI()
    app.add_middleware(PublicAuthRateLimitMiddleware)
    app.add_middleware(RequestIDMiddleware)
    mount_soft_compat(app)
    mount_observability_routes(app, SessionLocal)
    return TestClient(app), SessionLocal


def test_health_liveness_and_request_id(tmp_path: Path):
    client, _ = _app(tmp_path)
    r = client.get("/health", headers={"X-Request-ID": "rid-test-001"})
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}
    assert r.headers.get("X-Request-ID") == "rid-test-001"

    r2 = client.get("/health")
    assert r2.status_code == 200
    assert r2.headers.get("X-Request-ID")


def test_uptime_endpoint(tmp_path: Path):
    client, _ = _app(tmp_path)
    assert ServerUptime() >= 0
    r = client.get("/api/v1/system/uptime")
    assert r.status_code == 200
    assert "uptime_seconds" in r.json()["data"]


def test_audit_log_tenant_and_system(tmp_path: Path):
    client, SessionLocal = _app(tmp_path)
    with SessionLocal() as session:
        svc = AuditLogService(session)
        svc.Log(
            tenant_id=1,
            actor_user_id="u1",
            action=AUDIT_ACTION_KB_CREATED,
            outcome="success",
        )
        svc.Log(
            tenant_id=1,
            actor_user_id="u1",
            action="kb.file_uploaded",
            scope_type="knowledge_base",
            scope_id="kb1",
        )
        svc.Log(
            tenant_id=0,
            actor_user_id="admin",
            action=AUDIT_ACTION_SYSTEM_SETTING_CHANGED,
            details={"key": "x"},
        )
        session.commit()

    r = client.get("/api/v1/tenants/1/audit-log?limit=50")
    assert r.status_code == 200
    body = r.json()
    assert body["success"] is True
    # 空间审计只返回 scope 为空的行
    assert all(not (row.get("scope_type") or "") for row in body["data"])
    assert any(row["action"] == AUDIT_ACTION_KB_CREATED for row in body["data"])
    assert "next_cursor" in body

    r2 = client.get("/api/v1/system/admin/audit-log")
    assert r2.status_code == 200
    sys_rows = r2.json()["data"]
    assert any(row["action"] == AUDIT_ACTION_SYSTEM_SETTING_CHANGED for row in sys_rows)
    assert all(row["tenant_id"] == 0 for row in sys_rows)


def test_audit_deny_dedup(tmp_path: Path):
    _, SessionLocal = _app(tmp_path)
    with SessionLocal() as session:
        svc = AuditLogService(session)
        for _ in range(5):
            svc.LogDenied(tenant_id=1, actor_user_id="u1", request_path="/api/v1/x")
        session.commit()
        listed = svc.List(tenant_id=1, action="rbac.access_denied")
        assert len(listed["data"]) == 1


def test_kb_activity_next_cursor(tmp_path: Path):
    _, SessionLocal = _app(tmp_path)
    with SessionLocal() as session:
        act = KBActivityService(session)
        for i in range(3):
            act.Record(tenant_id=1, kb_id="kb-a", action=f"knowledge.created", actor=f"u{i}")
        session.commit()
        page = act.List("kb-a", limit=2)
        assert page["next_cursor"] > 0
        assert len(page["data"]) == 2


def test_runtime_queues_enqueue_list_mutate_purge(tmp_path: Path):
    client, SessionLocal = _app(tmp_path)
    names = known_queue_names()
    assert "default" in names

    r = client.get("/api/v1/system/admin/runtime/queues")
    assert r.status_code == 200
    payload = r.json()
    assert payload["available"] is True
    assert isinstance(payload["queues"], list)
    assert len(payload["queues"]) >= 5
    assert "pools" in payload

    enq = client.post(
        "/api/v1/system/admin/runtime/queues/default/enqueue",
        json={"task_type": "document:process", "payload": {"knowledge_id": "k1"}},
    )
    assert enq.status_code == 200
    task_id = enq.json()["data"]["id"]

    listed = client.get("/api/v1/system/admin/runtime/queues/default/tasks?state=pending")
    assert listed.status_code == 200
    tasks = listed.json()["tasks"]
    assert any(t["id"] == task_id for t in tasks)

    cancel = client.post(
        f"/api/v1/system/admin/runtime/queues/default/tasks/{task_id}/actions/cancel",
        headers={"Authorization": "Bearer admin"},
    )
    assert cancel.status_code == 200

    archived = client.get("/api/v1/system/admin/runtime/queues/default/tasks?state=archived")
    assert any(t["id"] == task_id for t in archived.json()["tasks"])

    # 失败任务可 retry
    with SessionLocal() as session:
        RuntimeQueueService(session).MarkFailed(task_id, "boom", scope="knowledge", scope_id="k1")
        session.commit()

    # 再入队一条失败任务用于 purge
    enq2 = client.post(
        "/api/v1/system/admin/runtime/queues/default/enqueue",
        json={"task_type": "document:process"},
    )
    tid2 = enq2.json()["data"]["id"]
    client.post(f"/api/v1/system/admin/runtime/queues/default/tasks/{tid2}/actions/cancel")

    purged = client.delete("/api/v1/system/admin/runtime/queues/default/archived")
    assert purged.status_code == 200
    assert purged.json()["deleted"] >= 1

    sys_audit = client.get("/api/v1/system/admin/audit-log?action=system.queue_archived_purged")
    assert any(r["action"] == "system.queue_archived_purged" for r in sys_audit.json()["data"])


def test_model_usage_by_reference(tmp_path: Path):
    _, SessionLocal = _app(tmp_path)
    with SessionLocal() as session:
        kb = RagbaseKnowledgeBase(
            id="kb-mu-1",
            name="mu",
            tenant_id=1,
            embedding_model_id="model-x",
            summary_model_id="other",
        )
        session.add(kb)
        session.commit()
        data = ModelUsageService(session).ListByModelID("model-x", tenant_id=1)
        assert data["knowledge_base_total"] == 1
        assert data["knowledge_bases"][0]["bindings"] == ["embedding_model_id"]


def test_langfuse_disabled_by_default(monkeypatch):
    monkeypatch.delenv("LANGFUSE_ENABLED", raising=False)
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    monkeypatch.delenv("LANGFUSE_SECRET_KEY", raising=False)
    cfg = load_config_from_env()
    assert cfg.enabled is False
    InitLangfuse(cfg)
    mgr = GetManager()
    assert mgr is not None
    assert mgr.Enabled() is False
    assert should_trace("POST", "/api/v1/agent-chat") is True
    assert should_trace("GET", "/health") is False


def test_llm_debug_log_writes_file(tmp_path: Path, monkeypatch):
    dbg = tmp_path / "llm_debug"
    monkeypatch.setenv("LLM_DEBUG_LOG", str(dbg))
    monkeypatch.setenv("LLM_LOG_PRINT", "0")
    configure_llm_debug_log()
    set_request_id("req-llm-1")
    LLMDebugLog(
        None,
        LLMCallRecord(
            call_type="Chat",
            model="m1",
            sections=[RecordSection("Input", "hello")],
        ),
    )
    files = list(dbg.glob("*.log"))
    assert files
    text = files[0].read_text(encoding="utf-8")
    assert "和大模型的一次对话" in text
    assert "hello" in text


def test_llm_exchange_prints_by_default(capsys, monkeypatch):
    from ragbase.logger.llm_logger import log_llm_exchange

    monkeypatch.delenv("LLM_DEBUG_LOG", raising=False)
    monkeypatch.setenv("LLM_LOG_PRINT", "1")
    configure_llm_debug_log()
    log_llm_exchange(
        call_type="DutyChat",
        model="test:m",
        messages=[{"role": "user", "content": "ping-input"}],
        response={
            "choices": [{"message": {"role": "assistant", "content": "pong-output"}}]
        },
        purpose="unit_test",
    )
    err = capsys.readouterr().err
    assert "和大模型的一次对话" in err
    assert "ping-input" in err
    assert "pong-output" in err


def test_audit_retention_days_env(monkeypatch):
    monkeypatch.delenv("RAGBASE_AUDIT_RETENTION_DAYS", raising=False)
    assert resolve_retention_days() == 90
    monkeypatch.setenv("RAGBASE_AUDIT_RETENTION_DAYS", "0")
    assert resolve_retention_days() == 0
    monkeypatch.setenv("RAGBASE_AUDIT_RETENTION_DAYS", "30")
    assert resolve_retention_days() == 30


def test_audit_purge_older_than(tmp_path: Path):
    _, SessionLocal = _app(tmp_path)
    with SessionLocal() as session:
        svc = AuditLogService(session)
        row = svc.Log(tenant_id=1, actor_user_id="u", action="kb.created")
        # 把创建时间拨到很早
        from ragbase.store.db import RagbaseAuditLog

        db_row = session.get(RagbaseAuditLog, row["id"])
        db_row.created_at = _utcnow() - timedelta(days=120)
        session.commit()
        n = svc.PurgeOlderThanDays(90)
        session.commit()
        assert n == 1


def test_public_auth_rate_limit(tmp_path: Path):
    reset_public_auth_limiter_for_tests()
    client, _ = _app(tmp_path)
    # 30 次内应成功
    for i in range(30):
        r = client.post("/api/v1/auth/invitations/lookup", json={"token": f"t{i}"})
        assert r.status_code == 200, i
    # 第 31 次应 429
    r = client.post("/api/v1/auth/invitations/lookup", json={"token": "overflow"})
    assert r.status_code == 429


def test_document_progress_and_spans_tree(tmp_path: Path):
    from ragbase.services.document_progress import DocumentProgressService
    from ragbase.services.knowledge import KnowledgeService
    from ragbase.services.util import new_id
    from ragbase.store.db import RagbaseKnowledge, RagbaseKnowledgeBase, RagbaseKnowledgeSpan

    client, SessionLocal = _app(tmp_path)
    with SessionLocal() as session:
        kb = RagbaseKnowledgeBase(id=new_id(), name="kb-doc", tenant_id=1)
        kid = new_id()
        kn = RagbaseKnowledge(
            id=kid,
            tenant_id=1,
            knowledge_base_id=kb.id,
            title="doc-a",
            parse_status="failed",
        )
        attempt = new_id()
        session.add_all(
            [
                kb,
                kn,
                RagbaseKnowledgeSpan(
                    id=new_id(),
                    knowledge_id=kid,
                    knowledge_base_id=kb.id,
                    attempt_id=attempt,
                    stage="parse",
                    status="failed",
                    message="boom",
                ),
            ]
        )
        session.commit()

    listed = client.get("/api/v1/system/admin/runtime/documents?status=failed")
    assert listed.status_code == 200
    docs = listed.json()["data"]["documents"]
    assert any(d["id"] == kid for d in docs)

    detail = client.get(f"/api/v1/system/admin/runtime/documents/{kid}")
    assert detail.status_code == 200
    assert detail.json()["data"]["document"]["id"] == kid

    with SessionLocal() as session:
        payload = KnowledgeService(session).ListSpans(kid)
        assert payload["has_trace"] is True
        assert payload["trace"]["span_id"]
        assert payload["trace"]["children"]
        assert payload["latest_attempt"] == 1
        prog = DocumentProgressService(session).Get(kid)
        assert prog["document"]["failure_count"] >= 0
