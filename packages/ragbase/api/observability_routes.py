"""可观测性 HTTP：健康检查、审计、运行时队列、模型引用。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Header, HTTPException, Query
from fastapi.responses import JSONResponse

from ragbase.runtime.server import ServerUptime
from ragbase.services.audit_log import AuditLogService
from ragbase.services.document_progress import DocumentProgressService
from ragbase.services.model_usage import ModelUsageService
from ragbase.services.runtime_queue import RuntimeQueueService
from ragbase.types.audit_log import (
    AUDIT_ACTION_SYSTEM_QUEUE_ARCHIVED_PURGED,
    AUDIT_ACTION_SYSTEM_QUEUE_TASK_CANCELLED,
    AUDIT_ACTION_SYSTEM_QUEUE_TASK_DELETED,
    AUDIT_ACTION_SYSTEM_QUEUE_TASK_RETRIED,
    AUDIT_ACTION_SYSTEM_QUEUE_TASK_RUN_NOW,
)


def _ok_list(data, next_cursor=0):
    return {"success": True, "data": data, "next_cursor": next_cursor or 0}


def mount_observability_routes(app, session_factory) -> None:
    router = APIRouter(tags=["ragbase-observability"])

    @app.get("/health")
    def health_liveness():
        return JSONResponse({"status": "ok"})

    @router.get("/system/uptime")
    def uptime():
        return {"success": True, "data": {"uptime_seconds": ServerUptime()}}

    @router.get("/tenants/{tenant_id}/audit-log")
    def tenant_audit_log(
        tenant_id: int,
        after_id: int | None = None,
        limit: int = 50,
        action: str | None = None,
        outcome: str | None = None,
        actor: str | None = None,
    ):
        with session_factory() as session:
            svc = AuditLogService(session)
            return svc.List(
                tenant_id=tenant_id,
                unscoped_only=True,
                after_id=after_id,
                limit=limit,
                action=action,
                outcome=outcome,
                actor=actor,
            )

    @router.get("/system/admin/audit-log")
    def system_audit_log(
        after_id: int | None = None,
        limit: int = 50,
        action: str | None = None,
        outcome: str | None = None,
        actor: str | None = None,
    ):
        with session_factory() as session:
            svc = AuditLogService(session)
            return svc.List(
                tenant_id=0,
                after_id=after_id,
                limit=limit,
                action=action,
                outcome=outcome,
                actor=actor,
            )

    @router.get("/system/admin/runtime/queues")
    def runtime_queues():
        with session_factory() as session:
            return RuntimeQueueService(session).GetQueues()

    @router.get("/system/admin/runtime/queues/{queue}/tasks")
    def runtime_tasks(
        queue: str,
        state: str = Query("pending"),
        cursor: str = "",
        page_size: int = 20,
    ):
        with session_factory() as session:
            try:
                return RuntimeQueueService(session).ListTasks(
                    queue, state, cursor=cursor, page_size=page_size
                )
            except ValueError as exc:
                msg = str(exc)
                if "cursor_invalid" in msg or "Invalid" in msg:
                    raise HTTPException(400, {"error": "Invalid task list cursor", "code": "runtime_task_cursor_invalid"})
                raise HTTPException(400, msg) from exc

    @router.post("/system/admin/runtime/queues/{queue}/tasks/{task_id}/actions/{action}")
    def mutate_task(
        queue: str,
        task_id: str,
        action: str,
        authorization: str | None = Header(default=None),
    ):
        actor = ""
        if authorization and authorization.lower().startswith("bearer "):
            actor = authorization.split(" ", 1)[1].strip()
        with session_factory() as session:
            rq = RuntimeQueueService(session)
            audit = AuditLogService(session)
            try:
                rq.MutateTask(queue, task_id, action)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
            action_map = {
                "cancel": AUDIT_ACTION_SYSTEM_QUEUE_TASK_CANCELLED,
                "delete": AUDIT_ACTION_SYSTEM_QUEUE_TASK_DELETED,
                "run_now": AUDIT_ACTION_SYSTEM_QUEUE_TASK_RUN_NOW,
                "retry": AUDIT_ACTION_SYSTEM_QUEUE_TASK_RETRIED,
            }
            audit_action = action_map.get(action.lower())
            if audit_action:
                audit.Log(
                    tenant_id=0,
                    actor_user_id=actor,
                    action=audit_action,
                    target_type="queue_task",
                    target_id=task_id,
                    details={"queue": queue, "task_id": task_id, "action": action},
                )
            session.commit()
            return {"success": True}

    @router.delete("/system/admin/runtime/queues/{queue}/archived")
    def purge_archived(queue: str, authorization: str | None = Header(default=None)):
        actor = ""
        if authorization and authorization.lower().startswith("bearer "):
            actor = authorization.split(" ", 1)[1].strip()
        with session_factory() as session:
            try:
                n = RuntimeQueueService(session).PurgeArchived(queue)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
            AuditLogService(session).Log(
                tenant_id=0,
                actor_user_id=actor,
                action=AUDIT_ACTION_SYSTEM_QUEUE_ARCHIVED_PURGED,
                target_type="task_queue",
                target_id=queue,
                details={"queue": queue, "deleted": n},
            )
            session.commit()
            return {"success": True, "deleted": n}

    @router.get("/models/{model_id}/usages")
    def model_usages(model_id: str, tenant_id: int | None = None):
        with session_factory() as session:
            data = ModelUsageService(session).ListByModelID(model_id, tenant_id=tenant_id)
            return {"success": True, "data": data}

    @router.get("/system/admin/runtime/documents")
    def list_document_progress(
        page: int = 1,
        page_size: int = 20,
        status: str = "all",
        search: str = "",
        kb_id: str = "",
    ):
        with session_factory() as session:
            data = DocumentProgressService(session).List(
                page=page,
                page_size=page_size,
                status=status,
                search=search,
                kb_id=kb_id,
            )
            return {"success": True, "data": data}

    @router.get("/system/admin/runtime/documents/{knowledge_id}")
    def get_document_progress(knowledge_id: str):
        with session_factory() as session:
            try:
                data = DocumentProgressService(session).Get(knowledge_id)
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from exc
            return {"success": True, "data": data}

    # 测试辅助：入队一条任务
    @router.post("/system/admin/runtime/queues/{queue}/enqueue")
    def enqueue_for_test(queue: str, body: dict[str, Any] | None = None):
        body = body or {}
        with session_factory() as session:
            row = RuntimeQueueService(session).Enqueue(
                task_type=body.get("task_type") or "document:process",
                payload=body.get("payload") or {},
                queue=queue,
            )
            session.commit()
            return {"success": True, "data": {"id": row.id, "queue": row.queue, "status": row.status}}

    app.include_router(router, prefix="/api/v1")

