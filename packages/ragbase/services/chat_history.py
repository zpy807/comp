"""跨会话消息搜索与索引。"""

from __future__ import annotations

from typing import Any

from sqlalchemy import or_
from sqlalchemy.orm import Session

from common.models import _utcnow
from ragbase.store.db import RagbaseChatHistoryIndex, RagbaseTenantKV

DEFAULT_CONFIG = {
    "enabled": False,
    "embedding_model_id": "",
    "knowledge_base_id": "",
}


class ChatHistoryService:
    def __init__(self, session: Session, *, tenant_id: int = 1):
        self.session = session
        self.tenant_id = tenant_id

    def GetConfig(self) -> dict[str, Any]:
        row = self.session.get(RagbaseTenantKV, {"tenant_id": self.tenant_id, "key": "chat-history-config"})
        if not row:
            return dict(DEFAULT_CONFIG)
        val = dict(row.value or {})
        return {**DEFAULT_CONFIG, **val}

    def SetConfig(self, config: dict[str, Any]) -> dict[str, Any]:
        cfg = self.GetConfig()
        if "enabled" in config:
            cfg["enabled"] = bool(config["enabled"])
        if "embedding_model_id" in config:
            # 已有索引时禁止直接换模型
            if cfg.get("embedding_model_id") and config["embedding_model_id"] != cfg.get("embedding_model_id"):
                stats = self.Stats()
                if stats.get("has_indexed_messages"):
                    raise ValueError("clear index before changing embedding model")
            cfg["embedding_model_id"] = str(config.get("embedding_model_id") or "")
        row = self.session.get(RagbaseTenantKV, {"tenant_id": self.tenant_id, "key": "chat-history-config"})
        if row is None:
            row = RagbaseTenantKV(tenant_id=self.tenant_id, key="chat-history-config", value=cfg)
            self.session.add(row)
        else:
            row.value = cfg
            row.updated_at = _utcnow()
        self.session.flush()
        return cfg

    def Stats(self) -> dict[str, Any]:
        cfg = self.GetConfig()
        n = (
            self.session.query(RagbaseChatHistoryIndex)
            .filter_by(tenant_id=self.tenant_id)
            .count()
        )
        return {
            "enabled": bool(cfg.get("enabled")),
            "embedding_model_id": cfg.get("embedding_model_id") or "",
            "knowledge_base_id": cfg.get("knowledge_base_id") or "",
            "knowledge_base_name": "",
            "indexed_message_count": n,
            "has_indexed_messages": n > 0,
        }

    def IndexPair(
        self,
        *,
        session_id: str,
        session_title: str,
        request_id: str,
        query_content: str,
        answer_content: str,
    ) -> None:
        cfg = self.GetConfig()
        if not cfg.get("enabled"):
            return
        row = RagbaseChatHistoryIndex(
            tenant_id=self.tenant_id,
            session_id=session_id,
            request_id=request_id or "",
            session_title=session_title or "",
            query_content=query_content or "",
            answer_content=answer_content or "",
            created_at=_utcnow(),
        )
        self.session.add(row)
        self.session.flush()

    def Search(
        self,
        query: str,
        *,
        mode: str = "keyword",
        limit: int = 20,
        session_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        q = (query or "").strip()
        limit = max(1, min(int(limit or 20), 100))
        if not q:
            return {"items": [], "total": 0}
        dbq = self.session.query(RagbaseChatHistoryIndex).filter_by(tenant_id=self.tenant_id)
        if session_ids:
            dbq = dbq.filter(RagbaseChatHistoryIndex.session_id.in_(session_ids))
        like = f"%{q}%"
        dbq = dbq.filter(
            or_(
                RagbaseChatHistoryIndex.query_content.ilike(like),
                RagbaseChatHistoryIndex.answer_content.ilike(like),
                RagbaseChatHistoryIndex.session_title.ilike(like),
            )
        )
        rows = dbq.order_by(RagbaseChatHistoryIndex.created_at.desc()).limit(limit).all()
        items = [
            {
                "request_id": r.request_id,
                "session_id": r.session_id,
                "session_title": r.session_title,
                "query_content": r.query_content,
                "answer_content": r.answer_content,
                "score": 1.0,
                "match_type": mode or "keyword",
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]
        return {"items": items, "total": len(items)}

    def ClearIndex(self) -> dict[str, Any]:
        self.session.query(RagbaseChatHistoryIndex).filter_by(tenant_id=self.tenant_id).delete(
            synchronize_session=False
        )
        cfg = self.GetConfig()
        # 清空后暂停自动索引，需管理员重新启用
        cfg["enabled"] = False
        row = self.session.get(RagbaseTenantKV, {"tenant_id": self.tenant_id, "key": "chat-history-config"})
        if row is None:
            row = RagbaseTenantKV(tenant_id=self.tenant_id, key="chat-history-config", value=cfg)
            self.session.add(row)
        else:
            row.value = cfg
            row.updated_at = _utcnow()
        self.session.flush()
        return self.Stats()

    def DeleteBySession(self, session_id: str) -> int:
        n = (
            self.session.query(RagbaseChatHistoryIndex)
            .filter_by(tenant_id=self.tenant_id, session_id=session_id)
            .delete(synchronize_session=False)
        )
        self.session.flush()
        return n
