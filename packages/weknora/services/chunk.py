"""对齐 WeKnora Chunk 服务：列表/更新/回滚/版本 + 编辑门禁。"""

from __future__ import annotations

import re

from sqlalchemy.orm import Session

from common.models import _utcnow
from weknora.services.kb_activity import KBActivityService
from weknora.services.util import bag_embedding, new_id
from weknora.store.db import WekChunk, WekChunkRevision, WekKnowledge
from weknora.types.models import Chunk, ChunkRevision

_MD_IMAGE_RE = re.compile(r"!\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
_MAX_CHUNK_BYTES = 200000


class ChunkConflictError(ValueError):
    """乐观锁冲突 → HTTP 409。"""


class ChunkService:
    def __init__(self, session: Session):
        self.session = session
        self.activity = KBActivityService(session)

    def ListKnowledgeChunks(self, knowledge_id: str) -> list[Chunk]:
        rows = (
            self.session.query(WekChunk)
            .filter_by(knowledge_id=knowledge_id)
            .filter(WekChunk.deleted_at.is_(None))
            .order_by(WekChunk.chunk_index)
            .all()
        )
        return [self._to_dto(r) for r in rows]

    def GetChunkByIDOnly(self, chunk_id: str) -> Chunk:
        return self._to_dto(self._get(chunk_id))

    def ListChunksByIDOnly(self, chunk_ids: list[str]) -> list[Chunk]:
        """对照 ListChunksByIDOnly：按 ID 批量取块，不按租户过滤（共享库父块可见）。"""
        ids = [str(x) for x in chunk_ids if x]
        if not ids:
            return []
        rows = (
            self.session.query(WekChunk)
            .filter(WekChunk.id.in_(ids))
            .filter(WekChunk.deleted_at.is_(None))
            .all()
        )
        return [self._to_dto(r) for r in rows]

    def ListChunksByParentIDsOnly(self, parent_ids: list[str]) -> list[Chunk]:
        """对照 ListChunksByParentIDsOnly：按父块 ID 取子块（共享库不过滤租户）。"""
        ids = [str(x) for x in parent_ids if x]
        if not ids:
            return []
        rows = (
            self.session.query(WekChunk)
            .filter(WekChunk.parent_chunk_id.in_(ids))
            .filter(WekChunk.deleted_at.is_(None))
            .all()
        )
        return [self._to_dto(r) for r in rows]

    def UpdateChunk(
        self,
        chunk_id: str,
        content: str,
        *,
        editor_id: str = "",
        edit_source: str = "user",
        expected_revision: int | None = None,
        is_enabled: bool | None = None,
    ) -> Chunk:
        row = self._get(chunk_id)
        if (row.chunk_type or "text") != "text":
            raise ValueError("only text chunks are editable")
        if not (content or "").strip():
            raise ValueError("chunk content cannot be empty")
        if len(content.encode("utf-8")) > _MAX_CHUNK_BYTES:
            raise ValueError("chunk content exceeds 200000 bytes")
        if expected_revision is not None and int(expected_revision) != int(
            row.content_revision
        ):
            raise ChunkConflictError("chunk revision conflict; refresh and retry")

        source = row.source_content or row.content or ""
        _reject_new_images(source, content)
        removed = _image_urls(source) - _image_urls(content)

        rev = WekChunkRevision(
            id=new_id(),
            tenant_id=row.tenant_id,
            knowledge_base_id=row.knowledge_base_id,
            knowledge_id=row.knowledge_id,
            chunk_id=row.id,
            revision=row.content_revision,
            content=row.content,
            is_enabled=row.is_enabled,
            editor_id=row.last_editor_id,
            edit_source=edit_source,
        )
        self.session.add(rev)
        if not row.source_content:
            row.source_content = row.content
        row.content = content
        row.content_revision += 1
        row.last_editor_id = editor_id
        if is_enabled is not None:
            row.is_enabled = bool(is_enabled)
        try:
            header = getattr(row, "context_header", "") or ""
            embed_text = f"{header}\n\n{content}".strip() if header else content.strip()
            row.embedding = bag_embedding(embed_text)
            row.index_status = "ready"
        except Exception:  # noqa: BLE001
            row.index_status = "failed"
        row.updated_at = _utcnow()

        if removed:
            self._disable_image_children(row.knowledge_id, removed)

        kn = self.session.get(WekKnowledge, row.knowledge_id)
        if kn is not None:
            kn.summary_status = "pending"
            kn.updated_at = _utcnow()
            self.activity.Record(
                tenant_id=row.tenant_id,
                kb_id=row.knowledge_base_id,
                action="chunk.updated",
                actor=editor_id,
                target_type="chunk",
                target_id=row.id,
                details={"knowledge_id": row.knowledge_id},
            )
        self.session.flush()
        return self._to_dto(row)

    def ListChunkRevisions(self, chunk_id: str) -> list[ChunkRevision]:
        rows = (
            self.session.query(WekChunkRevision)
            .filter_by(chunk_id=chunk_id)
            .order_by(WekChunkRevision.revision)
            .all()
        )
        return [
            ChunkRevision(
                id=r.id,
                chunk_id=r.chunk_id,
                revision=r.revision,
                content=r.content,
                knowledge_id=r.knowledge_id,
                knowledge_base_id=r.knowledge_base_id,
                is_enabled=r.is_enabled,
                editor_id=r.editor_id,
                edit_source=r.edit_source,
                edited_at=r.edited_at,
                created_at=r.created_at,
            )
            for r in rows
        ]

    def RevertChunk(self, chunk_id: str, revision: int, *, editor_id: str = "") -> Chunk:
        ver = (
            self.session.query(WekChunkRevision)
            .filter_by(chunk_id=chunk_id, revision=revision)
            .one_or_none()
        )
        if ver is None:
            raise ValueError("revision not found")
        return self.UpdateChunk(
            chunk_id, ver.content, editor_id=editor_id, edit_source="revert"
        )

    def DeleteChunk(self, chunk_id: str) -> None:
        row = self._get(chunk_id)
        try:
            from weknora.retrieve.indexing import delete_index_for_chunks
            from weknora.store.db import WekKnowledgeBase

            kb = self.session.get(WekKnowledgeBase, row.knowledge_base_id)
            delete_index_for_chunks(self.session, [chunk_id], kb=kb)
        except Exception:  # noqa: BLE001
            pass
        row.deleted_at = _utcnow()
        row.is_enabled = False
        self.session.flush()

    def _disable_image_children(self, knowledge_id: str, urls: set[str]) -> None:
        children = (
            self.session.query(WekChunk)
            .filter_by(knowledge_id=knowledge_id)
            .filter(WekChunk.deleted_at.is_(None))
            .filter(WekChunk.chunk_type.in_(["image_ocr", "image_caption"]))
            .all()
        )
        for ch in children:
            meta = ch.metadata_json or {}
            ref = str(meta.get("image_url") or meta.get("url") or "")
            if ref and ref in urls:
                ch.is_enabled = False
                ch.updated_at = _utcnow()

    def _get(self, chunk_id: str) -> WekChunk:
        row = (
            self.session.query(WekChunk)
            .filter_by(id=chunk_id)
            .filter(WekChunk.deleted_at.is_(None))
            .one_or_none()
        )
        if row is None:
            raise ValueError("chunk not found")
        return row

    def _to_dto(self, row: WekChunk) -> Chunk:
        return Chunk(
            id=row.id,
            knowledge_id=row.knowledge_id,
            knowledge_base_id=row.knowledge_base_id,
            content=row.content,
            chunk_index=row.chunk_index,
            content_revision=row.content_revision,
            index_status=row.index_status,
            is_enabled=row.is_enabled,
            start_at=row.start_at,
            end_at=row.end_at,
            pre_chunk_id=row.pre_chunk_id,
            next_chunk_id=row.next_chunk_id,
            chunk_type=row.chunk_type,
            parent_chunk_id=row.parent_chunk_id,
            last_editor_id=row.last_editor_id,
            source_content=row.source_content,
            context_header=getattr(row, "context_header", "") or "",
            source_locators=getattr(row, "source_locators", None)
            or (row.metadata_json or {}).get("source_locators")
            or [],
            metadata=row.metadata_json or {},
            tenant_id=row.tenant_id,
            embedding=row.embedding or [],
            created_at=row.created_at,
            updated_at=row.updated_at,
        )


def _image_urls(text: str) -> set[str]:
    return {m.group(1).strip() for m in _MD_IMAGE_RE.finditer(text or "")}


def _reject_new_images(source: str, content: str) -> None:
    added = _image_urls(content) - _image_urls(source)
    if added:
        raise ValueError("cannot add new image urls when editing chunk")
