"""网页主流程对齐：会话、SSE 对话、内置智能体、收藏、预览等。

目标是让复用的 WeKnora Vue 在 Scope A 页面上能走通：
列表 → 详情 → 文档/分块 → 新对话检索问答 → 智能体列表。
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, Header, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

from weknora.services.agent import AgentService
from weknora.services.knowledge import KnowledgeService
from weknora.services.util import new_id
from common.adapters import LocalFileStore

router = APIRouter(prefix="/api/v1", tags=["weknora-page-flow"])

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


def _builtin_agents() -> list[dict[str, Any]]:
    return [
        {
            "id": "builtin-quick-answer",
            "name": "快速问答",
            "description": "基于知识库检索的摘录回答",
            "avatar": "",
            "is_builtin": True,
            "tenant_id": 1,
            "created_by": "system",
            "creator_name": "system",
            "config": {
                "agent_mode": "quick-answer",
                "model_id": "local-summary",
                "kb_selection_mode": "all",
                "knowledge_bases": [],
                "system_prompt": "",
                "citation_enabled": True,
            },
            "created_at": _NOW,
            "updated_at": _NOW,
        },
        {
            "id": "builtin-smart-reasoning",
            "name": "智能推理",
            "description": "带工具确认的多步检索",
            "avatar": "",
            "is_builtin": True,
            "tenant_id": 1,
            "created_by": "system",
            "creator_name": "system",
            "config": {
                "agent_mode": "smart-reasoning",
                "model_id": "local-summary",
                "rerank_model_id": "local-rerank",
                "kb_selection_mode": "all",
                "knowledge_bases": [],
                "system_prompt": "",
                "allowed_tools": [
                    "search_knowledge",
                    "read_document",
                    "list_documents",
                    "ask_user",
                ],
                "citation_enabled": True,
            },
            "created_at": _NOW,
            "updated_at": _NOW,
        },
    ]


_CUSTOM_AGENTS: dict[str, dict[str, Any]] = {}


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
    files_root = data_dir / "weknora_files"

    def knowledge_qa(query: str, kb_ids: list[str], knowledge_ids: list[str] | None = None) -> dict[str, Any]:
        with session_factory() as session:
            store = LocalFileStore(files_root)
            kn = KnowledgeService(session, store)
            agent = AgentService(session, kn)
            kb_id = (kb_ids or [None])[0]
            if not kb_id:
                # 没有选库时用第一个知识库
                from weknora.services.knowledge_base import KnowledgeBaseService

                kbs = KnowledgeBaseService(session).ListKnowledgeBases()
                kb_id = kbs[0].id if kbs else ""
            if not kb_id:
                return {
                    "answer": "还没有知识库，请先创建并上传文档。",
                    "knowledge_references": [],
                }
            return agent.KnowledgeQA(query, kb_id, match_count=5)

    def stream_answer(session_id: str, body: ChatBody):
        query = (body.query or body.query_text or "").strip()
        req_id = new_id()
        assistant_id = new_id()
        event_id = f"ans-{uuid.uuid4().hex[:8]}"
        result = knowledge_qa(query, body.knowledge_base_ids, body.knowledge_ids)
        answer = result.get("answer") or ""
        refs = result.get("knowledge_references") or []

        # 落库消息，方便刷新后还能看到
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
            "knowledge_references": refs,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "is_completed": True,
        }
        _MESSAGES.setdefault(session_id, []).extend([user_msg, asst_msg])
        if session_id in _SESSIONS:
            _SESSIONS[session_id]["updated_at"] = datetime.now(timezone.utc).isoformat()
            if not _SESSIONS[session_id].get("title") or _SESSIONS[session_id]["title"] in ("", "新对话"):
                _SESSIONS[session_id]["title"] = (query[:40] or "新对话")

        def gen():
            yield _sse(
                {
                    "id": req_id,
                    "response_type": "agent_query",
                    "assistant_message_id": assistant_id,
                }
            )
            # 分小段推送，前端 answer 累加 content
            step = max(40, len(answer) // 8 or 1)
            for i in range(0, len(answer), step):
                chunk = answer[i : i + step]
                yield _sse(
                    {
                        "id": req_id,
                        "response_type": "answer",
                        "content": chunk,
                        "done": False,
                        "data": {"event_id": event_id},
                    }
                )
            yield _sse(
                {
                    "id": req_id,
                    "response_type": "answer",
                    "content": "",
                    "done": True,
                    "data": {
                        "event_id": event_id,
                        "knowledge_references": refs,
                    },
                }
            )
            yield _sse(
                {
                    "id": req_id,
                    "response_type": "complete",
                    "assistant_message_id": assistant_id,
                    "data": {
                        "knowledge_references": refs,
                        "final_content": answer,
                    },
                }
            )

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
        return stream_answer(session_id, body)

    @router.post("/agent-chat/{session_id}")
    async def agent_chat_sse(session_id: str, body: ChatBody):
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
        return stream_answer(session_id, body)

    # ---- agents（静态路径必须在 {agent_id} 之前）----
    @router.get("/agents")
    def list_agents():
        rows = _builtin_agents() + list(_CUSTOM_AGENTS.values())
        return _ok(rows, disabled_own_agent_ids=[])

    @router.get("/agents/placeholders")
    def agent_placeholders():
        return _ok({"placeholders": []})

    @router.get("/agents/type-presets")
    def agent_type_presets():
        return _ok(
            [
                {
                    "id": "general",
                    "i18n": {
                        "zh-CN": {"label": "通用", "description": "通用问答"},
                        "en-US": {"label": "General", "description": "General Q&A"},
                    },
                    "config": {"agent_mode": "quick-answer"},
                }
            ]
        )

    @router.get("/agents/tools")
    def agents_tools_catalog():
        # 必须在 /agents/{agent_id} 之前注册，否则 "tools" 会被当成 id。
        with session_factory() as session:
            store = LocalFileStore(files_root)
            agent = AgentService(session, KnowledgeService(session, store))
            tools = []
            for t in agent.ListTools():
                tools.append(
                    {
                        "name": t["name"],
                        "label": t.get("desc") or t["name"],
                        "description": t.get("desc") or "",
                        "group": t.get("group") or "rag",
                        "danger": t.get("kind") == "write",
                        "requirement": {},
                    }
                )
            defaults = list(agent.DefaultAllowedTools())
            return _ok(
                {
                    "tools": tools,
                    "default_tools": defaults,
                    "switch_managed_tools": [],
                }
            )

    @router.post("/agents")
    def create_agent(body: dict = Body(default_factory=dict)):
        aid = new_id()
        now = datetime.now(timezone.utc).isoformat()
        row = {
            "id": aid,
            "name": body.get("name") or "未命名智能体",
            "description": body.get("description") or "",
            "avatar": body.get("avatar") or "",
            "is_builtin": False,
            "tenant_id": 1,
            "created_by": "user-local-admin",
            "creator_name": "admin",
            "config": body.get("config")
            or {"agent_mode": "quick-answer", "knowledge_bases": []},
            "created_at": now,
            "updated_at": now,
        }
        _CUSTOM_AGENTS[aid] = row
        return _ok(row)

    @router.get("/agents/{agent_id}")
    def get_agent(agent_id: str):
        for a in _builtin_agents():
            if a["id"] == agent_id:
                return _ok(a)
        if agent_id in _CUSTOM_AGENTS:
            return _ok(_CUSTOM_AGENTS[agent_id])
        raise HTTPException(404, "agent not found")

    @router.put("/agents/{agent_id}")
    def update_agent(agent_id: str, body: dict = Body(default_factory=dict)):
        if agent_id.startswith("builtin-"):
            base = next(a for a in _builtin_agents() if a["id"] == agent_id)
            row = {**base, **{k: v for k, v in body.items() if k in ("name", "description", "avatar", "config")}}
            row["updated_at"] = datetime.now(timezone.utc).isoformat()
            return _ok(row)
        row = _CUSTOM_AGENTS.get(agent_id)
        if not row:
            raise HTTPException(404, "agent not found")
        for k in ("name", "description", "avatar", "config"):
            if k in body:
                row[k] = body[k]
        row["updated_at"] = datetime.now(timezone.utc).isoformat()
        return _ok(row)

    @router.delete("/agents/{agent_id}")
    def delete_agent(agent_id: str):
        if agent_id.startswith("builtin-"):
            raise HTTPException(400, "cannot delete builtin agent")
        _CUSTOM_AGENTS.pop(agent_id, None)
        return _ok({"id": agent_id})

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
        with session_factory() as session:
            store = LocalFileStore(files_root)
            kn = KnowledgeService(session, store)
            try:
                row = kn.GetKnowledge(knowledge_id)
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from exc
            path = Path(row.file_path) if row.file_path else None
            if path and path.exists():
                media = "text/plain; charset=utf-8"
                if row.file_type in ("pdf",):
                    media = "application/pdf"
                return FileResponse(path, media_type=media, filename=row.file_name or path.name)
            # 无文件时退回纯文本
            return StreamingResponse(
                iter([f"# {row.title}\n\n(no local file)".encode("utf-8")]),
                media_type="text/plain; charset=utf-8",
            )

    @router.get("/knowledge/{knowledge_id}/download")
    def download_knowledge(knowledge_id: str):
        return preview_knowledge(knowledge_id)

    @router.post("/knowledge/folder")
    def create_folder(body: dict = Body(default_factory=dict)):
        return _ok(
            {
                "path": body.get("path") or body.get("folder_path") or "/",
                "name": body.get("name") or "新建文件夹",
            }
        )

    @router.put("/knowledge/{knowledge_id}")
    def patch_knowledge(knowledge_id: str, body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            store = LocalFileStore(files_root)
            kn = KnowledgeService(session, store)
            try:
                row = kn.GetKnowledge(knowledge_id)
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from exc
            # 最小写回：描述 / 自定义元数据
            from weknora.store.db import WekKnowledge

            db_row = session.query(WekKnowledge).filter_by(id=knowledge_id).one()
            if "description" in body:
                db_row.description = body["description"] or ""
            if "custom_metadata" in body:
                db_row.custom_metadata = body["custom_metadata"] or {}
            session.commit()
            return _ok(kn.GetKnowledge(knowledge_id).to_dict())

    @router.post("/knowledge/{knowledge_id}/regenerate-summary")
    def regen_summary(knowledge_id: str):
        return _ok({"id": knowledge_id, "description": "（本地联调未接大模型，摘要暂不可用）"})

    @router.get("/knowledge/{knowledge_id}/spans")
    def knowledge_spans(knowledge_id: str):
        return _ok({"spans": [], "has_trace": False})

    @router.get("/mcp-services")
    def mcp_services():
        return _ok([])

    @router.get("/agents/{agent_id}/suggested-questions")
    def suggested_questions(agent_id: str):
        _ = agent_id
        return _ok({"questions": []})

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
