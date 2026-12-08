"""核心可执行工具：检索 / 读文档 / 列文档 / 搜对话 / 问用户。"""

from __future__ import annotations

import json
from typing import Any

from ragbase.services.util import new_id
from ragbase.types.models import SearchParams


class ThinkingTool:
    name = "thinking"
    description = "记录思考步骤"
    parameters = {
        "type": "object",
        "properties": {
            "thought": {"type": "string"},
            "next_thought_needed": {"type": "boolean"},
            "thought_number": {"type": "integer"},
            "total_thoughts": {"type": "integer"},
        },
        "required": ["thought", "next_thought_needed", "thought_number", "total_thoughts"],
    }
    read_only = True

    def execute(self, params: dict[str, Any], context: dict[str, Any] | None = None) -> Any:
        return {
            "success": True,
            "output": json.dumps(
                {"recorded": True, "thought_number": params.get("thought_number")},
                ensure_ascii=False,
            ),
        }


class TodoWriteTool:
    name = "todo_write"
    description = "创建/更新任务计划"
    parameters = {
        "type": "object",
        "properties": {
            "task": {"type": "string"},
            "steps": {"type": "array"},
        },
        "required": ["steps"],
    }
    read_only = True

    def execute(self, params: dict[str, Any], context: dict[str, Any] | None = None) -> Any:
        return {
            "success": True,
            "output": json.dumps({"display_type": "plan", "steps": params.get("steps") or []}, ensure_ascii=False),
        }


class SearchKnowledgeTool:
    name = "search_knowledge"
    description = "语义、关键词或混合检索知识库分块"
    parameters = {
        "type": "object",
        "properties": {
            "query": {"type": "string"},
            "mode": {"type": "string", "enum": ["hybrid", "semantic", "keyword"]},
            "knowledge_base_ids": {"type": "array", "items": {"type": "string"}},
            "limit": {"type": "integer"},
        },
        "required": ["query"],
    }
    read_only = True

    def __init__(self, session, knowledge_base_ids: list[str] | None = None):
        self.session = session
        self.knowledge_base_ids = list(knowledge_base_ids or [])

    def execute(self, params: dict[str, Any], context: dict[str, Any] | None = None) -> Any:
        from ragbase.services.retriever import HybridSearchService

        if self.session is None:
            return {"success": False, "error": "no session", "output": "no database session"}
        query = str(params.get("query") or "").strip()
        if not query:
            return {"success": False, "error": "query required", "output": "query required"}
        kb_ids = list(params.get("knowledge_base_ids") or []) or list(self.knowledge_base_ids)
        ctx = context or {}
        if not kb_ids:
            kb_ids = list(ctx.get("knowledge_base_ids") or [])
        if not kb_ids:
            # 取第一个知识库兜底
            from ragbase.services.knowledge_base import KnowledgeBaseService

            kbs = KnowledgeBaseService(self.session).ListKnowledgeBases()
            if kbs:
                kb_ids = [kbs[0].id]
        if not kb_ids:
            return {
                "success": True,
                "output": json.dumps({"results": [], "note": "no knowledge base"}, ensure_ascii=False),
            }
        limit = int(params.get("limit") or 10)
        retrieve = HybridSearchService(self.session)
        all_hits = []
        for kb_id in kb_ids[:10]:
            params_obj = SearchParams(query_text=query, match_count=limit)
            hits = retrieve.HybridSearch(kb_id, params_obj)
            for h in hits:
                d = h.to_dict() if hasattr(h, "to_dict") else dict(h)
                d["knowledge_base_id"] = kb_id
                all_hits.append(d)
        return {
            "success": True,
            "output": json.dumps(
                {
                    "results": all_hits[:limit],
                    "count": len(all_hits[:limit]),
                    "query": query,
                    "mode": params.get("mode") or "hybrid",
                },
                ensure_ascii=False,
                default=str,
            ),
        }


