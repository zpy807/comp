"""对齐 Ragbase TagService：知识库标签 CRUD + 文档多标签关联。"""

from __future__ import annotations

from sqlalchemy.orm import Session

from common.models import _utcnow
from ragbase.services.util import new_id
from ragbase.store.db import (
    RagbaseChunk,
    RagbaseKnowledge,
    RagbaseKnowledgeBase,
    RagbaseKnowledgeTag,
    RagbaseKnowledgeTagRelation,
)
from ragbase.types.models import KnowledgeTag


class TagService:
    def __init__(self, session: Session):
        self.session = session

    def ListTags(self, knowledge_base_id: str) -> list[KnowledgeTag]:
        self._require_kb(knowledge_base_id)
        rows = (
            self.session.query(RagbaseKnowledgeTag)
            .filter_by(knowledge_base_id=knowledge_base_id)
            .order_by(RagbaseKnowledgeTag.sort_order, RagbaseKnowledgeTag.seq_id)
            .all()
        )
        return [self._to_dto(r, enrich=True) for r in rows]

    def CreateTag(
        self,
        knowledge_base_id: str,
        name: str,
        *,
        color: str = "",
        sort_order: int | None = None,
        tenant_id: int = 1,
    ) -> KnowledgeTag:
        kb = self._require_kb(knowledge_base_id)
        name = (name or "").strip()
        if not name:
            raise ValueError("tag name is required")
        exists = (
            self.session.query(RagbaseKnowledgeTag)
            .filter_by(knowledge_base_id=knowledge_base_id, name=name)
            .one_or_none()
        )
        if exists:
            raise ValueError("tag name already exists")
        seq = self._next_seq()
        row = RagbaseKnowledgeTag(
            id=new_id(),
            seq_id=seq,
            tenant_id=kb.tenant_id or tenant_id,
            knowledge_base_id=knowledge_base_id,
            name=name,
            color=color or "",
            sort_order=0 if sort_order is None else int(sort_order),
        )
        self.session.add(row)
        self.session.flush()
        return self._to_dto(row, enrich=True)

    def UpdateTag(
        self,
        knowledge_base_id: str,
        tag_id: str,
        *,
        name: str | None = None,
        color: str | None = None,
        sort_order: int | None = None,
    ) -> KnowledgeTag:
        row = self._get_tag(knowledge_base_id, tag_id)
        if name is not None:
            name = name.strip()
            if not name:
                raise ValueError("tag name is required")
            clash = (
                self.session.query(RagbaseKnowledgeTag)
                .filter_by(knowledge_base_id=knowledge_base_id, name=name)
                .filter(RagbaseKnowledgeTag.id != row.id)
                .one_or_none()
            )
            if clash:
                raise ValueError("tag name already exists")
            row.name = name
        if color is not None:
            row.color = color
        if sort_order is not None:
            row.sort_order = int(sort_order)
        row.updated_at = _utcnow()
        self.session.flush()
        return self._to_dto(row, enrich=True)

    def DeleteTag(
        self, knowledge_base_id: str, tag_id: str, *, force: bool = False
    ) -> None:
        row = self._get_tag(knowledge_base_id, tag_id)
        refs = (
            self.session.query(RagbaseKnowledgeTagRelation)
            .filter_by(tag_id=row.id)
            .count()
        )
        # FAQ 单标签存在 chunk.metadata；本地用 metadata 字段简单统计
        chunk_refs = 0
        for ch in (
            self.session.query(RagbaseChunk)
            .filter_by(knowledge_base_id=knowledge_base_id)
            .filter(RagbaseChunk.deleted_at.is_(None))
            .all()
        ):
            meta = ch.metadata_json or {}
            if meta.get("tag_id") == row.id:
                chunk_refs += 1
        if (refs or chunk_refs) and not force:
            raise ValueError("tag is in use; pass force=true to delete")
        self.session.query(RagbaseKnowledgeTagRelation).filter_by(tag_id=row.id).delete()
        self.session.delete(row)
        self.session.flush()

    def ReplaceKnowledgeTags(
        self, knowledge_id: str, tag_ids: list[str]
    ) -> list[KnowledgeTag]:
        kn = (
            self.session.query(RagbaseKnowledge)
            .filter_by(id=knowledge_id)
            .filter(RagbaseKnowledge.deleted_at.is_(None))
            .one_or_none()
        )
        if kn is None:
            raise ValueError("knowledge not found")
        wanted: list[RagbaseKnowledgeTag] = []
        for tid in tag_ids or []:
            tag = self._resolve_tag(kn.knowledge_base_id, str(tid))
            if tag is None:
                raise ValueError(f"tag not found: {tid}")
            wanted.append(tag)
        self.session.query(RagbaseKnowledgeTagRelation).filter_by(
            knowledge_id=knowledge_id
        ).delete()
        for tag in wanted:
            self.session.add(
                RagbaseKnowledgeTagRelation(knowledge_id=knowledge_id, tag_id=tag.id)
            )
        kn.updated_at = _utcnow()
        self.session.flush()
        return [self._to_dto(t) for t in wanted]

    def BatchReplaceKnowledgeTags(
        self, mapping: dict[str, list[str]]
    ) -> dict[str, list[KnowledgeTag]]:
        out: dict[str, list[KnowledgeTag]] = {}
        for kid, tids in (mapping or {}).items():
            out[kid] = self.ReplaceKnowledgeTags(kid, tids)
        return out

    def TagsForKnowledge(self, knowledge_id: str) -> list[KnowledgeTag]:
        rels = (
            self.session.query(RagbaseKnowledgeTagRelation)
            .filter_by(knowledge_id=knowledge_id)
            .all()
        )
        if not rels:
            return []
        ids = [r.tag_id for r in rels]
        rows = self.session.query(RagbaseKnowledgeTag).filter(RagbaseKnowledgeTag.id.in_(ids)).all()
        by_id = {r.id: r for r in rows}
        return [self._to_dto(by_id[i]) for i in ids if i in by_id]

    def TagsForKnowledges(
        self, knowledge_ids: list[str]
    ) -> dict[str, list[KnowledgeTag]]:
        if not knowledge_ids:
            return {}
        rels = (
            self.session.query(RagbaseKnowledgeTagRelation)
            .filter(RagbaseKnowledgeTagRelation.knowledge_id.in_(knowledge_ids))
            .all()
        )
        tag_ids = {r.tag_id for r in rels}
        tags = {}
        if tag_ids:
            for row in (
                self.session.query(RagbaseKnowledgeTag)
                .filter(RagbaseKnowledgeTag.id.in_(list(tag_ids)))
                .all()
            ):
                tags[row.id] = self._to_dto(row)
        out: dict[str, list[KnowledgeTag]] = {kid: [] for kid in knowledge_ids}
        for rel in rels:
            if rel.tag_id in tags:
                out.setdefault(rel.knowledge_id, []).append(tags[rel.tag_id])
        return out

    def KnowledgeIDsByTagIDs(self, tag_ids: list[str]) -> list[str]:
        if not tag_ids:
            return []
        resolved: list[str] = []
        for tid in tag_ids:
            row = (
                self.session.query(RagbaseKnowledgeTag)
                .filter_by(id=str(tid))
                .one_or_none()
            )
            if row is None and str(tid).isdigit():
                row = (
                    self.session.query(RagbaseKnowledgeTag)
                    .filter_by(seq_id=int(tid))
                    .one_or_none()
                )
            if row:
                resolved.append(row.id)
        if not resolved:
            return []
        rels = (
            self.session.query(RagbaseKnowledgeTagRelation)
            .filter(RagbaseKnowledgeTagRelation.tag_id.in_(resolved))
            .all()
        )
        return list({r.knowledge_id for r in rels})

    def _next_seq(self) -> int:
        row = self.session.query(RagbaseKnowledgeTag).order_by(RagbaseKnowledgeTag.seq_id.desc()).first()
        return (row.seq_id + 1) if row else 1

    def _require_kb(self, kb_id: str) -> RagbaseKnowledgeBase:
        row = (
            self.session.query(RagbaseKnowledgeBase)
            .filter_by(id=kb_id)
            .filter(RagbaseKnowledgeBase.deleted_at.is_(None))
            .one_or_none()
        )
        if row is None:
            raise ValueError("knowledge base not found")
        return row

    def _resolve_tag(self, kb_id: str, tag_id: str) -> RagbaseKnowledgeTag | None:
        q = self.session.query(RagbaseKnowledgeTag).filter_by(knowledge_base_id=kb_id)
        row = q.filter_by(id=tag_id).one_or_none()
        if row:
            return row
        if str(tag_id).isdigit():
            return q.filter_by(seq_id=int(tag_id)).one_or_none()
        return None

    def _get_tag(self, kb_id: str, tag_id: str) -> RagbaseKnowledgeTag:
        row = self._resolve_tag(kb_id, tag_id)
        if row is None:
            raise ValueError("tag not found")
        return row

    def _to_dto(self, row: RagbaseKnowledgeTag, *, enrich: bool = False) -> KnowledgeTag:
        dto = KnowledgeTag(
            id=row.id,
            seq_id=row.seq_id,
            tenant_id=row.tenant_id,
            knowledge_base_id=row.knowledge_base_id,
            name=row.name,
            color=row.color,
            sort_order=row.sort_order,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )
        if enrich:
            dto.knowledge_count = (
                self.session.query(RagbaseKnowledgeTagRelation)
                .filter_by(tag_id=row.id)
                .count()
            )
        return dto
