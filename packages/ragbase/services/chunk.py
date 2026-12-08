"""对齐 Ragbase Chunk 服务：列表/更新/回滚/版本 + 编辑门禁。"""

from __future__ import annotations

import hashlib
import json
import re

from sqlalchemy.orm import Session

from common.models import _utcnow
from ragbase.services.kb_activity import KBActivityService
from ragbase.services.util import bag_embedding, new_id
from ragbase.store.db import RagbaseChunk, RagbaseChunkRevision, RagbaseKnowledge
from ragbase.types.models import Chunk, ChunkRevision

_MD_IMAGE_RE = re.compile(r"!\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
_MAX_CHUNK_BYTES = 200000
_EDITABLE_CHUNK_TYPES = frozenset({"text", "image_ocr", "image_caption"})
_IMAGE_CHILD_TYPES = frozenset({"image_ocr", "image_caption"})


class ChunkConflictError(ValueError):
    """乐观锁冲突 → HTTP 409。"""


class ChunkService:
    def __init__(self, session: Session):
        self.session = session
        self.activity = KBActivityService(session)

    def ListKnowledgeChunks(self, knowledge_id: str) -> list[Chunk]:
        rows = (
            self.session.query(RagbaseChunk)
            .filter_by(knowledge_id=knowledge_id)
            .filter(RagbaseChunk.deleted_at.is_(None))
            .order_by(RagbaseChunk.chunk_index)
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
            self.session.query(RagbaseChunk)
            .filter(RagbaseChunk.id.in_(ids))
            .filter(RagbaseChunk.deleted_at.is_(None))
            .all()
        )
        return [self._to_dto(r) for r in rows]

    def ListChunksByParentIDsOnly(self, parent_ids: list[str]) -> list[Chunk]:
        """对照 ListChunksByParentIDsOnly：按父块 ID 取子块（共享库不过滤租户）。"""
        ids = [str(x) for x in parent_ids if x]
        if not ids:
            return []
        rows = (
            self.session.query(RagbaseChunk)
            .filter(RagbaseChunk.parent_chunk_id.in_(ids))
            .filter(RagbaseChunk.deleted_at.is_(None))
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
        ctype = row.chunk_type or "text"
        image_text = ctype in ("image_ocr", "image_caption")
        if ctype not in _EDITABLE_CHUNK_TYPES:
            raise ValueError(
                "only text, image OCR and image caption chunks can be edited"
            )
        new_content = (content or "").strip()
        if not new_content:
            raise ValueError("chunk content cannot be empty")
        if len(new_content.encode("utf-8")) > _MAX_CHUNK_BYTES:
            raise ValueError("chunk content exceeds 200000 bytes")
        if expected_revision is not None and int(expected_revision) != int(
            row.content_revision
        ):
            raise ChunkConflictError("chunk revision conflict; refresh and retry")

        new_enabled = row.is_enabled if is_enabled is None else bool(is_enabled)
        if new_content == (row.content or "") and new_enabled == row.is_enabled:
            return self._to_dto(row)

        if not image_text:
            source = row.source_content or row.content or ""
            _reject_new_images(source, new_content)

        rev = RagbaseChunkRevision(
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
        body_changed = new_content != (row.content or "")
        if body_changed:
            # 对照官方：正文改了就清掉原文件定位，避免仍指向上传原文
            row.source_locators = []
            meta = dict(row.metadata_json or {})
            meta.pop("source_locators", None)
            row.metadata_json = meta
        row.content = new_content
        row.content_revision += 1
        row.last_editor_id = editor_id
        row.is_enabled = new_enabled
        if image_text:
            _write_image_text_field(row, new_content)
        try:
            header = getattr(row, "context_header", "") or ""
            embed_text = (
                f"{header}\n\n{new_content}".strip() if header else new_content
            )
            row.embedding = bag_embedding(embed_text)
            row.index_status = "ready"
        except Exception:  # noqa: BLE001
            row.index_status = "failed"
        row.updated_at = _utcnow()

        if not image_text:
            self._sync_image_children(row)

        kn = self.session.get(RagbaseKnowledge, row.knowledge_id)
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
            self.session.query(RagbaseChunkRevision)
            .filter_by(chunk_id=chunk_id)
            .order_by(RagbaseChunkRevision.revision)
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
            self.session.query(RagbaseChunkRevision)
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
            from ragbase.retrieve.indexing import delete_index_for_chunks
            from ragbase.store.db import RagbaseKnowledgeBase

            kb = self.session.get(RagbaseKnowledgeBase, row.knowledge_base_id)
            delete_index_for_chunks(self.session, [chunk_id], kb=kb)
        except Exception:  # noqa: BLE001
            pass
        row.deleted_at = _utcnow()
        row.is_enabled = False
        self.session.flush()

    def _sync_image_children(self, row: RagbaseChunk) -> None:
        """对照 syncEditedChunkImages：正文里删掉的图，对应子块停用而不是硬删。"""
        content_urls = _image_urls(row.content or "")
        by_parent = (
            self.session.query(RagbaseChunk)
            .filter_by(parent_chunk_id=row.id)
            .filter(RagbaseChunk.deleted_at.is_(None))
            .filter(RagbaseChunk.chunk_type.in_(list(_IMAGE_CHILD_TYPES)))
            .all()
        )
        children = list(by_parent)
        if not children:
            # 旧数据可能没挂 parent_chunk_id，按知识 + 图地址兜底
            legacy = (
                self.session.query(RagbaseChunk)
                .filter_by(knowledge_id=row.knowledge_id)
                .filter(RagbaseChunk.deleted_at.is_(None))
                .filter(RagbaseChunk.chunk_type.in_(list(_IMAGE_CHILD_TYPES)))
                .all()
            )
            known = content_urls | _image_urls(row.source_content or "")
            children = [ch for ch in legacy if _child_image_url(ch) in known]
        for ch in children:
            ref = _child_image_url(ch)
            if not ref:
                continue
            desired = bool(row.is_enabled) and ref in content_urls
            if ch.is_enabled == desired:
                continue
            ch.is_enabled = desired
            ch.updated_at = _utcnow()

    def _get(self, chunk_id: str) -> RagbaseChunk:
        row = (
            self.session.query(RagbaseChunk)
            .filter_by(id=chunk_id)
            .filter(RagbaseChunk.deleted_at.is_(None))
            .one_or_none()
        )
        if row is None:
            raise ValueError("chunk not found")
        return row

    def _to_dto(self, row: RagbaseChunk) -> Chunk:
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
        url = next(iter(added))
        raise ValueError(f"adding images to an existing chunk is not supported: {url}")


def _child_image_url(ch: RagbaseChunk) -> str:
    meta = ch.metadata_json or {}
    ref = str(meta.get("image_url") or meta.get("url") or "")
    if ref:
        return ref
    raw = meta.get("image_info")
    try:
        infos = json.loads(raw) if isinstance(raw, str) else raw
    except Exception:  # noqa: BLE001
        return ""
    if not isinstance(infos, list) or not infos:
        return ""
    first = infos[0] if isinstance(infos[0], dict) else {}
    return str(first.get("url") or first.get("image_url") or "")


def _write_image_text_field(row: RagbaseChunk, new_content: str) -> None:
    """对照官方：改 OCR/说明时回写 image_info 对应字段。"""
    meta = dict(row.metadata_json or {})
    raw = meta.get("image_info")
    try:
        infos = json.loads(raw) if isinstance(raw, str) else raw
    except Exception:  # noqa: BLE001
        infos = None
    if not isinstance(infos, list) or len(infos) != 1 or not isinstance(infos[0], dict):
        raise ValueError("image chunk must describe exactly one image")
    field = "ocr_text" if (row.chunk_type or "") == "image_ocr" else "caption"
    infos[0][field] = new_content
    meta["image_info"] = json.dumps(infos, ensure_ascii=False)
    meta["content_hash"] = hashlib.sha256(new_content.encode("utf-8")).hexdigest()
    row.metadata_json = meta