class ReadDocumentTool:
    name = "read_document"
    description = "读取文档元数据与分块"
    parameters = {
        "type": "object",
        "properties": {
            "id": {"type": "string"},
            "knowledge_id": {"type": "string"},
            "offset": {"type": "integer"},
            "limit": {"type": "integer"},
            "query": {"type": "string"},
        },
        "required": ["id"],
    }
    read_only = True

    def __init__(self, session):
        self.session = session

    def execute(self, params: dict[str, Any], context: dict[str, Any] | None = None) -> Any:
        from ragbase.services.chunk import ChunkService
        from ragbase.services.knowledge import KnowledgeService
        from ragbase.store.db import RagbaseChunk, RagbaseKnowledge

        if self.session is None:
            return {"success": False, "error": "no session", "output": "no database session"}
        kid = str(params.get("knowledge_id") or params.get("id") or "").strip()
        # 兼容短句柄：若找不到再当 knowledge_id
        kn = self.session.get(RagbaseKnowledge, kid)
        if kn is None:
            # 可能是 chunk id
            ch = self.session.get(RagbaseChunk, kid)
            if ch is not None:
                kid = ch.knowledge_id
                kn = self.session.get(RagbaseKnowledge, kid)
        if kn is None:
            return {"success": False, "error": "document not found", "output": f"document not found: {kid}"}
        chunks = ChunkService(self.session).ListKnowledgeChunks(kid)
        offset = int(params.get("offset") or 0)
        limit = min(int(params.get("limit") or 20), 100)
        q = str(params.get("query") or "").strip().lower()
        rows = []
        for c in chunks:
            content = getattr(c, "content", "") or ""
            if q and q not in content.lower():
                continue
            rows.append(c.to_dict() if hasattr(c, "to_dict") else {"id": c.id, "content": content})
        page = rows[offset : offset + limit]
        meta = {
            "id": kn.id,
            "title": getattr(kn, "title", "") or getattr(kn, "file_name", ""),
            "file_type": getattr(kn, "file_type", ""),
            "parse_status": getattr(kn, "parse_status", ""),
            "chunk_count": len(chunks),
        }
        return {
            "success": True,
            "output": json.dumps(
                {
                    "document": meta,
                    "chunks": page,
                    "offset": offset,
                    "next_offset": offset + limit if offset + limit < len(rows) else None,
                },
                ensure_ascii=False,
                default=str,
            ),
        }


class ListDocumentsTool:
    name = "list_documents"
    description = "分页列出知识库文档"
    parameters = {
        "type": "object",
        "properties": {
            "knowledge_base_id": {"type": "string"},
            "keyword": {"type": "string"},
            "page": {"type": "integer"},
            "page_size": {"type": "integer"},
        },
        "required": ["knowledge_base_id"],
    }
    read_only = True

    def __init__(self, session):
        self.session = session

    def execute(self, params: dict[str, Any], context: dict[str, Any] | None = None) -> Any:
        from ragbase.services.knowledge import KnowledgeService

        if self.session is None:
            return {"success": False, "error": "no session", "output": "no database session"}
        kb_id = str(params.get("knowledge_base_id") or "").strip()
        if not kb_id:
            return {"success": False, "error": "knowledge_base_id required", "output": "knowledge_base_id required"}
        docs = KnowledgeService(self.session).ListKnowledge(kb_id)
        keyword = str(params.get("keyword") or "").strip().lower()
        if keyword:
            docs = [
                d
                for d in docs
                if keyword in (getattr(d, "title", "") or "").lower()
                or keyword in (getattr(d, "file_name", "") or "").lower()
            ]
        page = max(1, int(params.get("page") or 1))
        page_size = min(100, max(1, int(params.get("page_size") or 20)))
        start = (page - 1) * page_size
        slice_docs = docs[start : start + page_size]
        items = []
        for d in slice_docs:
            items.append(
                {
                    "id": d.id,
                    "title": getattr(d, "title", "") or getattr(d, "file_name", ""),
                    "file_name": getattr(d, "file_name", ""),
                    "file_type": getattr(d, "file_type", ""),
                }
            )
        return {
            "success": True,
            "output": json.dumps(
                {
                    "documents": items,
                    "page": page,
                    "page_size": page_size,
                    "total_docs": len(docs),
                    "next_page": page + 1 if start + page_size < len(docs) else None,
                },
                ensure_ascii=False,
            ),
        }


