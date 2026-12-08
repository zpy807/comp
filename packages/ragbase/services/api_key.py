from __future__ import annotations

import secrets

from sqlalchemy.orm import Session

from common.models import _utcnow
from ragbase.services.util import sha256_hex
from ragbase.store.db import RagbaseTenantAPIKey
from ragbase.types.models import API_KEY_CAPABILITIES, TenantAPIKey


class TenantAPIKeyService:
    """对齐 Ragbase TenantAPIKey：capabilities + KB 白名单。"""

    def __init__(self, session: Session):
        self.session = session

    def Create(
        self,
        name: str,
        *,
        tenant_id: int | None = 1,
        full_access: bool = False,
        knowledge_base_ids: list[str] | None = None,
        capabilities: list[str] | None = None,
    ) -> TenantAPIKey:
        raw = "wk_" + secrets.token_urlsafe(24)
        caps = capabilities or ["retrieve", "ingest", "chat"]
        for c in caps:
            if c not in API_KEY_CAPABILITIES and c != "full":
                raise ValueError(f"unknown capability: {c}")
        row = RagbaseTenantAPIKey(
            tenant_id=tenant_id,
            scope_type="tenant",
            name=name,
            key_hash=sha256_hex(raw),
            api_key=raw,
            full_access=full_access,
            knowledge_base_ids=knowledge_base_ids or [],
            capabilities=caps,
        )
        self.session.add(row)
        self.session.flush()
        return self._to_dto(row, reveal=True)

    def List(self, tenant_id: int | None = 1) -> list[TenantAPIKey]:
        q = self.session.query(RagbaseTenantAPIKey)
        if tenant_id is not None:
            q = q.filter_by(tenant_id=tenant_id)
        return [self._to_dto(r) for r in q.order_by(RagbaseTenantAPIKey.id.desc()).all()]

    def Revoke(self, key_id: int) -> TenantAPIKey:
        row = self.session.get(RagbaseTenantAPIKey, key_id)
        if row is None:
            raise ValueError("api key not found")
        row.revoked_at = _utcnow()
        row.updated_at = _utcnow()
        self.session.flush()
        return self._to_dto(row)

    def Authenticate(self, raw_key: str) -> TenantAPIKey | None:
        h = sha256_hex(raw_key)
        row = (
            self.session.query(RagbaseTenantAPIKey)
            .filter_by(key_hash=h)
            .filter(RagbaseTenantAPIKey.revoked_at.is_(None))
            .one_or_none()
        )
        if row is None:
            return None
        return self._to_dto(row, reveal=False)

    def Allow(self, key: TenantAPIKey, capability: str, kb_id: str | None = None) -> bool:
        if key.full_access:
            return True
        if capability not in (key.capabilities or []):
            return False
        if kb_id and key.knowledge_base_ids:
            return kb_id in key.knowledge_base_ids
        return True

    def _to_dto(self, row: RagbaseTenantAPIKey, *, reveal: bool = False) -> TenantAPIKey:
        dto = TenantAPIKey(
            id=row.id,
            name=row.name,
            api_key=row.api_key,
            scope_type=row.scope_type,
            tenant_id=row.tenant_id,
            full_access=row.full_access,
            knowledge_base_ids=list(row.knowledge_base_ids or []),
            capabilities=list(row.capabilities or []),
            revoked_at=row.revoked_at,
            created_at=row.created_at,
        )
        if not reveal:
            # keep full for server-side; API layer masks
            pass
        return dto
