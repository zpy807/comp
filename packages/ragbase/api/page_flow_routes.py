"""网页主流程对齐：会话、SSE 对话、内置智能体、收藏、预览等。

目标是让复用的 Ragbase Vue 在 Scope A 页面上能走通：
列表 → 详情 → 文档/分块 → 新对话检索问答 → 智能体列表。
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from ragbase.api.agent_routes import bind_resume_runtime, get_pending_store, mount_agent_routes
from ragbase.agent.engine import AgentEngine, is_smart_reasoning
from ragbase.agent.errors import ConfigError
from ragbase.services.session_knowledge_qa import knowledge_qa
from ragbase.agent.resume_scheduler import iter_resume_sse
from ragbase.agent.stream_queue import get_resume_hub
from ragbase.agent.types import CustomAgentConfig
from ragbase.services.chat_history import ChatHistoryService
from ragbase.services.chunk import ChunkService
from ragbase.services.custom_agent import CustomAgentService
from ragbase.services.knowledge import KnowledgeService
from ragbase.services.memory import MemoryService
from ragbase.services.retriever import HybridSearchService
from ragbase.services.session import SessionService
from ragbase.services.session_busy_gate import ErrSessionRewindLocked
from ragbase.services.session_steer import SessionSteerService
from ragbase.services.session_turn import hold_session_turn, reject_send_if_rewinding
from ragbase.services.temporary_document import TemporaryDocumentService, attachment_wait_timeout_sec
from ragbase.services.util import new_id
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
    local_browser_enabled: bool = False
    summary_model_id: str | None = None
    mentioned_items: list[dict[str, Any]] = Field(default_factory=list)
    tag_ids: list[str] = Field(default_factory=list)
    mcp_service_ids: list[str] = Field(default_factory=list)
    skill_names: list[str] = Field(default_factory=list)
    images: list[Any] = Field(default_factory=list)
    attachment_ids: list[str] = Field(default_factory=list)
    attachment_uploads: list[Any] = Field(default_factory=list)
    reasoning_effort: str = ""
    page_context: dict[str, Any] | None = None
    assistant_access: dict[str, Any] | None = None


def _sse(payload: dict[str, Any]) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _resume_marker_ready(events: list[dict[str, Any]], pending_id: str) -> bool:
    """对照官方：agent_query.resume_pending_id 或 run_resumed.pending_id。"""
    for ev in events:
        data = ev.get("data") or {}
        rtype = ev.get("response_type") or ""
        if rtype == "agent_query" and data.get("resume_pending_id") == pending_id:
            return True
        if rtype == "run_resumed" and data.get("pending_id") == pending_id:
            return True
    return False



def mount_page_flow(app, session_factory, data_dir: Path) -> None:
    # 智能体 CRUD / 目录 / HITL（须先于本文件旧路由，避免重复）
    mount_agent_routes(app, session_factory)
    files_root = data_dir / "ragbase_files"
    bind_resume_runtime(
        session_factory=session_factory,
        files_root=files_root,
        messages_by_session=_MESSAGES,
    )

    router = APIRouter(prefix="/api/v1", tags=["ragbase-page-flow"])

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
        # 对齐官方 HasKnowledgeRetrievalScope：未选库且智能体未绑定 → 纯聊天，禁止默默绑第一个库
        _ = session
        kb_ids = [str(x) for x in (body.knowledge_base_ids or []) if x]
        if not kb_ids and agent_cfg.kb_selection_mode == "selected":
            kb_ids = [str(x) for x in (agent_cfg.knowledge_bases or []) if x]
        return kb_ids

    def _default_chat_model_id(session) -> str:
        from ragbase.services.model import get_default_settings

        mid = str(get_default_settings(1, session=session).get("chat_model_id") or "").strip()
        return mid or "local-summary"

    def _load_agent_config(session, agent_id: str | None) -> CustomAgentConfig:
        if not agent_id:
            return CustomAgentConfig.from_dict(
                {
                    "agent_mode": "quick-answer",
                    "multi_turn_enabled": True,
                    "history_turns": 5,
                    "model_id": _default_chat_model_id(session),
                }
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
        # HTTP 发送侧先占租约，再进入 KnowledgeQA（官方 turnLeaseHeld=true）
        try:
            reject_send_if_rewinding(session_id)
        except ErrSessionRewindLocked as exc:
            raise HTTPException(
                status_code=409, detail="session rewind is in progress"
            ) from exc
        release_turn, hold_err = hold_session_turn(session_id)
        if hold_err is not None:
            if isinstance(hold_err, ErrSessionRewindLocked):
                raise HTTPException(
                    status_code=409, detail="session rewind is in progress"
                )
            raise HTTPException(status_code=500, detail=str(hold_err))

        def gen():
            answer_acc = []
            refs_acc: list[Any] = []
            try:
                with session_factory() as session:
                    store = LocalFileStore(files_root)
                    kn = KnowledgeService(session, store)
                    retrieve = HybridSearchService(session)
                    cfg = CustomAgentConfig.from_dict(
                        {
                            "agent_mode": "quick-answer",
                            # 对齐 builtin-quick-answer：多轮开、history_turns=5
                            "multi_turn_enabled": True,
                            "history_turns": 5,
                            "model_id": body.summary_model_id
                            or _default_chat_model_id(session),
                        }
                    )
                    if body.reasoning_effort:
                        cfg.reasoning_effort = body.reasoning_effort
                    kb_ids = _resolve_kb_ids(session, body, cfg)
                    # 快速问答：发送后等待临时附件就绪（默认 60s）
                    if body.attachment_ids:
                        TemporaryDocumentService(session, files_root).WaitReady(
                            session_id,
                            body.attachment_ids,
                            timeout_sec=attachment_wait_timeout_sec(),
                        )
                    for chunk in knowledge_qa(
                        session=session,
                        retrieve=retrieve,
                        query=query,
                        knowledge_base_ids=kb_ids,
                        knowledge_ids=body.knowledge_ids,
                        agent=cfg,
                        req_id=req_id,
                        assistant_message_id=assistant_id,
                        session_id=session_id,
                        turn_lease_held=True,
                        web_search_enabled=bool(body.web_search_enabled),
                        summary_model_id=body.summary_model_id or "",
                        reasoning_effort=body.reasoning_effort or "",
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
                    "request_id": req_id,
                    "mentioned_items": body.mentioned_items,
                    "attachment_ids": body.attachment_ids,
                    "created_at": datetime.now(timezone.utc).isoformat(),
                    "is_completed": True,
                }
                asst_msg = {
                    "id": assistant_id,
                    "session_id": session_id,
                    "role": "assistant",
                    "content": answer,
                    "request_id": req_id,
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
                # 同时落库，供分叉/回滚/历史搜索使用
                with session_factory() as persist:
                    svc = SessionService(persist)
                    svc.Ensure(session_id, source=body.channel or "web")
                    if body.reasoning_effort:
                        row = svc.Get(session_id)
                        if row:
                            from ragbase.store.db import RagbaseSession as _WS

                            dbrow = persist.get(_WS, session_id)
                            if dbrow:
                                dbrow.reasoning_effort = body.reasoning_effort
                    svc.AppendMessage(session_id, user_msg)
                    svc.AppendMessage(session_id, asst_msg)
                    svc.TouchTitle(session_id, query)
                    ChatHistoryService(persist).IndexPair(
                        session_id=session_id,
                        session_title=(svc.Get(session_id) or {}).get("title") or "",
                        request_id=req_id,
                        query_content=query,
                        answer_content=answer,
                    )
                    persist.commit()
            finally:
                release_turn()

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
                from ragbase.store.db import RagbaseSession as _WekSession

                db_sess = session.get(_WekSession, session_id)
                if db_sess is not None and (db_sess.kind or "") == "automation":
                    yield _sse(
                        {
                            "id": req_id,
                            "response_type": "error",
                            "content": "manual messages are not allowed on automation sessions",
                            "done": True,
                        }
                    )
                    return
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

                # 输入框选中的模型优先；内置 local-summary 占位时改用空间默认对话模型
                if body.summary_model_id:
                    cfg.model_id = body.summary_model_id
                elif not cfg.resolved_model_id() or cfg.resolved_model_id() == "local-summary":
                    cfg.model_id = _default_chat_model_id(session)
                if body.reasoning_effort:
                    cfg.reasoning_effort = body.reasoning_effort
                kb_ids = _resolve_kb_ids(session, body, cfg)
                if body.attachment_ids:
                    TemporaryDocumentService(session, files_root).WaitReady(
                        session_id,
                        body.attachment_ids,
                        timeout_sec=attachment_wait_timeout_sec(),
                    )

                memory_svc = MemoryService(session)
                # 显式「记住：」即时写入
                memory_svc.MaybeRememberExplicit(query, session_id=session_id)
                recall = memory_svc.Recall(query)
                if recall.get("used"):
                    yield _sse(
                        {
                            "id": req_id,
                            "response_type": "memory_recalled",
                            "content": "",
                            "data": {"memories": recall["used"]},
                            "done": False,
                            "assistant_message_id": assistant_id,
                        }
                    )
                memory_prompt = str(recall.get("prompt") or "")
                if memory_prompt and cfg.system_prompt:
                    cfg.system_prompt = f"{cfg.system_prompt}{memory_prompt}"
                elif memory_prompt:
                    cfg.system_prompt = memory_prompt.strip()

                # 仅联调：环境开关打开且提问以魔法前缀开头时，固定先 ask_user 挂起，
                # 方便浏览器验证「确认后挂接 continue-stream」。
                e2e_ask = (
                    os.environ.get("RAGBASE_E2E_HOOKS") == "1"
                    and query.startswith("__e2e_ask_user__")
                )
                e2e_chat_fn = None
                if e2e_ask:
                    cfg = CustomAgentConfig.from_dict(
                        {
                            "agent_mode": "smart-reasoning",
                            "access_level": "confirm",
                            "allowed_tools": ["ask_user"],
                            "max_iterations": 5,
                            "model_id": cfg.resolved_model_id() or "local-summary",
                        }
                    )
                    calls = {"n": 0}

                    def e2e_chat_fn(*, messages, tools=None):
                        calls["n"] += 1
                        if calls["n"] == 1:
                            return {
                                "content": "",
                                "tool_calls": [
                                    {
                                        "id": "call_ask_e2e",
                                        "name": "ask_user",
                                        "arguments": {"question": "E2E：继续吗？"},
                                    }
                                ],
                                "finish_reason": "tool_calls",
                            }
                        return {
                            "content": "E2E 已根据你的回答继续。",
                            "tool_calls": [],
                            "finish_reason": "stop",
                        }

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
                            chat_fn=e2e_chat_fn,
                        )
                        stream = engine.run(
                            query, req_id=req_id, assistant_message_id=assistant_id
                        )
                    else:
                        stream = knowledge_qa(
                            session=session,
                            retrieve=retrieve,
                            query=query,
                            knowledge_base_ids=kb_ids,
                            knowledge_ids=body.knowledge_ids,
                            agent=cfg,
                            req_id=req_id,
                            assistant_message_id=assistant_id,
                            session_id=session_id,
                            web_search_enabled=bool(body.web_search_enabled),
                            summary_model_id=body.summary_model_id or "",
                            reasoning_effort=body.reasoning_effort or "",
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
                except Exception as exc:
                    yield _sse(
                        {
                            "id": req_id,
                            "response_type": "error",
                            "content": f"chat failed: {exc}",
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
                "request_id": req_id,
                "mentioned_items": body.mentioned_items,
                "attachment_ids": body.attachment_ids,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "is_completed": True,
            }
            asst_msg = {
                "id": assistant_id,
                "session_id": session_id,
                "role": "assistant",
                "content": answer,
                "request_id": req_id,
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
            with session_factory() as persist:
                svc = SessionService(persist)
                svc.Ensure(session_id, source=body.channel or "web")
                if body.reasoning_effort:
                    from ragbase.store.db import RagbaseSession as _WS

                    dbrow = persist.get(_WS, session_id)
                    if dbrow:
                        dbrow.reasoning_effort = body.reasoning_effort
                svc.AppendMessage(session_id, user_msg)
                svc.AppendMessage(session_id, asst_msg)
                svc.TouchTitle(session_id, query)
                if not suspended:
                    ChatHistoryService(persist).IndexPair(
                        session_id=session_id,
                        session_title=(svc.Get(session_id) or {}).get("title") or "",
                        request_id=req_id,
                        query_content=query,
                        answer_content=answer,
                    )
                mem = MemoryService(persist)
                mem.ScheduleExtraction(session_id, message_id=user_msg["id"])
                if refs_acc:
                    mem.RecordAnswerSources(
                        [
                            {
                                "knowledge_id": r.get("knowledge_id") or r.get("id"),
                                "knowledge_base_id": r.get("knowledge_base_id") or "",
                                "title": r.get("knowledge_title")
                                or r.get("knowledge_filename")
                                or r.get("title")
                                or "",
                            }
                            for r in refs_acc
                            if isinstance(r, dict)
                        ]
                    )
                # auto 模式下同步跑一次启发式抽取（无独立 worker 时的联调路径）
                mem.RunExtraction(
                    messages=[user_msg],
                    session_id=session_id,
                    inferred=True,
                )
                persist.commit()

        return StreamingResponse(
            gen(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    # ---- sessions（DB 优先，内存兼容热会话）----
    @router.get("/sessions")
    def list_sessions(page: int = 1, page_size: int = 20, source: str | None = None, kind: str | None = None):
        with session_factory() as session:
            try:
                data = SessionService(session).List(
                    page=page,
                    page_size=page_size,
                    source=source,
                    kind=kind,
                    admin_channel_view=True,
                )
            except PermissionError as exc:
                raise HTTPException(403, str(exc)) from exc
            return {"success": True, "data": data["items"], "total": data["total"]}

    @router.post("/sessions")
    def create_session(body: SessionIn = SessionIn()):
        with session_factory() as session:
            row = SessionService(session).Create(
                title=body.title,
                description=body.description,
                kind=body.kind,
                project_dir=body.project_dir,
            )
            session.commit()
            _SESSIONS[row["id"]] = row
            _MESSAGES[row["id"]] = []
            return _ok(row)

    @router.get("/sessions/{session_id}")
    def get_session(session_id: str):
        with session_factory() as session:
            row = SessionService(session).Get(session_id) or _SESSIONS.get(session_id)
            if not row:
                raise HTTPException(404, "session not found")
            return _ok(row)

    @router.put("/sessions/{session_id}")
    def update_session(session_id: str, body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            try:
                row = SessionService(session).Update(
                    session_id,
                    title=body.get("title"),
                    description=body.get("description"),
                )
                session.commit()
                _SESSIONS[session_id] = row
                return _ok(row)
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from exc

    @router.delete("/sessions/{session_id}")
    def delete_session(session_id: str):
        with session_factory() as session:
            SessionService(session).Delete(session_id)
            ChatHistoryService(session).DeleteBySession(session_id)
            session.commit()
        _SESSIONS.pop(session_id, None)
        _MESSAGES.pop(session_id, None)
        return _ok({"id": session_id})

    @router.delete("/sessions/batch")
    def delete_sessions_batch(body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            SessionService(session).DeleteBatch(
                body.get("ids") or [], delete_all=bool(body.get("delete_all"))
            )
            session.commit()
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
        with session_factory() as session:
            try:
                row = SessionService(session).SetPinned(session_id, True)
                session.commit()
                return _ok(row)
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from exc

    @router.delete("/sessions/{session_id}/pin")
    def unpin_session(session_id: str):
        with session_factory() as session:
            try:
                row = SessionService(session).SetPinned(session_id, False)
                session.commit()
                return _ok(row)
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from exc

    @router.post("/sessions/{session_id}/generate_title")
    def generate_title(session_id: str, body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            svc = SessionService(session)
            row = svc.Get(session_id)
            title = (body.get("title") or (row or {}).get("title") or "新对话")[:40]
            if row:
                row = svc.Update(session_id, title=title)
                session.commit()
            return _ok({"title": title})

    @router.post("/sessions/{session_id}/stop")
    def stop_session(session_id: str, body: dict = Body(default_factory=dict)):
        message_id = str(body.get("message_id") or "")
        with session_factory() as session:
            # 停止生成时丢弃排队中的追加消息
            SessionSteerService(session).DropAll(session_id)
            if message_id:
                SessionService(session).UpdateMessage(
                    message_id, is_completed=True, run_state="cancelled"
                )
            session.commit()
        # 同步内存侧
        for m in _MESSAGES.get(session_id) or []:
            if not message_id or m.get("id") == message_id:
                if m.get("role") == "assistant" and not m.get("is_completed"):
                    m["is_completed"] = True
                    m["run_state"] = "cancelled"
        return _ok({})

    @router.delete("/sessions/{session_id}/messages")
    def clear_messages(session_id: str):
        with session_factory() as session:
            SessionService(session).ClearMessages(session_id)
            ChatHistoryService(session).DeleteBySession(session_id)
            session.commit()
        _MESSAGES[session_id] = []
        return _ok({})

    @router.get("/messages/{session_id}/load")
    def load_messages(session_id: str, limit: int = 50, before_time: str | None = None):
        with session_factory() as session:
            rows = SessionService(session).ListMessages(
                session_id, limit=limit, before_time=before_time
            )
            if not rows:
                # 回退内存热会话
                mem = list(_MESSAGES.get(session_id) or [])
                if before_time:
                    mem = [m for m in mem if (m.get("created_at") or "") < before_time]
                rows = mem[-limit:]
            return _ok(rows, total=len(rows))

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
        resource_urls: str = "",
    ):
        """挂接 HITL 续跑事件流（按助手消息订阅队列）。

        对照官方 ContinueStream：message_id 必填；带 resume_pending_id 且消息
        未完成时，事件里必须已有恢复标记，否则 JSON 409（不要先写 SSE）。
        resource_urls 非法时在写 SSE 前返回 JSON 400。
        """
        if not message_id:
            raise HTTPException(400, "Missing message ID")

        # 对照官方：先解析 resource_urls，再开 SSE
        from ragbase.storageurl import (
            NewRequestRewriter,
            NewStreamRewriter,
            ParseModeError,
            ResolveMode,
        )

        try:
            url_mode = ResolveMode(resource_urls or None)
        except ParseModeError as exc:
            raise HTTPException(400, detail={"success": False, "error": str(exc)}) from exc

        # 对照官方 NewRequestRewriter(ctx, mode, fileService, storageResolver)
        import os

        from ragbase.storageurl import LocalFileService, LocalStorageBaseDir

        default_file_svc = LocalFileService(
            LocalStorageBaseDir(),
            (os.getenv("APP_EXTERNAL_URL") or "").strip(),
        )
        stream_rewriter = NewStreamRewriter(
            NewRequestRewriter(url_mode, default_svc=default_file_svc)
        )
        delta_types = frozenset({"answer", "thinking", "reflection"})
        terminal_types = frozenset({"complete", "error", "session_interrupted"})

        # 对照官方：门禁与回放都读 StreamManager.GetEvents
        from ragbase.stream import get_stream_manager, stream_event_to_dict

        hub = get_resume_hub()
        q = hub.get(
            session_id=session_id,
            message_id=message_id,
            pending_id=resume_pending_id,
        )
        sm_events, _ = get_stream_manager().GetEvents(session_id, message_id, 0)
        events = [stream_event_to_dict(e) for e in sm_events]
        if not events and q is not None:
            events = list(q.events)

        msg = next(
            (m for m in (_MESSAGES.get(session_id) or []) if m.get("id") == message_id),
            None,
        )
        completed = bool(msg and msg.get("is_completed"))

        if resume_pending_id and not completed:
            if not _resume_marker_ready(events, resume_pending_id):
                raise HTTPException(
                    409,
                    detail={
                        "success": False,
                        "error": "The resumed stream is not ready yet",
                    },
                )
        elif not events:
            raise HTTPException(
                404,
                detail={"success": False, "error": "No stream events found"},
            )

        def _rewrite_payload(payload: dict[str, Any]) -> list[dict[str, Any]]:
            """对照 buildStreamResponseFor + flushHeldStreamContent。"""
            if not stream_rewriter.Enabled():
                return [payload]
            out: list[dict[str, Any]] = []
            rtype = str(payload.get("response_type") or "")
            eid = str(payload.get("id") or (payload.get("data") or {}).get("event_id") or "")
            content = str(payload.get("content") or "")
            data = payload.get("data")
            if rtype in delta_types:
                key = f"{rtype}\x00{eid}"
                payload = dict(payload)
                payload["content"] = stream_rewriter.Push(
                    key, content, flush=bool(payload.get("done")), meta=data
                )
            elif content:
                payload = dict(payload)
                rw = stream_rewriter.Rewriter()
                if rw is not None:
                    payload["content"] = rw.String(content)
            if rtype in terminal_types:
                for key, held in stream_rewriter.FlushAll().items():
                    if not held.content:
                        continue
                    held_type, held_id = key.split("\x00", 1) if "\x00" in key else ("answer", key)
                    out.append(
                        {
                            "id": held_id or eid,
                            "response_type": held_type,
                            "content": held.content,
                            "done": False,
                            "data": held.meta if isinstance(held.meta, dict) else {},
                        }
                    )
            out.append(payload)
            return out

        def gen():
            lines = iter_resume_sse(
                session_id=session_id,
                message_id=message_id,
                resume_pending_id=resume_pending_id,
            )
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
            for line in lines:
                try:
                    payload = json.loads(line[len("data: ") :].strip())
                    if payload.get("response_type") == "complete":
                        for m in _MESSAGES.get(session_id) or []:
                            if m.get("id") == message_id:
                                m["is_completed"] = True
                                m["run_state"] = ""
                                data = payload.get("data") or {}
                                if data.get("final_content"):
                                    m["content"] = data["final_content"]
                                if data.get("agent_steps"):
                                    m["agent_steps"] = data["agent_steps"]
                    for frame in _rewrite_payload(payload):
                        yield _sse(frame)
                except Exception:
                    yield line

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
        from ragbase.services.preview_security import (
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
        from ragbase.services.preview_security import (
            content_disposition,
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
                "Content-Disposition": content_disposition(
                    "attachment", row.file_name or path.name
                ),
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