class SearchConversationsTool:
    name = "search_conversations"
    description = "检索当前用户历史对话"
    parameters = {
        "type": "object",
        "properties": {
            "query": {"type": "string"},
            "limit": {"type": "integer"},
        },
        "required": ["query"],
    }
    read_only = True

    def __init__(self, message_store: Any | None = None):
        self.message_store = message_store

    def execute(self, params: dict[str, Any], context: dict[str, Any] | None = None) -> Any:
        query = str(params.get("query") or "").strip().lower()
        limit = min(8, max(1, int(params.get("limit") or 5)))
        store = self.message_store
        if store is None:
            return {
                "success": True,
                "output": json.dumps(
                    {
                        "results": [],
                        "note": "no message store; conversation search unavailable",
                    },
                    ensure_ascii=False,
                ),
            }
        hits = []
        # message_store: dict[session_id, list[msg]] 或提供 search(query)
        if hasattr(store, "search"):
            hits = list(store.search(query, limit=limit) or [])
        elif isinstance(store, dict):
            for sid, msgs in store.items():
                for m in msgs or []:
                    content = str(m.get("content") or "")
                    if query and query not in content.lower():
                        continue
                    hits.append(
                        {
                            "session_id": sid,
                            "role": m.get("role"),
                            "content": content[:400],
                            "created_at": m.get("created_at"),
                        }
                    )
                    if len(hits) >= limit:
                        break
                if len(hits) >= limit:
                    break
        return {
            "success": True,
            "output": json.dumps({"results": hits[:limit], "count": len(hits[:limit])}, ensure_ascii=False),
        }


class AskUserTool:
    name = "ask_user"
    description = "向用户提问并等待回答"
    parameters = {
        "type": "object",
        "properties": {
            "question": {"type": "string"},
            "prompt": {"type": "string"},
            "options": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["question"],
    }
    read_only = False

    def __init__(self, prompt_store: Any | None = None, access_level: str = "auto_write"):
        self.prompt_store = prompt_store
        self.access_level = access_level

    def execute(self, params: dict[str, Any], context: dict[str, Any] | None = None) -> Any:
        question = str(params.get("question") or params.get("prompt") or "").strip()
        pending_id = new_id()
        tool_call_id = (context or {}).get("tool_call_id") or new_id()
        payload = {
            "pending_id": pending_id,
            "kind": "ask_user",
            "question": question,
            "options": params.get("options") or [],
            "tool_call_id": tool_call_id,
            "tool_name": "ask_user",
            "status": "pending",
        }
        if self.prompt_store is not None and hasattr(self.prompt_store, "create"):
            self.prompt_store.create(payload)
        elif isinstance(self.prompt_store, dict):
            self.prompt_store[pending_id] = payload
        return {
            "success": True,
            "pending": True,
            "pending_id": pending_id,
            "kind": "ask_user",
            "output": json.dumps({"waiting": True, "question": question}, ensure_ascii=False),
            "agent_prompt_required": {
                "type": "agent_prompt_required",
                "pending_id": pending_id,
                "kind": "ask_user",
                "question": question,
                "tool_call_id": tool_call_id,
                "tool_name": "ask_user",
            },
        }


# 写操作在 confirm 权限下需要挂起
WRITE_TOOL_NAMES = {"propose_reparse", "propose_chunk_edit", "wiki_write_page", "wiki_replace_text", "wiki_rename_page", "wiki_delete_page", "wiki_update_issue"}
