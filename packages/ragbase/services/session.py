"""会话与消息持久化（对齐 Go session service + fork/rewind 消息面）。"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from sqlalchemy.orm import Session

from common.models import _utcnow
from ragbase.services.util import new_id
from ragbase.store.db import RagbaseMessage, RagbaseSession


class SessionService:
    def __init__(self, session: Session, *, tenant_id: int = 1, user_id: str = "user-local-admin"):
        self.session = session
        self.tenant_id = tenant_id
        self.user_id = user_id

    def Create(
        self,
        *,
        title: str = "",
        description: str = "",
        kind: str = "",
        source: str = "web",
        project_dir: str = "",
        agent_id: str = "",
    ) -> dict[str, Any]:
        now = _utcnow()
        row = RagbaseSession(
            id=new_id(),
            tenant_id=self.tenant_id,
            user_id=self.user_id,
            title=title or "新对话",
            description=description or "",
            kind=kind or "",
            source=source or "web",
            project_dir=project_dir or "",
            agent_id=agent_id or "",
            created_at=now,
            updated_at=now,
        )
        self.session.add(row)
        self.session.flush()
        return self._session_dict(row)

    def Get(self, session_id: str) -> dict[str, Any] | None:
        row = self._get_row(session_id)
        return self._session_dict(row) if row else None

    def List(
        self,
        *,
        page: int = 1,
        page_size: int = 20,
        source: str | None = None,
        kind: str | None = None,
        admin_channel_view: bool = False,
    ) -> dict[str, Any]:
        page = max(1, int(page or 1))
        page_size = max(1, min(int(page_size or 20), 100))
        q = self.session.query(RagbaseSession).filter(RagbaseSession.deleted_at.is_(None))
        q = q.filter(RagbaseSession.tenant_id == self.tenant_id)
        if kind is not None and kind != "":
            q = q.filter(RagbaseSession.kind == kind)
        else:
            # 普通列表不展示自动化会话（对齐 Go SessionKindAutomation）
            from sqlalchemy import or_

            q = q.filter(or_(RagbaseSession.kind.is_(None), RagbaseSession.kind == "", RagbaseSession.kind != "automation"))
        src = (source or "").strip().lower()
        if src in {"api", "im", "embed"}:
            if not admin_channel_view:
                raise PermissionError("channel session view requires admin")
            q = q.filter(RagbaseSession.source == src)
        else:
            # 默认只看自己的 web/空 source
            q = q.filter(RagbaseSession.user_id == self.user_id)
            if src in {"", "web"}:
                q = q.filter((RagbaseSession.source == "web") | (RagbaseSession.source == "") | (RagbaseSession.source.is_(None)))
        total = q.count()
        rows = (
            q.order_by(RagbaseSession.is_pinned.desc(), RagbaseSession.updated_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
            .all()
        )
        return {"items": [self._session_dict(r) for r in rows], "total": total}

    def Update(self, session_id: str, *, title: str | None = None, description: str | None = None) -> dict[str, Any]:
        row = self._require(session_id)
        if title is not None:
            row.title = title
        if description is not None:
            row.description = description
        row.updated_at = _utcnow()
        self.session.flush()
        return self._session_dict(row)

    def Delete(self, session_id: str) -> None:
        row = self._get_row(session_id)
        if row is None:
            return
        row.deleted_at = _utcnow()
        self.session.query(RagbaseMessage).filter_by(session_id=session_id).delete(synchronize_session=False)
        self.session.flush()

    def DeleteBatch(self, ids: list[str] | None = None, *, delete_all: bool = False) -> int:
        q = self.session.query(RagbaseSession).filter(RagbaseSession.deleted_at.is_(None))
        q = q.filter(RagbaseSession.tenant_id == self.tenant_id, RagbaseSession.user_id == self.user_id)
        if not delete_all:
            if not ids:
                return 0
            q = q.filter(RagbaseSession.id.in_(list(ids)))
        rows = q.all()
        n = 0
        for row in rows:
            self.Delete(row.id)
            n += 1
        return n

    def SetPinned(self, session_id: str, pinned: bool) -> dict[str, Any]:
        row = self._require(session_id)
        row.is_pinned = bool(pinned)
        row.updated_at = _utcnow()
        self.session.flush()
        return self._session_dict(row)

    def TouchTitle(self, session_id: str, title: str) -> None:
        row = self._get_row(session_id)
        if row is None:
            return
        if not row.title or row.title in {"", "新对话"}:
            row.title = (title or "新对话")[:40]
        row.updated_at = _utcnow()
        self.session.flush()

    def Ensure(self, session_id: str, *, source: str = "web", kind: str = "") -> dict[str, Any]:
        row = self._get_row(session_id)
        if row:
            return self._session_dict(row)
        now = _utcnow()
        row = RagbaseSession(
            id=session_id,
            tenant_id=self.tenant_id,
            user_id=self.user_id,
            title="新对话",
            kind=kind or "",
            source=source or "web",
            created_at=now,
            updated_at=now,
        )
        self.session.add(row)
        self.session.flush()
        return self._session_dict(row)

    def AppendMessage(self, session_id: str, message: dict[str, Any]) -> dict[str, Any]:
        self.Ensure(session_id)
        now = _utcnow()
        mid = message.get("id") or new_id()
        row = RagbaseMessage(
            id=mid,
            session_id=session_id,
            tenant_id=self.tenant_id,
            role=message.get("role") or "user",
            content=message.get("content") or "",
            request_id=message.get("request_id") or "",
            is_completed=bool(message.get("is_completed", True)),
            run_state=message.get("run_state") or "",
            mentioned_items=list(message.get("mentioned_items") or []),
            knowledge_references=list(message.get("knowledge_references") or []),
            agent_steps=list(message.get("agent_steps") or []),
            attachment_ids=list(message.get("attachment_ids") or []),
            meta=dict(message.get("meta") or {}),
            created_at=now,
            updated_at=now,
        )
        self.session.add(row)
        sess = self._get_row(session_id)
        if sess:
            sess.updated_at = now
        self.session.flush()
        return self._message_dict(row)

    def UpdateMessage(self, message_id: str, **fields: Any) -> None:
        row = self.session.get(RagbaseMessage, message_id)
        if row is None:
            return
        for k, v in fields.items():
            if hasattr(row, k):
                setattr(row, k, v)
        row.updated_at = _utcnow()
        self.session.flush()

    def ListMessages(
        self,
        session_id: str,
        *,
        limit: int = 50,
        before_time: str | None = None,
    ) -> list[dict[str, Any]]:
        q = (
            self.session.query(RagbaseMessage)
            .filter_by(session_id=session_id)
            .order_by(RagbaseMessage.created_at.asc())
        )
        rows = q.all()
        if before_time:
            rows = [r for r in rows if (r.created_at.isoformat() if r.created_at else "") < before_time]
        limit = max(1, min(int(limit or 50), 200))
        rows = rows[-limit:]
        return [self._message_dict(r) for r in rows]

    def ClearMessages(self, session_id: str) -> None:
        self.session.query(RagbaseMessage).filter_by(session_id=session_id).delete(synchronize_session=False)
        row = self._get_row(session_id)
        if row:
            row.updated_at = _utcnow()
        self.session.flush()

    def Fork(self, session_id: str, message_id: str, *, title: str | None = None) -> dict[str, Any]:
        src = self._require(session_id)
        msgs = (
            self.session.query(RagbaseMessage)
            .filter_by(session_id=session_id)
            .order_by(RagbaseMessage.created_at.asc())
            .all()
        )
        idx = next((i for i, m in enumerate(msgs) if m.id == message_id), -1)
        if idx < 0:
            raise ValueError("fork message not found")
        point = msgs[idx]
        if point.role not in {"user", "assistant"}:
            raise ValueError("fork point must be a user or assistant message")
        # 用户消息：复制该问题之前；助手消息：复制到该回答为止
        if point.role == "user":
            keep = msgs[:idx]
            draft_query = point.content
        else:
            keep = msgs[: idx + 1]
            draft_query = ""
        new_title = title or f"{src.title or '新对话'}（分支）"
        now = _utcnow()
        new_sess = RagbaseSession(
            id=new_id(),
            tenant_id=src.tenant_id,
            user_id=src.user_id,
            title=new_title[:256],
            description=src.description or "",
            kind=src.kind or "",
            source=src.source or "web",
            project_dir=src.project_dir or "",
            parent_session_id=src.id,
            fork_message_id=message_id,
            is_fork=True,
            agent_id=src.agent_id or "",
            reasoning_effort=src.reasoning_effort or "",
            meta={"fork_degraded": True, "fork_reason": "NO_CHECKPOINT"},
            created_at=now,
            updated_at=now,
        )
        self.session.add(new_sess)
        self.session.flush()
        id_map: dict[str, str] = {}
        for m in keep:
            nid = new_id()
            id_map[m.id] = nid
            self.session.add(
                RagbaseMessage(
                    id=nid,
                    session_id=new_sess.id,
                    tenant_id=m.tenant_id,
                    role=m.role,
                    content=m.content,
                    request_id=m.request_id,
                    is_completed=m.is_completed,
                    run_state="",
                    mentioned_items=deepcopy(m.mentioned_items or []),
                    knowledge_references=deepcopy(m.knowledge_references or []),
                    agent_steps=deepcopy(m.agent_steps or []),
                    attachment_ids=list(m.attachment_ids or []),
                    meta=deepcopy(m.meta or {}),
                    created_at=m.created_at or now,
                    updated_at=now,
                )
            )
        self.session.flush()
        return {
            "session_id": new_sess.id,
            "session": self._session_dict(new_sess),
            "degraded": True,
            "reason": "NO_CHECKPOINT",
            "draft_query": draft_query,
            "message_id_map": id_map,
        }

    def Rewind(self, session_id: str, message_id: str) -> dict[str, Any]:
        self._require(session_id)
        msgs = (
            self.session.query(RagbaseMessage)
            .filter_by(session_id=session_id)
            .order_by(RagbaseMessage.created_at.asc())
            .all()
        )
        idx = next((i for i, m in enumerate(msgs) if m.id == message_id), -1)
        if idx < 0:
            raise ValueError("rewind message not found")
        point = msgs[idx]
        draft_query = ""
        # 用户消息：该问题本身也删掉并填回输入框；助手：保留到该回答
        if point.role == "user":
            draft_query = point.content
            drop = msgs[idx:]
        else:
            drop = msgs[idx + 1 :]
        dropped_ids = [m.id for m in drop]
        for m in drop:
            self.session.delete(m)
        row = self._get_row(session_id)
        if row:
            row.updated_at = _utcnow()
        self.session.flush()
        return {
            "session_id": session_id,
            "deleted_message_ids": dropped_ids,
            "draft_query": draft_query,
        }

    def HasActiveTurn(self, session_id: str) -> bool:
        return self.SessionHasIncompleteAssistant(session_id)

    def SessionHasIncompleteAssistant(self, session_id: str) -> bool:
        """对照 messageRepository.SessionHasIncompleteAssistant。"""
        row = (
            self.session.query(RagbaseMessage)
            .filter_by(session_id=session_id, role="assistant", is_completed=False)
            .first()
        )
        return row is not None

    def UpdateMessageImages(
        self,
        session_id: str,
        message_id: str,
        images: list[dict[str, Any]],
    ) -> None:
        """对照 messageService.UpdateMessageImages：只更新 meta.images。"""
        row = self.session.get(RagbaseMessage, message_id)
        if row is None or row.session_id != session_id:
            return
        meta = dict(row.meta or {})
        meta["images"] = list(images or [])
        row.meta = meta
        row.updated_at = _utcnow()
        self.session.flush()

    def UpdateMessageRenderedContent(
        self,
        session_id: str,
        message_id: str,
        rendered_content: str,
    ) -> None:
        """对照 messageService.UpdateMessageRenderedContent。"""
        row = self.session.get(RagbaseMessage, message_id)
        if row is None or row.session_id != session_id:
            return
        row.rendered_content = rendered_content or ""
        row.updated_at = _utcnow()
        self.session.flush()

    def GetMessage(self, session_id: str, message_id: str) -> dict[str, Any] | None:
        row = self.session.get(RagbaseMessage, message_id)
        if row is None or row.session_id != session_id:
            return None
        return self._message_dict(row)

    def _get_row(self, session_id: str) -> RagbaseSession | None:
        return (
            self.session.query(RagbaseSession)
            .filter_by(id=session_id)
            .filter(RagbaseSession.deleted_at.is_(None))
            .first()
        )

    def _require(self, session_id: str) -> RagbaseSession:
        row = self._get_row(session_id)
        if row is None:
            raise ValueError("session not found")
        return row

    def _session_dict(self, row: RagbaseSession) -> dict[str, Any]:
        return {
            "id": row.id,
            "tenant_id": row.tenant_id,
            "user_id": row.user_id,
            "title": row.title,
            "description": row.description or "",
            "kind": row.kind or "",
            "source": row.source or "web",
            "project_dir": row.project_dir or "",
            "is_pinned": bool(row.is_pinned),
            "parent_session_id": row.parent_session_id or "",
            "fork_message_id": row.fork_message_id or "",
            "is_fork": bool(row.is_fork),
            "agent_id": row.agent_id or "",
            "reasoning_effort": row.reasoning_effort or "",
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        }

    def _message_dict(self, row: RagbaseMessage) -> dict[str, Any]:
        return {
            "id": row.id,
            "session_id": row.session_id,
            "role": row.role,
            "content": row.content or "",
            "request_id": row.request_id or "",
            "is_completed": bool(row.is_completed),
            "run_state": row.run_state or "",
            "mentioned_items": row.mentioned_items or [],
            "knowledge_references": row.knowledge_references or [],
            "agent_steps": row.agent_steps or [],
            "attachment_ids": row.attachment_ids or [],
            "meta": row.meta or {},
            "rendered_content": getattr(row, "rendered_content", None) or "",
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        }
