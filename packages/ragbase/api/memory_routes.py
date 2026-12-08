"""长期记忆 HTTP 路由（对齐 Go RegisterMemoryRoutes + tenant memory-config）。"""

from __future__ import annotations

from fastapi import APIRouter, Body, HTTPException, Query

from ragbase.services.memory import MemoryService
from ragbase.types.memory import (
    MEMORY_STATUS_ACTIVE,
    MEMORY_STATUS_ARCHIVED,
    MEMORY_STATUS_PENDING,
    MEMORY_STATUS_SUPERSEDED,
    MemoryConflictError,
    MemoryDisabledError,
    MemoryNotFoundError,
    MemorySensitiveError,
)


def _ok(data=None, **extra):
    body = {"success": True, "data": data}
    body.update(extra)
    return body


def _svc(session, user_id: str | None = None) -> MemoryService:
    return MemoryService(session, user_id=user_id or "user-local-admin")


def _map_error(exc: Exception) -> HTTPException:
    if isinstance(exc, MemoryNotFoundError):
        return HTTPException(404, "memory not found")
    if isinstance(exc, MemoryDisabledError):
        return HTTPException(400, "memory is disabled")
    if isinstance(exc, MemorySensitiveError):
        return HTTPException(400, str(exc))
    if isinstance(exc, MemoryConflictError):
        return HTTPException(409, str(exc))
    if isinstance(exc, ValueError):
        return HTTPException(400, str(exc))
    return HTTPException(500, str(exc))


def mount_memory_routes(app, session_factory) -> None:
    router = APIRouter(prefix="/api/v1", tags=["memory"])

    @router.get("/memory/settings")
    def get_settings():
        with session_factory() as session:
            return _ok(_svc(session).Settings())

    @router.put("/memory/settings")
    def update_settings(body: dict = Body(default_factory=dict)):
        if "enabled" not in body:
            raise HTTPException(400, "enabled is required")
        with session_factory() as session:
            data = _svc(session).SetUserEnabled(bool(body.get("enabled")))
            session.commit()
            return _ok(data)

    @router.get("/memory/items")
    def list_items(
        status: str = Query(default="active"),
        limit: int = Query(default=50),
        offset: int = Query(default=0),
    ):
        allowed = {
            "",
            MEMORY_STATUS_ACTIVE,
            MEMORY_STATUS_SUPERSEDED,
            MEMORY_STATUS_ARCHIVED,
            MEMORY_STATUS_PENDING,
        }
        if status not in allowed:
            raise HTTPException(400, "unsupported status")
        with session_factory() as session:
            items, total = _svc(session).ListItems(status=status, limit=limit, offset=offset)
            return _ok(items, total=total)

    @router.post("/memory/items")
    def create_item(body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            try:
                data = _svc(session).CreateItem(body or {})
                session.commit()
                return _ok(data)
            except Exception as exc:
                raise _map_error(exc) from exc

    @router.put("/memory/items/{item_id}")
    def update_item(item_id: str, body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            try:
                data = _svc(session).UpdateItem(item_id, body or {})
                session.commit()
                return _ok(data)
            except Exception as exc:
                raise _map_error(exc) from exc

    @router.delete("/memory/items/{item_id}")
    def delete_item(item_id: str):
        with session_factory() as session:
            try:
                _svc(session).DeleteItem(item_id)
                session.commit()
                return {"success": True}
            except Exception as exc:
                raise _map_error(exc) from exc

    @router.post("/memory/items/{item_id}/confirm")
    def confirm_item(item_id: str):
        with session_factory() as session:
            try:
                data = _svc(session).ConfirmPending(item_id)
                session.commit()
                return _ok(data)
            except Exception as exc:
                raise _map_error(exc) from exc

    @router.post("/memory/items/{item_id}/reject")
    def reject_item(item_id: str):
        with session_factory() as session:
            try:
                _svc(session).RejectItem(item_id)
                session.commit()
                return {"success": True}
            except Exception as exc:
                raise _map_error(exc) from exc

    @router.delete("/memory/items")
    def clear_items():
        with session_factory() as session:
            removed = _svc(session).Clear()
            session.commit()
            return {"success": True, "removed": removed}

    @router.get("/memory/topics")
    def list_topics(limit: int = 50, offset: int = 0):
        with session_factory() as session:
            data, total = _svc(session).ListTopics(limit=limit, offset=offset)
            return _ok(data, total=total)

    @router.post("/memory/topics/{topic_id}/promote")
    def promote_topic(topic_id: str):
        with session_factory() as session:
            try:
                data = _svc(session).PromoteTopic(topic_id)
                session.commit()
                return _ok(data)
            except Exception as exc:
                raise _map_error(exc) from exc

    @router.delete("/memory/topics/{topic_id}")
    def delete_topic(topic_id: str):
        with session_factory() as session:
            try:
                _svc(session).DeleteTopic(topic_id)
                session.commit()
                return {"success": True}
            except Exception as exc:
                raise _map_error(exc) from exc

    @router.get("/memory/documents")
    def list_documents(limit: int = 50, offset: int = 0):
        with session_factory() as session:
            data, total = _svc(session).ListDocuments(limit=limit, offset=offset)
            return _ok(data, total=total)

    @router.delete("/memory/documents/{doc_id}")
    def delete_document(doc_id: str):
        with session_factory() as session:
            try:
                _svc(session).DeleteDocument(doc_id)
                session.commit()
                return {"success": True}
            except Exception as exc:
                raise _map_error(exc) from exc

    @router.get("/memory/export")
    def export_items():
        with session_factory() as session:
            payload = _svc(session).Export()
            return {
                "success": True,
                "total": payload["total"],
                "truncated": payload["truncated"],
                "data": payload["data"],
            }

    @router.post("/memory/consolidate")
    def consolidate():
        with session_factory() as session:
            try:
                data = _svc(session).ConsolidateNow()
                session.commit()
                return _ok(data)
            except Exception as exc:
                raise _map_error(exc) from exc

    @router.post("/memory/recall")
    def recall(body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            data = _svc(session).Recall(
                str(body.get("query") or ""),
                limit=body.get("limit"),
            )
            session.commit()
            return _ok(data)

    @router.post("/memory/search")
    def search(body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            data = _svc(session).Search(
                str(body.get("query") or ""),
                limit=body.get("limit"),
            )
            session.commit()
            return _ok(data)

    @router.post("/memory/extract")
    def extract(body: dict = Body(default_factory=dict)):
        """测试/联调：对给定消息跑一次抽取。"""
        with session_factory() as session:
            svc = _svc(session)
            msgs = body.get("messages") or []
            if not msgs and body.get("query"):
                msgs = [{"role": "user", "content": str(body.get("query")), "id": "m1"}]
            created = svc.RunExtraction(
                messages=msgs,
                session_id=str(body.get("session_id") or ""),
                inferred=bool(body.get("inferred", True)),
            )
            session.commit()
            return _ok(created)

    @router.post("/memory/observe-topics")
    def observe_topics(body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            promoted = _svc(session).ObserveTopics(list(body.get("topics") or []))
            session.commit()
            return _ok({"promoted": promoted})

    @router.get("/tenants/kv/memory-config")
    def get_memory_config():
        with session_factory() as session:
            return _ok(_svc(session).WorkspaceConfig())

    @router.put("/tenants/kv/memory-config")
    def put_memory_config(body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            data = _svc(session).SetWorkspaceConfig(body or {})
            session.commit()
            return _ok(data)

    app.include_router(router)
