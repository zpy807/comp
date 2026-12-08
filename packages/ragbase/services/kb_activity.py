"""对齐 Ragbase kb_activity：知识库活动流写入与查询。"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from ragbase.store.db import RagbaseAuditLog


class KBActivityService:
    def __init__(self, session: Session):
        self.session = session

    def Record(
        self,
        *,
        tenant_id: int,
        kb_id: str,
        action: str,
        actor: str = "",
        target_type: str = "",
        target_id: str = "",
        outcome: str = "success",
        details: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        detail = dict(details or {})
        # 对齐 Go：按 outcome 补 processing_status
        status_map = {
            "accepted": "pending",
            "success": "completed",
            "partial": "partial",
            "failed": "failed",
            "denied": "failed",
            "canceled": "canceled",
        }
        detail.setdefault("processing_status", status_map.get(outcome, outcome))
        row = RagbaseAuditLog(
            tenant_id=int(tenant_id or 0),
            actor=actor or "",
            actor_user_id=actor or "",
            action=action,
            outcome=outcome,
            scope_type="knowledge_base",
            scope_id=kb_id,
            target_type=target_type,
            target_id=target_id,
            detail={"tenant_id": tenant_id, **detail},
        )
        self.session.add(row)
        self.session.flush()
        return self._to_dict(row)

    def List(
        self,
        kb_id: str,
        *,
        after_id: int | None = None,
        limit: int = 50,
        action: str | None = None,
        outcome: str | None = None,
        actor: str | None = None,
    ) -> dict[str, Any]:
        q = (
            self.session.query(RagbaseAuditLog)
            .filter_by(scope_type="knowledge_base", scope_id=kb_id)
            .order_by(RagbaseAuditLog.id.desc())
        )
        if after_id:
            q = q.filter(RagbaseAuditLog.id < int(after_id))
        if action:
            q = q.filter_by(action=action)
        if outcome:
            q = q.filter_by(outcome=outcome)
        if actor:
            q = q.filter_by(actor=actor)
        limit = max(1, min(int(limit or 50), 200))
        rows = q.limit(limit).all()
        items = [self._to_dict(r) for r in rows]
        next_cursor = items[-1]["id"] if items else 0
        return {
            "success": True,
            "items": items,
            "data": items,
            "next_after_id": next_cursor or None,
            "next_cursor": next_cursor,
            "total": len(items),
        }

    def _to_dict(self, row: RagbaseAuditLog) -> dict[str, Any]:
        return {
            "id": row.id,
            "tenant_id": getattr(row, "tenant_id", 0) or 0,
            "actor": row.actor or getattr(row, "actor_user_id", "") or "",
            "actor_user_id": getattr(row, "actor_user_id", "") or row.actor or "",
            "actor_role": getattr(row, "actor_role", "") or "",
            "action": row.action,
            "outcome": getattr(row, "outcome", None) or "success",
            "scope_type": getattr(row, "scope_type", "") or "",
            "scope_id": getattr(row, "scope_id", "") or "",
            "target_type": getattr(row, "target_type", "") or "",
            "target_id": getattr(row, "target_id", "") or "",
            "target_user_id": getattr(row, "target_user_id", "") or "",
            "request_path": getattr(row, "request_path", "") or "",
            "request_method": getattr(row, "request_method", "") or "",
            "details": row.detail or {},
            "detail": row.detail or {},
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }
