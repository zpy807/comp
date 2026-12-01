"""网页主流程对齐：会话、SSE 对话、内置智能体、收藏、预览等。

目标是让复用的 WeKnora Vue 在 Scope A 页面上能走通：
列表 → 详情 → 文档/分块 → 新对话检索问答 → 智能体列表。
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from weknora.api.agent_routes import bind_resume_runtime, get_pending_store, mount_agent_routes
from weknora.agent.engine import AgentEngine, is_smart_reasoning
from weknora.agent.errors import ConfigError
from weknora.agent.quick_answer import run_quick_answer
from weknora.agent.resume_scheduler import iter_resume_sse
from weknora.agent.types import CustomAgentConfig
from weknora.services.chunk import ChunkService
from weknora.services.custom_agent import CustomAgentService
from weknora.services.knowledge import KnowledgeService
from weknora.services.retriever import HybridSearchService
from weknora.services.util import new_id
from common.adapters import LocalFileStore

_NOW = datetime.now(timezone.utc).isoformat()

# 进程内会话/消息（联调够用；重启清空）
_SESSIONS: dict[str, dict[str, Any]] = {}
_MESSAGES: dict[str, list[dict[str, Any]]] = {}
_FAVORITES: dict[str, set[str]] = {"kb": set(), "agent": set()}


def _ok(data=None, **extra):
    body = {"success": True}
    if data is not None:
        body["data"] = data
    body.update(extra)
    return body


class SessionIn(BaseModel):
    title: str = ""
    description: str = ""
    kind: str = ""
    project_dir: str = ""


class ChatBody(BaseModel):
    query: str = ""
    query_text: str = ""
    channel: str = "web"
    knowledge_base_ids: list[str] = Field(default_factory=list)
    knowledge_ids: list[str] = Field(default_factory=list)
    agent_enabled: bool = False
    agent_id: str | None = None
    agent_source_tenant_id: str | int | None = None
    web_search_enabled: bool = False
    summary_model_id: str | None = None
    mentioned_items: list[dict[str, Any]] = Field(default_factory=list)
    tag_ids: list[str] = Field(default_factory=list)


def _sse(payload: dict[str, Any]) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def mount_page_flow(app, session_factory, data_dir: Path) -> None:
    # 智能体 CRUD / 目录 / HITL（须先于本文件旧路由，避免重复）
    mount_agent_routes(app, session_factory)
    files_root = data_dir / "weknora_files"
    bind_resume_runtime(
        session_factory=session_factory,
        files_root=files_root,
        messages_by_session=_MESSAGES,
    )

    router = APIRouter(prefix="/api/v1", tags=["weknora-page-flow"])

    def _ensure_session(session_id: str) -> None:
        if session_id not in _SESSIONS:
            now = datetime.now(timezone.utc).isoformat()
            _SESSIONS[session_id] = {
                "id": session_id,
                "title": "新对话",
                "kind": "",
                "source": "web",
                "created_at": now,
                "updated_at": now,
            }
            _MESSAGES.setdefault(session_id, [])

    def _resolve_kb_ids(session, body: ChatBody, agent_cfg: CustomAgentConfig) -> list[str]:
        kb_ids = list(body.knowledge_base_ids or [])
        if not kb_ids and agent_cfg.kb_selection_mode == "selected":
            kb_ids = list(agent_cfg.knowledge_bases or [])
        if not kb_ids:
            from weknora.services.knowledge_base import KnowledgeBaseService

            kbs = KnowledgeBaseService(session).ListKnowledgeBases()
            if kbs:
                kb_ids = [kbs[0].id]
        return kb_ids

    def _load_agent_config(session, agent_id: str | None) -> CustomAgentConfig:
        if not agent_id:
            return CustomAgentConfig.from_dict(
                {"agent_mode": "quick-answer", "model_id": "local-summary"}
            )
        svc = CustomAgentService(session)
        row = svc.GetAgent(agent_id)
        if not row:
            raise HTTPException(404, f"agent not found: {agent_id}")
        return CustomAgentConfig.from_dict(row.get("config") or {})

    def stream_knowledge_qa(session_id: str, body: ChatBody):
        """KnowledgeQA 路径：始终走快速问答流水线。"""
        query = (body.query or body.query_text or "").strip()
        req_id = new_id()
        assistant_id = new_id()
        _ensure_session(session_id)

        def gen():
            answer_acc = []
            refs_acc: list[Any] = []
            with session_factory() as session:
                store = LocalFileStore(files_root)
                kn = KnowledgeService(session, store)
                retrieve = HybridSearchService(session)
                cfg = CustomAgentConfig.from_dict(
                    {
                        "agent_mode": "quick-answer",
                        "model_id": body.summary_model_id or "local-summary",
                    }
                )
                kb_ids = _resolve_kb_ids(session, body, cfg)
                for chunk in run_quick_answer(
                    session=session,
                    retrieve=retrieve,
                    config=cfg,
                    query=query,
                    knowledge_base_ids=kb_ids,
                    knowledge_ids=body.knowledge_ids,
                    req_id=req_id,
                    assistant_message_id=assistant_id,
                ):
                    # 从 complete 事件提取最终答案做落库
                    if '"response_type": "answer"' in chunk or '"response_type":"answer"' in chunk:
                        try:
                            payload = json.loads(chunk[len("data: ") :].strip())
                            if payload.get("content"):
                                answer_acc.append(payload["content"])
                            data = payload.get("data") or {}
                            if data.get("knowledge_references"):
                                refs_acc = data["knowledge_references"]
                        except Exception:
                            pass
                    yield chunk
            answer = "".join(answer_acc)
            user_msg = {
                "id": new_id(),
                "session_id": session_id,
                "role": "user",
                "content": query,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "is_completed": True,
            }
            asst_msg = {
                "id": assistant_id,
                "session_id": session_id,
                "role": "assistant",
                "content": answer,
                "knowledge_references": refs_acc,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "is_completed": True,
            }
            _MESSAGES.setdefault(session_id, []).extend([user_msg, asst_msg])
            if session_id in _SESSIONS:
                _SESSIONS[session_id]["updated_at"] = datetime.now(timezone.utc).isoformat()
                if not _SESSIONS[session_id].get("title") or _SESSIONS[session_id]["title"] in (
                    "",
                    "新对话",
                ):
                    _SESSIONS[session_id]["title"] = query[:40] or "新对话"

        return StreamingResponse(
            gen(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    def stream_agent_chat(session_id: str, body: ChatBody):
        query = (body.query or body.query_text or "").strip()
        req_id = new_id()
        assistant_id = new_id()
        _ensure_session(session_id)

        # agent 模式要求 agent_id
        if body.agent_enabled or body.agent_id:
            if not body.agent_id:
                raise HTTPException(400, "agent_id required when agent mode is enabled")

        def gen():
            answer_acc: list[str] = []
            steps_acc: list[Any] = []
            refs_acc: list[Any] = []
            suspended = False
            with session_factory() as session:
                store = LocalFileStore(files_root)
                kn = KnowledgeService(session, store)
                chunks = ChunkService(session)
                retrieve = HybridSearchService(session)
                try:
                    cfg = _load_agent_config(session, body.agent_id)
                except HTTPException as exc:
                    yield _sse(
                        {
                            "id": req_id,
                            "response_type": "error",
                            "content": str(exc.detail),
                            "done": True,
                        }
                    )
                    return

                if body.summary_model_id and not cfg.resolved_model_id():
                    cfg.model_id = body.summary_model_id
                kb_ids = _resolve_kb_ids(session, body, cfg)

                try:
                    if is_smart_reasoning(cfg):
                        engine = AgentEngine(
                            session=session,
                            knowledge=kn,
                            chunks=chunks,
                            retrieve=retrieve,
                            config=cfg,
                            knowledge_base_ids=kb_ids,
                            knowledge_ids=body.knowledge_ids,
                            session_id=session_id,
                            messages_by_session=_MESSAGES,
                            pending_store=get_pending_store(),
                        )
                        stream = engine.run(
                            query, req_id=req_id, assistant_message_id=assistant_id
                        )
                    else:
                        stream = run_quick_answer(
                            session=session,
                            retrieve=retrieve,
                            config=cfg,
                            query=query,
                            knowledge_base_ids=kb_ids,
                            knowledge_ids=body.knowledge_ids,
                            req_id=req_id,
                            assistant_message_id=assistant_id,
                        )
                    for chunk in stream:
                        try:
                            payload = json.loads(chunk[len("data: ") :].strip())
                            rt = payload.get("response_type")
                            if rt == "run_suspended":
                                suspended = True
                            if rt == "answer" and payload.get("content"):
                                answer_acc.append(payload["content"])
                            data = payload.get("data") or {}
                            if data.get("knowledge_references"):
                                refs_acc = data["knowledge_references"]
                            if data.get("agent_steps"):
                                steps_acc = data["agent_steps"]
                        except Exception:
                            pass
                        yield chunk
                except ConfigError as exc:
                    yield _sse(
                        {
                            "id": req_id,
                            "response_type": "error",
                            "content": str(exc),
                            "done": True,
                        }
                    )
                    return

                session.commit()

            answer = "".join(answer_acc)
            user_msg = {
                "id": new_id(),
                "session_id": session_id,
                "role": "user",
                "content": query,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "is_completed": True,
            }
            asst_msg = {
                "id": assistant_id,
                "session_id": session_id,
                "role": "assistant",
                "content": answer,
                "knowledge_references": refs_acc,
                "agent_steps": steps_acc,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "is_completed": not suspended,
                "run_state": "awaiting_input" if suspended else "",
            }
            _MESSAGES.setdefault(session_id, []).extend([user_msg, asst_msg])
            if session_id in _SESSIONS:
                _SESSIONS[session_id]["updated_at"] = datetime.now(timezone.utc).isoformat()
                if not _SESSIONS[session_id].get("title") or _SESSIONS[session_id]["title"] in (
                    "",
                    "新对话",
                ):
                    _SESSIONS[session_id]["title"] = query[:40] or "新对话"

        return StreamingResponse(
            gen(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    # ---- sessions ----
    @router.get("/sessions")
    def list_sessions(page: int = 1, page_size: int = 20, source: str | None = None, kind: str | None = None):
        rows = list(_SESSIONS.values())
        if kind:
            rows = [r for r in rows if (r.get("kind") or "") == kind]
        if source:
            rows = [r for r in rows if (r.get("source") or "web") == source]
        rows.sort(key=lambda r: r.get("updated_at") or "", reverse=True)
        start = max(0, (page - 1) * page_size)
        return {"success": True, "data": rows[start : start + page_size], "total": len(rows)}

    @router.post("/sessions")
    def create_session(body: SessionIn = SessionIn()):
        sid = new_id()
        now = datetime.now(timezone.utc).isoformat()
        row = {
            "id": sid,
            "title": body.title or "新对话",
            "description": body.description or "",
            "kind": body.kind or "",
            "source": "web",
            "created_at": now,
            "updated_at": now,
        }
        _SESSIONS[sid] = row
        _MESSAGES[sid] = []
        return _ok(row)

    @router.get("/sessions/{session_id}")
    def get_session(session_id: str):
        row = _SESSIONS.get(session_id)
        if not row:
            raise HTTPException(404, "session not found")
        return _ok(row)

    @router.put("/sessions/{session_id}")
    def update_session(session_id: str, body: dict = Body(default_factory=dict)):
        row = _SESSIONS.get(session_id)
        if not row:
            raise HTTPException(404, "session not found")
        if "title" in body:
            row["title"] = body["title"]
        row["updated_at"] = datetime.now(timezone.utc).isoformat()
        return _ok(row)

    @router.delete("/sessions/{session_id}")
    def delete_session(session_id: str):
        _SESSIONS.pop(session_id, None)
        _MESSAGES.pop(session_id, None)
        return _ok({"id": session_id})

    @router.delete("/sessions/batch")
    def delete_sessions_batch(body: dict = Body(default_factory=dict)):
        if body.get("delete_all"):
            _SESSIONS.clear()
            _MESSAGES.clear()
        else:
            for sid in body.get("ids") or []:
                _SESSIONS.pop(sid, None)
                _MESSAGES.pop(sid, None)
        return _ok({})

    @router.post("/sessions/{session_id}/pin")
    def pin_session(session_id: str):
        row = _SESSIONS.get(session_id)
        if row:
            row["is_pinned"] = True
        return _ok(row or {"id": session_id})

    @router.delete("/sessions/{session_id}/pin")
    def unpin_session(session_id: str):
        row = _SESSIONS.get(session_id)
        if row:
            row["is_pinned"] = False
        return _ok(row or {"id": session_id})

    @router.post("/sessions/{session_id}/generate_title")
    def generate_title(session_id: str, body: dict = Body(default_factory=dict)):
        row = _SESSIONS.get(session_id)
        title = (body.get("title") or (row or {}).get("title") or "新对话")[:40]
        if row:
            row["title"] = title
        return _ok({"title": title})

    @router.post("/sessions/{session_id}/stop")
    def stop_session(session_id: str, body: dict = Body(default_factory=dict)):
        _ = (session_id, body)
        return _ok({})

    @router.delete("/sessions/{session_id}/messages")
    def clear_messages(session_id: str):
        _MESSAGES[session_id] = []
        return _ok({})

    @router.get("/messages/{session_id}/load")
    def load_messages(session_id: str, limit: int = 50, before_time: str | None = None):
        rows = list(_MESSAGES.get(session_id) or [])
        if before_time:
            rows = [m for m in rows if (m.get("created_at") or "") < before_time]
        rows = rows[-limit:]
        return _ok(rows, total=len(_MESSAGES.get(session_id) or []))

    # ---- chat SSE（覆盖 JSON 版，供网页流式展示）----
    @router.post("/knowledge-chat/{session_id}")
    async def knowledge_chat_sse(session_id: str, body: ChatBody):
        return stream_knowledge_qa(session_id, body)

    @router.post("/agent-chat/{session_id}")
    async def agent_chat_sse(session_id: str, body: ChatBody):
        return stream_agent_chat(session_id, body)

    @router.get("/sessions/continue-stream/{session_id}")
    def continue_stream(
        session_id: str,
        message_id: str = "",
        resume_pending_id: str = "",
    ):
        """挂接 HITL 续跑事件流（按助手消息订阅队列）。"""
        if not message_id and not resume_pending_id:
            raise HTTPException(400, "message_id or resume_pending_id required")

        def gen():
            lines = iter_resume_sse(
                session_id=session_id,
                message_id=message_id,
                resume_pending_id=resume_pending_id,
            )
            if lines is None:
                # 队列尚未创建时短暂等待（前端会重试）
                import time

                for _ in range(40):
                    time.sleep(0.25)
                    lines = iter_resume_sse(
                        session_id=session_id,
                        message_id=message_id,
                        resume_pending_id=resume_pending_id,
                    )
                    if lines is not None:
                        break
                if lines is None:
                    yield _sse(
                        {
                            "id": resume_pending_id or message_id,
                            "response_type": "error",
                            "content": "resume stream not found",
                            "done": True,
                            "data": {"stage": "continue-stream"},
                        }
                    )
                    return
            completed = False
            for line in lines:
                try:
                    payload = json.loads(line[len("data: ") :].strip())
                    if payload.get("response_type") == "complete":
                        completed = True
                        # 更新内存消息
                        for m in _MESSAGES.get(session_id) or []:
                            if m.get("id") == message_id:
                                m["is_completed"] = True
                                m["run_state"] = ""
                                data = payload.get("data") or {}
                                if data.get("final_content"):
                                    m["content"] = data["final_content"]
                                if data.get("agent_steps"):
                                    m["agent_steps"] = data["agent_steps"]
                except Exception:
                    pass
                yield line
            if not completed:
                pass

        return StreamingResponse(
            gen(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    # ---- favorites / preview / folder ----
    def _favorite_entry(resource_type: str, resource_id: str) -> dict[str, Any]:
        return {
            "user_id": "user-local-admin",
            "tenant_id": 1,
            "resource_type": resource_type,
            "resource_id": resource_id,
            "created_at": _NOW,
        }

    @router.get("/user/favorites")
    def list_favorites(type: str = "kb"):
        ids = sorted(_FAVORITES.get(type) or [])
        return _ok([_favorite_entry(type, i) for i in ids])

    @router.post("/user/favorites")
    def add_favorite(body: dict = Body(default_factory=dict)):
        resource_type = body.get("type") or body.get("resource_type") or "kb"
        resource_id = body.get("id") or body.get("resource_id") or ""
        if not resource_id:
            raise HTTPException(400, "id required")
        if resource_type not in ("kb", "agent"):
            raise HTTPException(400, "unsupported favorite type")
        _FAVORITES.setdefault(resource_type, set()).add(resource_id)
        return _ok(_favorite_entry(resource_type, resource_id))

    @router.delete("/user/favorites/{resource_type}/{resource_id}")
    def remove_favorite(resource_type: str, resource_id: str):
        if resource_type not in ("kb", "agent"):
            raise HTTPException(400, "unsupported favorite type")
        (_FAVORITES.get(resource_type) or set()).discard(resource_id)
        return _ok({"resource_type": resource_type, "resource_id": resource_id})

    @router.put("/knowledge-bases/{kb_id}/pin")
    def pin_kb(kb_id: str):
        _FAVORITES.setdefault("kb", set()).add(kb_id)
        return _ok({"id": kb_id, "is_pinned": True})

    @router.get("/knowledge/{knowledge_id}/preview")
    def preview_knowledge(knowledge_id: str):
        from fastapi.responses import Response
        from weknora.services.preview_security import (
            preview_headers_and_media,
            validate_kb_scoped_path,
        )

        with session_factory() as session:
            store = LocalFileStore(files_root)
            kn = KnowledgeService(session, store)
            try:
                row = kn.GetKnowledge(knowledge_id)
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from exc
            if not row.file_path:
                return StreamingResponse(
                    iter([f"# {row.title}\n\n(no local file)".encode("utf-8")]),
                    media_type="text/plain; charset=utf-8",
                    headers={"X-Content-Type-Options": "nosniff"},
                )
            try:
                path = validate_kb_scoped_path(
                    row.file_path, row.knowledge_base_id, files_root
                )
            except PermissionError as exc:
                raise HTTPException(403, str(exc)) from exc
            except FileNotFoundError as exc:
                raise HTTPException(404, str(exc)) from exc
            media, disposition, headers = preview_headers_and_media(
                row.file_type, row.file_name
            )
            data = path.read_bytes()
            # 预览体量保护：超过 50MB 拒绝
            if len(data) > 50 * 1024 * 1024:
                raise HTTPException(413, "preview payload too large")
            headers = {**headers, "Content-Disposition": disposition}
            return Response(content=data, media_type=media, headers=headers)

    @router.get("/knowledge/{knowledge_id}/download")
    def download_knowledge(knowledge_id: str):
        from fastapi.responses import Response
        from weknora.services.preview_security import (
            preview_headers_and_media,
            validate_kb_scoped_path,
        )

        with session_factory() as session:
            store = LocalFileStore(files_root)
            kn = KnowledgeService(session, store)
            try:
                row = kn.GetKnowledge(knowledge_id)
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from exc
            if not row.file_path:
                raise HTTPException(404, "file not found")
            try:
                path = validate_kb_scoped_path(
                    row.file_path, row.knowledge_base_id, files_root
                )
            except PermissionError as exc:
                raise HTTPException(403, str(exc)) from exc
            except FileNotFoundError as exc:
                raise HTTPException(404, str(exc)) from exc
            _media, _disp, headers = preview_headers_and_media(
                row.file_type, row.file_name
            )
            headers = {
                **headers,
                "Content-Disposition": f'attachment; filename="{row.file_name or path.name}"',
            }
            return Response(
                content=path.read_bytes(),
                media_type="application/octet-stream",
                headers=headers,
            )

    @router.get("/mcp-services")
    def mcp_services():
        return _ok([])

    @router.get("/sessions/{session_id}/local-browser")
    def session_local_browser(session_id: str):
        _ = session_id
        return _ok({"enabled": False})

    @router.get("/sessions/{session_id}/background-work")
    def session_background_work(session_id: str):
        _ = session_id
        return _ok([])

    @router.post("/sessions/{session_id}/messages/{message_id}/suggestions")
    def message_suggestions(session_id: str, message_id: str, body: dict = Body(default_factory=dict)):
        _ = (session_id, message_id, body)
        return _ok({"questions": []})

    app.include_router(router)
