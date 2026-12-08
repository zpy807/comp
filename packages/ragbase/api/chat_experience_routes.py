"""会话与对话体验：附件、分叉回滚、steer、历史搜索、产物、记忆、语音。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response

from ragbase.services.chat_history import ChatHistoryService
from ragbase.services.session import SessionService
from ragbase.services.session_artifact import SessionArtifactService
from ragbase.services.session_steer import SessionSteerService
from ragbase.services.temporary_document import TemporaryDocumentService
from ragbase.store.db import RagbaseSession, RagbaseTenantKV
from common.models import _utcnow

_HOST_APPROVAL_KV = "host-approval-mode"


def _ok(data=None, **extra):
    body = {"success": True}
    if data is not None:
        body["data"] = data
    body.update(extra)
    return body


def _parse_host_approval_mode(raw: Any) -> str:
    return "auto" if raw == "auto" else "ask"


def _get_default_host_approval_mode(session, *, tenant_id: int = 1) -> str:
    row = session.get(RagbaseTenantKV, {"tenant_id": tenant_id, "key": _HOST_APPROVAL_KV})
    value = (row.value if row else None) or {}
    if isinstance(value, dict):
        return _parse_host_approval_mode(value.get("mode"))
    return _parse_host_approval_mode(value)


def _set_default_host_approval_mode(session, mode: str, *, tenant_id: int = 1) -> str:
    parsed = _parse_host_approval_mode(mode)
    row = session.get(RagbaseTenantKV, {"tenant_id": tenant_id, "key": _HOST_APPROVAL_KV})
    payload = {"mode": parsed}
    if row is None:
        session.add(RagbaseTenantKV(tenant_id=tenant_id, key=_HOST_APPROVAL_KV, value=payload))
    else:
        row.value = payload
    return parsed


def mount_chat_experience_routes(app, session_factory, data_dir: Path) -> None:
    router = APIRouter(prefix="/api/v1", tags=["ragbase-chat-experience"])
    files_root = Path(data_dir) / "ragbase_files"
    files_root.mkdir(parents=True, exist_ok=True)

    # ---- 测试辅助：不经 SSE 写入消息 ----
    @router.post("/sessions/{session_id}/_test/seed-turn")
    def seed_turn(session_id: str, body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            svc = SessionService(session)
            svc.Ensure(session_id)
            from ragbase.services.util import new_id

            req_id = new_id()
            q = str(body.get("query") or "")
            a = str(body.get("answer") or "")
            svc.AppendMessage(
                session_id,
                {"role": "user", "content": q, "request_id": req_id, "is_completed": True},
            )
            svc.AppendMessage(
                session_id,
                {"role": "assistant", "content": a, "request_id": req_id, "is_completed": True},
            )
            svc.TouchTitle(session_id, q)
            ChatHistoryService(session).IndexPair(
                session_id=session_id,
                session_title=(svc.Get(session_id) or {}).get("title") or "",
                request_id=req_id,
                query_content=q,
                answer_content=a,
            )
            session.commit()
            return _ok({"request_id": req_id})

    @router.post("/sessions/{session_id}/_test/seed-incomplete")
    def seed_incomplete(session_id: str, body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            svc = SessionService(session)
            svc.Ensure(session_id)
            msg = svc.AppendMessage(
                session_id,
                {
                    "role": "assistant",
                    "content": str(body.get("content") or ""),
                    "is_completed": False,
                    "run_state": "running",
                },
            )
            session.commit()
            return _ok(msg)

    # ---- fork / rewind ----
    @router.post("/sessions/{session_id}/fork")
    def fork_session(session_id: str, body: dict = Body(default_factory=dict)):
        message_id = str(body.get("message_id") or "").strip()
        if not message_id:
            raise HTTPException(400, "message_id required")
        from ragbase.services.session_busy_gate import (
            ErrRewindSourceBusy,
            default_busy_gate,
        )

        with session_factory() as session:
            svc = SessionService(session)
            try:
                if svc.HasActiveTurn(session_id):
                    raise HTTPException(
                        409,
                        {"error": "source session has an active turn", "code": "FORK_SOURCE_BUSY"},
                    )
                # 发送占用时也不能分叉（与官方 busy gate 一致）
                unlock, lock_err = default_busy_gate().TryLockRewind(session_id)
                if lock_err is not None:
                    raise HTTPException(
                        409,
                        {"error": "source session has an active turn", "code": "FORK_SOURCE_BUSY"},
                    ) from lock_err
                try:
                    result = svc.Fork(session_id, message_id, title=body.get("title"))
                    session.commit()
                    return _ok(result)
                finally:
                    unlock()
            except ValueError as exc:
                msg = str(exc)
                code = 404 if "not found" in msg else 400
                raise HTTPException(code, msg) from exc
            except ErrRewindSourceBusy as exc:
                raise HTTPException(
                    409,
                    {"error": "source session has an active turn", "code": "FORK_SOURCE_BUSY"},
                ) from exc

    @router.post("/sessions/{session_id}/rewind")
    def rewind_session(session_id: str, body: dict = Body(default_factory=dict)):
        message_id = str(body.get("message_id") or "").strip()
        if not message_id:
            raise HTTPException(400, "message_id required")
        from ragbase.services.session_busy_gate import (
            ErrRewindSourceBusy,
            default_busy_gate,
        )

        with session_factory() as session:
            svc = SessionService(session)
            hist = ChatHistoryService(session)
            try:
                if svc.HasActiveTurn(session_id):
                    raise HTTPException(409, {"error": "session busy", "code": "REWIND_BUSY"})
                unlock, lock_err = default_busy_gate().TryLockRewind(session_id)
                if lock_err is not None:
                    raise HTTPException(
                        409, {"error": "session busy", "code": "REWIND_BUSY"}
                    ) from lock_err
                try:
                    result = svc.Rewind(session_id, message_id)
                    # 回滚后清掉该会话历史索引，避免搜到已删内容
                    hist.DeleteBySession(session_id)
                    session.commit()
                    return _ok(result)
                finally:
                    unlock()
            except ValueError as exc:
                msg = str(exc)
                code = 404 if "not found" in msg else 400
                raise HTTPException(code, msg) from exc
            except ErrRewindSourceBusy as exc:
                raise HTTPException(
                    409, {"error": "session busy", "code": "REWIND_BUSY"}
                ) from exc

    # ---- steer ----
    @router.post("/sessions/{session_id}/steer")
    def steer_session(session_id: str, body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            try:
                result = SessionSteerService(session).Enqueue(
                    session_id,
                    query=str(body.get("query") or ""),
                    delivery=str(body.get("delivery") or "after"),
                    expected_assistant_message_id=str(body.get("expected_assistant_message_id") or ""),
                    steer_id=body.get("steer_id"),
                    mentioned_items=body.get("mentioned_items") or [],
                )
                session.commit()
                return result if "success" in result else _ok(result)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc

    @router.get("/sessions/{session_id}/steer")
    def list_steer(session_id: str):
        with session_factory() as session:
            return _ok(SessionSteerService(session).List(session_id))

    @router.post("/sessions/{session_id}/steer/{steer_id}/inject")
    def promote_steer(session_id: str, steer_id: str):
        with session_factory() as session:
            try:
                data = SessionSteerService(session).PromoteInject(session_id, steer_id)
                session.commit()
                return _ok(data)
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from exc

    @router.delete("/sessions/{session_id}/steer/{steer_id}")
    def remove_steer(session_id: str, steer_id: str):
        with session_factory() as session:
            try:
                SessionSteerService(session).Remove(session_id, steer_id)
                session.commit()
                return _ok({})
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc

    # ---- temporary attachments ----
    @router.post("/sessions/{session_id}/attachments")
    async def upload_attachment(
        session_id: str,
        file: UploadFile = File(...),
        agent_id: str = Form(""),
        agent_source_tenant_id: str = Form(""),
        parser_engine: str = Form(""),
    ):
        _ = (agent_source_tenant_id, parser_engine)
        content = await file.read()
        with session_factory() as session:
            SessionService(session).Ensure(session_id)
            try:
                data = TemporaryDocumentService(session, files_root).Create(
                    session_id=session_id,
                    file_name=file.filename or "upload.bin",
                    content=content,
                    mime_type=file.content_type or "",
                    agent_id=agent_id or "",
                )
                session.commit()
                return _ok(data)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc

    @router.get("/sessions/{session_id}/attachments")
    def list_attachments(session_id: str):
        with session_factory() as session:
            return _ok(TemporaryDocumentService(session, files_root).List(session_id))

    @router.get("/sessions/{session_id}/attachments/{attachment_id}")
    def get_attachment(session_id: str, attachment_id: str):
        with session_factory() as session:
            try:
                return _ok(TemporaryDocumentService(session, files_root).Get(session_id, attachment_id))
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from exc

    @router.get("/sessions/{session_id}/attachments/{attachment_id}/preview")
    def preview_attachment(session_id: str, attachment_id: str):
        with session_factory() as session:
            try:
                path = TemporaryDocumentService(session, files_root).PreviewPath(session_id, attachment_id)
            except (ValueError, FileNotFoundError) as exc:
                raise HTTPException(404, str(exc)) from exc
            return FileResponse(path)

    @router.delete("/sessions/{session_id}/attachments/{attachment_id}")
    def delete_attachment(session_id: str, attachment_id: str):
        with session_factory() as session:
            try:
                TemporaryDocumentService(session, files_root).Delete(session_id, attachment_id)
                session.commit()
                return _ok({})
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from exc

    # ---- voice transcription ----
    @router.post("/sessions/transcriptions")
    async def transcribe_voice(
        file: UploadFile = File(...),
        agent_id: str = Form(""),
        agent_source_tenant_id: str = Form(""),
        locale: str = Form(""),
    ):
        _ = (agent_id, agent_source_tenant_id)
        raw = await file.read()
        _ = raw
        # Lite：无外部 ASR 密钥时返回可编辑占位，保证麦克风流程可走通
        hint = (locale or "zh").split("-")[0]
        text = f"[voice] transcribed ({hint}, {len(raw)} bytes)"
        return _ok({"text": text, "duration": 0})

    # ---- background work / host approval ----
    @router.get("/sessions/{session_id}/background-work")
    def background_work(session_id: str):
        _ = session_id
        return _ok([])

    @router.post("/sessions/{session_id}/background-work/{work_id}/cancel")
    def cancel_background_work(session_id: str, work_id: str):
        _ = (session_id, work_id)
        return _ok({"cancelled": True})

    @router.get("/tenants/kv/host-approval-mode")
    def get_default_host_approval_mode():
        with session_factory() as session:
            mode = _get_default_host_approval_mode(session)
            return _ok({"mode": mode, "default": mode})

    @router.put("/tenants/kv/host-approval-mode")
    def put_default_host_approval_mode(body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            mode = _set_default_host_approval_mode(session, (body or {}).get("mode"))
            session.commit()
            return _ok({"mode": mode, "default": mode})

    @router.get("/sessions/{session_id}/host-approval-mode")
    def get_host_approval_mode(session_id: str):
        with session_factory() as session:
            default_mode = _get_default_host_approval_mode(session)
            row = session.get(RagbaseSession, session_id)
            meta = dict((row.meta if row else None) or {})
            mode = _parse_host_approval_mode(meta.get("host_approval_mode") or default_mode)
            return _ok({"mode": mode, "default": default_mode})

    @router.put("/sessions/{session_id}/host-approval-mode")
    def put_host_approval_mode(session_id: str, body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            default_mode = _get_default_host_approval_mode(session)
            mode = _parse_host_approval_mode((body or {}).get("mode") or default_mode)
            row = session.get(RagbaseSession, session_id)
            if row is None:
                # 会话尚未落库时仍接受模式，避免前端切换失败
                return _ok({"mode": mode, "default": default_mode})
            meta = dict(row.meta or {})
            meta["host_approval_mode"] = mode
            row.meta = meta
            row.updated_at = _utcnow()
            session.commit()
            return _ok({"mode": mode, "default": default_mode})

    # ---- artifacts ----
    @router.get("/sessions/{session_id}/artifacts")
    def list_session_artifacts(session_id: str):
        with session_factory() as session:
            return _ok(SessionArtifactService(session, files_root).ListSession(session_id))

    @router.get("/sessions/{session_id}/messages/{message_id}/artifacts")
    def list_message_artifacts(session_id: str, message_id: str):
        with session_factory() as session:
            return _ok(SessionArtifactService(session, files_root).ListMessage(session_id, message_id))

    @router.get("/sessions/{session_id}/messages/{message_id}/artifacts/{index}/download")
    def download_artifact(session_id: str, message_id: str, index: int):
        with session_factory() as session:
            try:
                row, path = SessionArtifactService(session, files_root).GetFile(session_id, message_id, index)
            except (ValueError, FileNotFoundError) as exc:
                raise HTTPException(404, str(exc)) from exc
            from ragbase.services.preview_security import content_disposition

            return Response(
                content=path.read_bytes(),
                media_type="application/octet-stream",
                headers={
                    "Content-Disposition": content_disposition(
                        "attachment", row.file_name or path.name
                    )
                },
            )

    @router.delete("/sessions/{session_id}/messages/{message_id}/artifacts/{index}")
    def delete_message_artifact(session_id: str, message_id: str, index: int):
        with session_factory() as session:
            try:
                SessionArtifactService(session, files_root).SoftDelete(session_id, message_id, index)
                session.commit()
                return _ok({})
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from exc

    @router.get("/artifacts")
    def artifact_library(
        keyword: str = "",
        file_types: str = "",
        page: int = 1,
        page_size: int = 20,
    ):
        types = [t for t in (file_types or "").split(",") if t.strip()]
        with session_factory() as session:
            data = SessionArtifactService(session, files_root).Library(
                user_id="user-local-admin",
                keyword=keyword,
                file_types=types,
                page=page,
                page_size=page_size,
            )
            return {
                "success": True,
                "data": data["items"],
                "total": data["total"],
                "page": data["page"],
                "page_size": data["page_size"],
            }

    @router.delete("/artifacts")
    def delete_artifact_library(
        session_id: str,
        message_id: str,
        index: int,
    ):
        with session_factory() as session:
            try:
                data = SessionArtifactService(session, files_root).DeleteLibraryFile(
                    session_id=session_id, message_id=message_id, index=index
                )
                session.commit()
                return _ok(data)
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from exc

    # ---- chat history ----
    @router.get("/tenants/kv/chat-history-config")
    def get_chat_history_config():
        with session_factory() as session:
            return _ok(ChatHistoryService(session).GetConfig())

    @router.put("/tenants/kv/chat-history-config")
    def put_chat_history_config(body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            try:
                data = ChatHistoryService(session).SetConfig(body or {})
                session.commit()
                return _ok(data)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc

    @router.get("/messages/chat-history-stats")
    def chat_history_stats():
        with session_factory() as session:
            return _ok(ChatHistoryService(session).Stats())

    @router.post("/messages/search")
    def search_messages(body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            data = ChatHistoryService(session).Search(
                str(body.get("query") or ""),
                mode=str(body.get("mode") or "keyword"),
                limit=int(body.get("limit") or 20),
                session_ids=body.get("session_ids"),
            )
            return _ok(data)

    @router.post("/messages/chat-history-index/clear")
    def clear_chat_history_index():
        with session_factory() as session:
            data = ChatHistoryService(session).ClearIndex()
            session.commit()
            return _ok(data)

    # ---- assistant config KV ----
    @router.get("/tenants/kv/assistant-config")
    def get_assistant_config():
        with session_factory() as session:
            row = session.get(RagbaseTenantKV, {"tenant_id": 1, "key": "assistant-config"})
            return _ok(dict(row.value or {}) if row else {})

    @router.put("/tenants/kv/assistant-config")
    def put_assistant_config(body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            row = session.get(RagbaseTenantKV, {"tenant_id": 1, "key": "assistant-config"})
            if row is None:
                session.add(RagbaseTenantKV(tenant_id=1, key="assistant-config", value=body or {}))
            else:
                row.value = body or {}
                row.updated_at = _utcnow()
            session.commit()
            return _ok(body or {})

    app.include_router(router)
