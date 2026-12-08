from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from common.models import _utcnow
from ragbase.services.chunk import ChunkService
from ragbase.services.knowledge import KnowledgeService
from ragbase.services.retriever import HybridSearchService
from ragbase.services.util import new_id
from ragbase.store.db import RagbaseAuditLog, RagbasePendingAction
from ragbase.types.models import SearchParams

# 对齐 Ragbase internal/agent/tools/definitions.go 默认 AllowedTools
from ragbase.agent.types import DEFAULT_ALLOWED_TOOLS as _DEFAULT_ALLOWED_TOOLS

DEFAULT_ALLOWED_TOOLS = _DEFAULT_ALLOWED_TOOLS

# 历史别名（Ragbase 已退役但仍兼容）
TOOL_ALIASES = {
    "knowledge_search": "search_knowledge",
    "list_knowledge": "list_documents",
    "list_knowledge_chunks": "read_document",
    "get_document_info": "read_document",
}


class AgentService:
    """对齐 Ragbase Agent 工具契约 + HITL 写操作确认。"""

    WRITE_TOOLS = {"propose_reparse", "propose_chunk_edit"}

    def __init__(self, session: Session, knowledge: KnowledgeService | None = None):
        self.session = session
        self.knowledge = knowledge or KnowledgeService(session)
        self.retrieve = HybridSearchService(session)
        self.chunks = ChunkService(session)

    def ListTools(self) -> list[dict[str, str]]:
        """对齐 GET /agents/tools 目录形态（Scope A 子集）。"""
        return [
            {
                "name": "search_knowledge",
                "kind": "read",
                "group": "rag",
                "desc": "hybrid search over knowledge bases",
            },
            {
                "name": "read_document",
                "kind": "read",
                "group": "rag",
                "desc": "read knowledge document or its chunks",
            },
            {
                "name": "list_documents",
                "kind": "read",
                "group": "rag",
                "desc": "list documents in a knowledge base",
            },
            {
                "name": "ask_user",
                "kind": "read",
                "group": "base",
                "desc": "ask the human for clarification (HITL)",
            },
            {
                "name": "propose_reparse",
                "kind": "write",
                "group": "hitl",
                "desc": "propose reparse; requires confirm",
            },
            {
                "name": "propose_chunk_edit",
                "kind": "write",
                "group": "hitl",
                "desc": "propose chunk edit; requires confirm",
            },
        ]

    def DefaultAllowedTools(self) -> list[str]:
        return list(DEFAULT_ALLOWED_TOOLS)

    def RunReadOnly(self, tool: str, **kwargs: Any) -> Any:
        tool = TOOL_ALIASES.get(tool, tool)
        if tool in self.WRITE_TOOLS:
            raise ValueError("write tools must go through Propose")
        if tool == "search_knowledge":
            kb_id = kwargs.get("knowledge_base_id") or (kwargs.get("knowledge_base_ids") or [None])[0]
            if not kb_id:
                raise ValueError("knowledge_base_id required")
            params = SearchParams(
                query_text=kwargs.get("query_text") or kwargs.get("query") or "",
                match_count=int(kwargs.get("match_count") or 5),
                knowledge_ids=list(kwargs.get("knowledge_ids") or []),
            )
            return [r.to_dict() for r in self.retrieve.HybridSearch(kb_id, params)]
        if tool == "list_documents":
            return [k.to_dict() for k in self.knowledge.ListKnowledge(kwargs["knowledge_base_id"])]
        if tool == "read_document":
            kid = kwargs.get("knowledge_id")
            if not kid:
                raise ValueError("knowledge_id required")
            kn = self.knowledge.GetKnowledge(kid)
            chunks = self.chunks.ListKnowledgeChunks(kid)
            return {
                "knowledge": kn.to_dict(),
                "chunks": [c.to_dict() for c in chunks[: int(kwargs.get("limit") or 50)]],
            }
        if tool == "ask_user":
            return {
                "type": "ask_user",
                "question": kwargs.get("question") or kwargs.get("prompt") or "",
                "status": "waiting_human",
            }
        raise ValueError(f"unknown tool: {tool}")

    def Propose(self, action_type: str, payload: dict, proposed_by: str) -> dict:
        if action_type == "reparse":
            action_type = "propose_reparse"
        elif action_type == "chunk_edit":
            action_type = "propose_chunk_edit"
        if action_type not in self.WRITE_TOOLS:
            raise ValueError(f"unsupported action: {action_type}")
        row = RagbasePendingAction(
            id=new_id(),
            action_type=action_type,
            payload=payload,
            status="pending",
            proposed_by=proposed_by,
        )
        self.session.add(row)
        self.session.add(
            RagbaseAuditLog(
                actor=proposed_by,
                action="agent_propose",
                detail={"action_type": action_type, "payload": payload, "id": row.id},
            )
        )
        self.session.flush()
        return {"id": row.id, "status": row.status, "action_type": row.action_type}

    def Confirm(self, action_id: str, confirmed_by: str) -> dict:
        row = self.session.get(RagbasePendingAction, action_id)
        if row is None:
            raise ValueError("action not found")
        if row.status != "pending":
            raise ValueError(f"action already {row.status}")
        if row.action_type == "propose_reparse":
            kn = self.knowledge.ReparseKnowledge(row.payload["knowledge_id"])
            result: dict[str, Any] = {"knowledge_id": kn.id, "parse_status": kn.parse_status}
        elif row.action_type == "propose_chunk_edit":
            ch = self.chunks.UpdateChunk(
                row.payload["chunk_id"],
                row.payload["content"],
                editor_id=confirmed_by,
            )
            result = {"chunk_id": ch.id, "content_revision": ch.content_revision}
        else:
            raise ValueError("unknown action_type")
        row.status = "confirmed"
        row.confirmed_by = confirmed_by
        row.result = result
        row.resolved_at = _utcnow()
        self.session.add(
            RagbaseAuditLog(
                actor=confirmed_by,
                action="agent_confirm",
                detail={"action_id": action_id, "result": result},
            )
        )
        self.session.flush()
        return {"id": row.id, "status": row.status, "result": result}

    def Reject(self, action_id: str, rejected_by: str, note: str = "") -> dict:
        row = self.session.get(RagbasePendingAction, action_id)
        if row is None:
            raise ValueError("action not found")
        row.status = "rejected"
        row.confirmed_by = rejected_by
        row.result = {"note": note}
        row.resolved_at = _utcnow()
        self.session.flush()
        return {"id": row.id, "status": row.status}

    def ListActions(self, status: str | None = "pending") -> list[dict]:
        q = self.session.query(RagbasePendingAction)
        if status:
            q = q.filter_by(status=status)
        return [
            {
                "id": a.id,
                "action_type": a.action_type,
                "payload": a.payload,
                "status": a.status,
                "proposed_by": a.proposed_by,
                "confirmed_by": a.confirmed_by,
                "result": a.result,
                "created_at": a.created_at.isoformat() if a.created_at else None,
            }
            for a in q.order_by(RagbasePendingAction.created_at.desc()).all()
        ]

    def KnowledgeQA(
        self,
        query_text: str,
        knowledge_base_id: str,
        *,
        match_count: int = 5,
    ) -> dict[str, Any]:
        """对齐 knowledge-chat / knowledge-search 的检索+摘录闭环（无模型时 extractive）。"""
        hits = self.RunReadOnly(
            "search_knowledge",
            knowledge_base_id=knowledge_base_id,
            query_text=query_text,
            match_count=match_count,
        )
        if not hits:
            answer = f"未检索到与「{query_text}」相关的内容。"
        else:
            lines = [f"根据知识库检索，与「{query_text}」相关的依据：", ""]
            for i, h in enumerate(hits, 1):
                title = h.get("knowledge_title") or h.get("knowledge_filename") or "文档"
                lines.append(f"{i}. 〔{title}〕 chunk={h['id'][:8]}…: {h['content'][:220]}")
            lines.append("")
            lines.append("（无大模型时降级为摘录；引用请核对原文。）")
            answer = "\n".join(lines)
        return {
            "query_text": query_text,
            "knowledge_base_id": knowledge_base_id,
            "answer": answer,
            "mode": "extractive",
            "knowledge_references": hits,
            "pipeline": ["chunk_search", "chunk_merge", "into_chat_message"],
        }
