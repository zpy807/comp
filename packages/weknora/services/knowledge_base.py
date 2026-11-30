from __future__ import annotations

from sqlalchemy.orm import Session

from common.models import _utcnow
from weknora.services.util import new_id
from weknora.store.db import WekChunk, WekKnowledge, WekKnowledgeBase
from weknora.types.models import KnowledgeBase


class KnowledgeBaseService:
    """对齐 WeKnora KnowledgeBaseService 核心方法名。"""

    def __init__(self, session: Session):
        self.session = session

    def CreateKnowledgeBase(
        self,
        name: str,
        *,
        kb_type: str = "document",
        description: str = "",
        creator_id: str = "",
        tenant_id: int = 1,
        chunking_config: dict | None = None,
    ) -> KnowledgeBase:
        row = WekKnowledgeBase(
            id=new_id(),
            name=name,
            type=kb_type or "document",
            description=description,
            creator_id=creator_id,
            tenant_id=tenant_id,
            chunking_config=chunking_config
            or {"chunk_size": 400, "chunk_overlap": 40, "separators": ["\n\n", "\n", "。"]},
        )
        self.session.add(row)
        self.session.flush()
        return self._to_dto(row)

    def GetKnowledgeBase(self, kb_id: str) -> KnowledgeBase:
        row = self._get(kb_id)
        return self._to_dto(row, enrich=True)

    def ListKnowledgeBases(self, tenant_id: int | None = 1) -> list[KnowledgeBase]:
        q = self.session.query(WekKnowledgeBase).filter(WekKnowledgeBase.deleted_at.is_(None))
        if tenant_id is not None:
            q = q.filter_by(tenant_id=tenant_id)
        return [self._to_dto(r, enrich=True) for r in q.order_by(WekKnowledgeBase.created_at.desc()).all()]

    def UpdateKnowledgeBase(self, kb_id: str, *, name: str | None = None, description: str | None = None) -> KnowledgeBase:
        row = self._get(kb_id)
        if name is not None:
            row.name = name
        if description is not None:
            row.description = description
        row.updated_at = _utcnow()
        self.session.flush()
        return self._to_dto(row, enrich=True)

    def DeleteKnowledgeBase(self, kb_id: str) -> None:
        row = self._get(kb_id)
        row.deleted_at = _utcnow()
        self.session.flush()

    def _get(self, kb_id: str) -> WekKnowledgeBase:
        row = (
            self.session.query(WekKnowledgeBase)
            .filter_by(id=kb_id)
            .filter(WekKnowledgeBase.deleted_at.is_(None))
            .one_or_none()
        )
        if row is None:
            raise ValueError("knowledge base not found")
        return row

    def _to_dto(self, row: WekKnowledgeBase, *, enrich: bool = False) -> KnowledgeBase:
        dto = KnowledgeBase(
            id=row.id,
            name=row.name,
            type=row.type,
            description=row.description,
            tenant_id=row.tenant_id,
            creator_id=row.creator_id,
            chunking_config=row.chunking_config or {},
            is_temporary=row.is_temporary,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )
        if enrich:
            dto.knowledge_count = (
                self.session.query(WekKnowledge)
                .filter_by(knowledge_base_id=row.id)
                .filter(WekKnowledge.deleted_at.is_(None))
                .count()
            )
            dto.chunk_count = (
                self.session.query(WekChunk)
                .filter_by(knowledge_base_id=row.id)
                .filter(WekChunk.deleted_at.is_(None))
                .count()
            )
            dto.processing_count = (
                self.session.query(WekKnowledge)
                .filter_by(knowledge_base_id=row.id)
                .filter(WekKnowledge.deleted_at.is_(None))
                .filter(WekKnowledge.parse_status.in_(["pending", "processing", "finalizing"]))
                .count()
            )
        return dto
