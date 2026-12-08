"""对齐 Go AuditLogService：写入 + 查询空间/平台审计。"""

from __future__ import annotations

import time
from typing import Any

from sqlalchemy.orm import Session

from common.models import _utcnow
from ragbase.store.db import RagbaseAuditLog
from ragbase.types.audit_log import (
    AUDIT_ACTION_ACCESS_DENIED,
    AUDIT_LOG_LIST_LIMIT_DEFAULT,
    AUDIT_LOG_LIST_LIMIT_MAX,
    AUDIT_OUTCOME_DENIED,
    AUDIT_OUTCOME_SUCCESS,
)

_DENY_DEDUP: dict[tuple, float] = {}
_DENY_WINDOW = 60.0


class AuditLogService:
    def __init__(self, session: Session):
        self.session = session

    def Log(
        self,
        *,
        tenant_id: int = 0,
        actor_user_id: str = "",
        actor_role: str = "",
        action: str,
        scope_type: str = "",
        scope_id: str = "",
        target_type: str = "",
        target_id: str = "",
        target_user_id: str = "",
        request_path: str = "",
        request_method: str = "",
        outcome: str = AUDIT_OUTCOME_SUCCESS,
        details: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        try:
            actor = actor_user_id or ""
            row = RagbaseAuditLog(
                tenant_id=int(tenant_id or 0),
                actor=actor,
                actor_user_id=actor,
                actor_role=actor_role or "",
                action=action,
                scope_type=scope_type or "",
                scope_id=scope_id or "",
                target_type=target_type or "",
                target_id=target_id or "",
                target_user_id=target_user_id or "",
                request_path=request_path or "",
                request_method=request_method or "",
                outcome=outcome or AUDIT_OUTCOME_SUCCESS,
                detail=dict(details or {}),
                created_at=_utcnow(),
            )
            self.session.add(row)
            self.session.flush()
            return self._to_dict(row)
        except Exception:
            # 审计失败绝不打断业务
            return {}

    def LogDenied(
        self,
        *,
        tenant_id: int,
        actor_user_id: str,
        action: str = AUDIT_ACTION_ACCESS_DENIED,
        request_path: str = "",
        request_method: str = "",
        details: dict[str, Any] | None = None,
    ) -> None:
        key = (int(tenant_id or 0), actor_user_id or "", action, request_path or "")
        now = time.time()
        last = _DENY_DEDUP.get(key, 0)
        if now - last < _DENY_WINDOW:
            return
        _DENY_DEDUP[key] = now
        self.Log(
            tenant_id=tenant_id,
            actor_user_id=actor_user_id,
            action=action,
            request_path=request_path,
            request_method=request_method,
            outcome=AUDIT_OUTCOME_DENIED,
            details=details,
        )

    def List(
        self,
        *,
        tenant_id: int | None = None,
        unscoped_only: bool = False,
        after_id: int | None = None,
        limit: int = AUDIT_LOG_LIST_LIMIT_DEFAULT,
        action: str | None = None,
        outcome: str | None = None,
        actor: str | None = None,
        scope_type: str | None = None,
        scope_id: str | None = None,
    ) -> dict[str, Any]:
        limit = max(1, min(int(limit or AUDIT_LOG_LIST_LIMIT_DEFAULT), AUDIT_LOG_LIST_LIMIT_MAX))
        q = self.session.query(RagbaseAuditLog).order_by(RagbaseAuditLog.id.desc())
        if tenant_id is not None:
            q = q.filter(RagbaseAuditLog.tenant_id == int(tenant_id))
        if unscoped_only:
            q = q.filter((RagbaseAuditLog.scope_type == "") | (RagbaseAuditLog.scope_type.is_(None)))
        if after_id:
            q = q.filter(RagbaseAuditLog.id < int(after_id))
        if action:
            q = q.filter(RagbaseAuditLog.action == action)
        if outcome:
            q = q.filter(RagbaseAuditLog.outcome == outcome)
        if actor:
            q = q.filter(
                (RagbaseAuditLog.actor_user_id == actor) | (RagbaseAuditLog.actor == actor)
            )
        if scope_type is not None:
            q = q.filter(RagbaseAuditLog.scope_type == scope_type)
        if scope_id is not None:
            q = q.filter(RagbaseAuditLog.scope_id == scope_id)
        rows = q.limit(limit).all()
        data = [self._to_dict(r) for r in rows]
        next_cursor = data[-1]["id"] if data else 0
        return {"success": True, "data": data, "next_cursor": next_cursor}

    def PurgeOlderThanDays(self, days: int) -> int:
        if days <= 0:
            return 0
        from datetime import timedelta

        cutoff = _utcnow() - timedelta(days=int(days))
        q = self.session.query(RagbaseAuditLog).filter(RagbaseAuditLog.created_at < cutoff)
        n = q.count()
        q.delete(synchronize_session=False)
        self.session.flush()
        return n

    def _to_dict(self, row: RagbaseAuditLog) -> dict[str, Any]:
        return {
            "id": row.id,
            "tenant_id": getattr(row, "tenant_id", 0) or 0,
            "actor_user_id": getattr(row, "actor_user_id", "") or row.actor or "",
            "actor_role": getattr(row, "actor_role", "") or "",
            "actor": row.actor or getattr(row, "actor_user_id", "") or "",
            "action": row.action,
            "scope_type": getattr(row, "scope_type", "") or "",
            "scope_id": getattr(row, "scope_id", "") or "",
            "target_type": getattr(row, "target_type", "") or "",
            "target_id": getattr(row, "target_id", "") or "",
            "target_user_id": getattr(row, "target_user_id", "") or "",
            "request_path": getattr(row, "request_path", "") or "",
            "request_method": getattr(row, "request_method", "") or "",
            "outcome": getattr(row, "outcome", None) or "success",
            "details": row.detail or {},
            "detail": row.detail or {},
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }
