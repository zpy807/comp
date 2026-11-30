from __future__ import annotations

from sqlalchemy.orm import Session

from common.models import _utcnow
from weknora.services.util import bag_embedding, new_id
from weknora.store.db import WekChunk, WekChunkRevision
from weknora.types.models import Chunk, ChunkRevision


class ChunkService:
    """对齐 WeKnora ChunkHandler 对应服务：列表/更新/回滚/版本。"""

    def __init__(self, session: Session):
        self.session = session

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

    def UpdateChunk(
        self, chunk_id: str, content: str, *, editor_id: str = "", edit_source: str = "user"
    ) -> Chunk:
        row = self._get(chunk_id)
        # 保存旧版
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
        row.embedding = bag_embedding(content)
        row.index_status = "ready"
        row.updated_at = _utcnow()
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
        return self.UpdateChunk(chunk_id, ver.content, editor_id=editor_id, edit_source="revert")

    def DeleteChunk(self, chunk_id: str) -> None:
        row = self._get(chunk_id)
        row.deleted_at = _utcnow()
        row.is_enabled = False
        self.session.flush()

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
            metadata=row.metadata_json or {},
            tenant_id=row.tenant_id,
            embedding=row.embedding or [],
            created_at=row.created_at,
            updated_at=row.updated_at,
        )
