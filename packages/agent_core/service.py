from __future__ import annotations

from typing import Any, Callable

from sqlalchemy.orm import Session

from common.models import AuditEvent, _utcnow
from common.platform_models import AgentMessage, AgentSession, PendingAction
from knowledge.service import KnowledgeService
from rag.service import RagService
from retrieve.service import RetrieveService


class AgentCore:
    """工具注册 + 写操作确认门闩；会话式只读工具可直接跑。"""

    WRITE_ACTIONS = ("parse_index", "propose_chunk_edit", "chunk_rollback")

    def __init__(self, session: Session, knowledge: KnowledgeService | None = None):
        self.session = session
        self.knowledge = knowledge or KnowledgeService(session)
        self.retrieve = RetrieveService(session)
        self.rag = RagService(session)
        self._tools: dict[str, Callable[..., Any]] = {
            "kb_search": self._tool_search,
            "search": self._tool_search,
            "list_docs": self._tool_list_docs,
            "read_chunk": self._tool_read_chunk,
            "kb_quality_check": self._tool_kb_quality_check,
            "propose_parse": self._tool_propose_parse_meta,
            "propose_chunk_edit": self._tool_propose_chunk_edit_meta,
            "parse_index": self._tool_parse_index,
        }

    def list_tools(self) -> list[dict[str, str]]:
        return [
            {"name": "kb_search", "kind": "read", "desc": "混合检索知识片段"},
            {"name": "list_docs", "kind": "read", "desc": "列出知识库文档"},
            {"name": "read_chunk", "kind": "read", "desc": "读取片段全文"},
            {"name": "kb_quality_check", "kind": "read", "desc": "库内文档状态汇总"},
            {"name": "propose_parse", "kind": "write", "desc": "提出解析入库（须确认）"},
            {"name": "propose_chunk_edit", "kind": "write", "desc": "提出片段修改（须确认）"},
        ]

    def run_readonly(self, tool: str, **kwargs: Any) -> Any:
        if tool in ("propose_parse", "propose_chunk_edit", "parse_index"):
            raise ValueError("write tools must go through propose_action")
        if tool not in self._tools:
            raise ValueError(f"unknown tool: {tool}")
        return self._tools[tool](**kwargs)

    def propose_action(
        self, action_type: str, payload: dict, proposed_by: str
    ) -> PendingAction:
        # 兼容旧名 parse_index / propose_chunk_edit；新名 propose_parse
        if action_type == "propose_parse":
            action_type = "parse_index"
        if action_type not in self.WRITE_ACTIONS:
            raise ValueError(f"unsupported action: {action_type}")
        action = PendingAction(
            action_type=action_type,
            payload=payload,
            status="pending",
            proposed_by=proposed_by,
        )
        self.session.add(action)
        self.session.add(
            AuditEvent(
                actor=proposed_by,
                action="agent_propose",
                detail={"action_type": action_type, "payload": payload},
            )
        )
        self.session.flush()
        return action

    def confirm_action(self, action_id: int, confirmed_by: str) -> PendingAction:
        action = self.session.get(PendingAction, action_id)
        if action is None:
            raise ValueError("action not found")
        if action.status != "pending":
            raise ValueError(f"action already {action.status}")

        if action.action_type == "parse_index":
            doc_id = int(action.payload["document_id"])
            job = self.knowledge.process_document(doc_id, actor=confirmed_by)
            result = {
                "job_id": job.id,
                "status": job.status,
                "stage": getattr(job, "stage", ""),
                "message": job.message,
            }
        elif action.action_type == "propose_chunk_edit":
            chunk = self.knowledge.apply_chunk_edit(
                int(action.payload["chunk_id"]),
                action.payload["new_content"],
                editor=confirmed_by,
                note=action.payload.get("note", "agent confirmed"),
            )
            result = {"chunk_id": chunk.id, "version": chunk.version}
        elif action.action_type == "chunk_rollback":
            chunk = self.knowledge.rollback_chunk(
                int(action.payload["chunk_id"]),
                int(action.payload["to_version"]),
                editor=confirmed_by,
            )
            result = {"chunk_id": chunk.id, "version": chunk.version}
        else:
            raise ValueError("unknown action_type")

        action.status = "confirmed"
        action.confirmed_by = confirmed_by
        action.result = result
        action.resolved_at = _utcnow()
        self.session.add(
            AuditEvent(
                actor=confirmed_by,
                action="agent_confirm",
                detail={"action_id": action_id, "result": result},
            )
        )
        self.session.flush()
        return action

    def reject_action(self, action_id: int, rejected_by: str, note: str = "") -> PendingAction:
        action = self.session.get(PendingAction, action_id)
        if action is None:
            raise ValueError("action not found")
        action.status = "rejected"
        action.confirmed_by = rejected_by
        action.result = {"note": note}
        action.resolved_at = _utcnow()
        self.session.flush()
        return action

    def list_actions(self, status: str | None = "pending", limit: int = 50) -> list[PendingAction]:
        q = self.session.query(PendingAction)
        if status:
            q = q.filter_by(status=status)
        return list(q.order_by(PendingAction.id.desc()).limit(limit).all())

    def chat_turn(
        self,
        message: str,
        *,
        kb_id: int | None = None,
        session_id: int | None = None,
        actor: str = "user",
        mode: str = "agent",
    ) -> dict[str, Any]:
        """Agent 会话：先检索，再按意图提出写操作或返回答案。"""
        if session_id is None:
            sess = AgentSession(
                kb_id=kb_id, title=message[:40] or "Agent", mode=mode, created_by=actor
            )
            self.session.add(sess)
            self.session.flush()
            session_id = sess.id

        tool_trace: list[dict] = []
        pending_id = None
        lower = message.lower()

        # 写意图：解析入库
        if any(k in message for k in ("解析", "入库", "重新解析", "reparse")) and "document_id" in lower:
            # 期望 payload 里带 id；简化：从消息提取数字
            import re

            m = re.search(r"document_id\s*[=:：]?\s*(\d+)", message, re.I)
            if m:
                action = self.propose_action(
                    "parse_index", {"document_id": int(m.group(1))}, proposed_by=actor
                )
                pending_id = action.id
                reply = f"已提出解析动作 #{action.id}，等待定稿人确认后才会真正入库。"
                tool_trace.append({"tool": "propose_parse", "action_id": action.id})
            else:
                docs = self._tool_list_docs(kb_id) if kb_id else []
                reply = "请说明 document_id=数字。当前文档：" + str(
                    [{"id": d["id"], "title": d["title"], "status": d["status"]} for d in docs[:10]]
                )
                tool_trace.append({"tool": "list_docs", "count": len(docs)})
        else:
            hits = self._tool_search(message, kb_id=kb_id, limit=5)
            tool_trace.append({"tool": "kb_search", "hits": len(hits)})
            rag = self.rag.answer(
                message, kb_id=kb_id, limit=5, session_id=session_id, actor=actor
            )
            # rag.answer 已写消息；我们再补一条 tool 摘要
            reply = rag["answer"]
            if mode == "agent":
                reply = "【Agent】已调用 kb_search。\n\n" + reply
            self.session.add(
                AgentMessage(
                    session_id=session_id,
                    role="tool",
                    content="kb_search",
                    tool_calls=tool_trace,
                    citations=rag.get("citations") or [],
                )
            )
            self.session.flush()
            return {
                "session_id": session_id,
                "reply": reply,
                "citations": rag.get("citations") or [],
                "tool_calls": tool_trace,
                "pending_action_id": pending_id,
            }

        self.session.add(AgentMessage(session_id=session_id, role="user", content=message))
        self.session.add(
            AgentMessage(
                session_id=session_id,
                role="assistant",
                content=reply,
                tool_calls=tool_trace,
            )
        )
        self.session.flush()
        return {
            "session_id": session_id,
            "reply": reply,
            "citations": [],
            "tool_calls": tool_trace,
            "pending_action_id": pending_id,
        }

    def _tool_search(self, query: str, kb_id: int | None = None, limit: int = 5) -> list[dict]:
        return self.retrieve.search(query, kb_id=kb_id, limit=limit)

    def _tool_list_docs(self, kb_id: int | None = None) -> list[dict]:
        if kb_id is None:
            return []
        docs = self.knowledge.list_documents(kb_id)
        return [
            {
                "id": d.id,
                "title": d.title,
                "filename": d.filename,
                "status": d.status,
                "error_message": d.error_message,
            }
            for d in docs
        ]

    def _tool_read_chunk(self, chunk_id: int) -> dict:
        ch = self.knowledge.get_chunk(chunk_id)
        return {
            "id": ch.id,
            "document_id": ch.document_id,
            "version": ch.version,
            "content": ch.content,
            "offsets": [ch.start_offset, ch.end_offset],
        }

    def _tool_parse_index(self, document_id: int, actor: str = "system") -> dict:
        job = self.knowledge.process_document(document_id, actor=actor)
        return {"job_id": job.id, "status": job.status}

    def _tool_propose_parse_meta(self, **kwargs: Any) -> dict:
        raise RuntimeError("use propose_action")

    def _tool_propose_chunk_edit_meta(self, **kwargs: Any) -> dict:
        raise RuntimeError("use propose_action")

    def _tool_kb_quality_check(self, kb_id: int) -> dict:
        from common.platform_models import KbDocument

        docs = list(self.session.query(KbDocument).filter_by(kb_id=kb_id).all())
        failed = [d.id for d in docs if d.status == "failed"]
        pending = [d.id for d in docs if d.status in ("uploaded", "parsing", "indexing")]
        indexed = [d.id for d in docs if d.status == "indexed"]
        return {
            "kb_id": kb_id,
            "total": len(docs),
            "indexed": indexed,
            "failed": failed,
            "pending": pending,
            "ok": not failed and not pending,
        }
