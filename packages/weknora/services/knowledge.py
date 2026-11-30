from __future__ import annotations

from pathlib import Path

from sqlalchemy.orm import Session

from common.adapters import FileStore, LocalFileStore
from common.models import _utcnow
from weknora.docreader.parser import Parser
from weknora.services.util import bag_embedding, new_id, split_text
from weknora.store.db import WekChunk, WekKnowledge, WekKnowledgeBase
from weknora.types.models import Knowledge, ParseStatus


class KnowledgeService:
    """对齐 WeKnora Knowledge 服务：上传、解析、列表、重解析。"""

    def __init__(self, session: Session, file_store: FileStore | None = None):
        self.session = session
        self.file_store = file_store or LocalFileStore(Path("data/weknora_files"))
        self.parser = Parser()

    def CreateKnowledgeFromFile(
        self,
        knowledge_base_id: str,
        file_name: str,
        content: bytes,
        *,
        folder_path: str = "",
        channel: str = "web",
        title: str | None = None,
        parser_engine: str = "",
        creator_id: str = "",
    ) -> Knowledge:
        kb = self.session.get(WekKnowledgeBase, knowledge_base_id)
        if kb is None or kb.deleted_at is not None:
            raise ValueError("knowledge base not found")
        ext = Path(file_name).suffix.lstrip(".").lower() or "txt"
        kid = new_id()
        storage = self.file_store.save(f"{knowledge_base_id}/{kid}_{file_name}", content)
        row = WekKnowledge(
            id=kid,
            knowledge_base_id=knowledge_base_id,
            tenant_id=kb.tenant_id,
            type="file",
            title=title or Path(file_name).stem,
            file_name=file_name,
            file_type=ext,
            file_size=len(content),
            file_path=storage,
            folder_path=folder_path or "",
            channel=channel,
            parse_status=ParseStatus.PENDING,
            enable_status="enabled",
            source=file_name,
        )
        self.session.add(row)
        self.session.flush()
        return self._to_dto(row)

    def CreateManualKnowledge(
        self, knowledge_base_id: str, title: str, content: str, *, creator_id: str = ""
    ) -> Knowledge:
        data = content.encode("utf-8")
        kn = self.CreateKnowledgeFromFile(
            knowledge_base_id,
            f"{title or 'manual'}.md",
            data,
            channel="manual",
            title=title,
            creator_id=creator_id,
        )
        self.ProcessKnowledge(kn.id, parser_engine="")
        return self.GetKnowledge(kn.id)

    def GetKnowledge(self, knowledge_id: str) -> Knowledge:
        return self._to_dto(self._get(knowledge_id))

    def ListKnowledge(
        self, knowledge_base_id: str, *, folder_path: str | None = None
    ) -> list[Knowledge]:
        q = (
            self.session.query(WekKnowledge)
            .filter_by(knowledge_base_id=knowledge_base_id)
            .filter(WekKnowledge.deleted_at.is_(None))
        )
        if folder_path is not None:
            q = q.filter_by(folder_path=folder_path)
        return [self._to_dto(r) for r in q.order_by(WekKnowledge.created_at.desc()).all()]

    def ListKnowledgeFolders(self, knowledge_base_id: str) -> list[dict]:
        rows = (
            self.session.query(WekKnowledge.folder_path)
            .filter_by(knowledge_base_id=knowledge_base_id)
            .filter(WekKnowledge.deleted_at.is_(None))
            .distinct()
            .all()
        )
        folders = sorted({(r[0] or "") for r in rows})
        return [{"path": p or "", "name": p.split("/")[-1] if p else "/"} for p in folders]

    def DeleteKnowledge(self, knowledge_id: str) -> None:
        row = self._get(knowledge_id)
        row.deleted_at = _utcnow()
        row.parse_status = ParseStatus.DELETING
        self.session.query(WekChunk).filter_by(knowledge_id=knowledge_id).update(
            {"deleted_at": _utcnow()}
        )
        self.session.flush()

    def ProcessKnowledge(self, knowledge_id: str, *, parser_engine: str = "") -> Knowledge:
        row = self._get(knowledge_id)
        row.parse_status = ParseStatus.PROCESSING
        row.error_message = ""
        self.session.flush()
        try:
            raw = Path(row.file_path).read_bytes()
            doc = self.parser.parse_file(
                row.file_name, row.file_type, raw, parser_engine=parser_engine
            )
            # 清旧 chunks
            old = list(
                self.session.query(WekChunk)
                .filter_by(knowledge_id=row.id)
                .filter(WekChunk.deleted_at.is_(None))
                .all()
            )
            for c in old:
                c.deleted_at = _utcnow()
            cfg = {}
            kb = self.session.get(WekKnowledgeBase, row.knowledge_base_id)
            if kb and kb.chunking_config:
                cfg = kb.chunking_config
            size = int(cfg.get("chunk_size") or 400)
            overlap = int(cfg.get("chunk_overlap") or 40)
            pieces = split_text(doc.content, size=size, overlap=overlap)
            prev_id = ""
            chunk_ids = []
            for i, (start, end, content) in enumerate(pieces):
                cid = new_id()
                chunk_ids.append(cid)
                ch = WekChunk(
                    id=cid,
                    tenant_id=row.tenant_id,
                    knowledge_id=row.id,
                    knowledge_base_id=row.knowledge_base_id,
                    content=content,
                    source_content=content,
                    chunk_index=i,
                    start_at=start,
                    end_at=end,
                    pre_chunk_id=prev_id,
                    embedding=bag_embedding(content),
                    index_status="ready",
                )
                self.session.add(ch)
                if prev_id:
                    prev = self.session.get(WekChunk, prev_id)
                    if prev:
                        prev.next_chunk_id = cid
                prev_id = cid
            row.parse_status = ParseStatus.COMPLETED
            row.processed_at = _utcnow()
            row.updated_at = _utcnow()
            if doc.images:
                meta = dict(row.metadata_json or {})
                meta["image_count"] = len(doc.images)
                row.metadata_json = meta
        except Exception as exc:  # noqa: BLE001
            row.parse_status = ParseStatus.FAILED
            row.error_message = str(exc)
            row.updated_at = _utcnow()
        self.session.flush()
        return self._to_dto(row)

    def ReparseKnowledge(self, knowledge_id: str, *, parser_engine: str = "") -> Knowledge:
        return self.ProcessKnowledge(knowledge_id, parser_engine=parser_engine)

    def BatchReparseKnowledge(self, knowledge_ids: list[str]) -> list[Knowledge]:
        return [self.ReparseKnowledge(kid) for kid in knowledge_ids]

    def _get(self, knowledge_id: str) -> WekKnowledge:
        row = (
            self.session.query(WekKnowledge)
            .filter_by(id=knowledge_id)
            .filter(WekKnowledge.deleted_at.is_(None))
            .one_or_none()
        )
        if row is None:
            raise ValueError("knowledge not found")
        return row

    def _to_dto(self, row: WekKnowledge) -> Knowledge:
        return Knowledge(
            id=row.id,
            knowledge_base_id=row.knowledge_base_id,
            title=row.title,
            type=row.type,
            parse_status=row.parse_status,
            enable_status=row.enable_status,
            file_name=row.file_name,
            file_type=row.file_type,
            file_size=row.file_size,
            file_path=row.file_path,
            folder_path=row.folder_path,
            source=row.source,
            channel=row.channel,
            description=row.description,
            error_message=row.error_message,
            tenant_id=row.tenant_id,
            metadata=row.metadata_json or {},
            custom_metadata=row.custom_metadata or {},
            created_at=row.created_at,
            updated_at=row.updated_at,
            processed_at=row.processed_at,
        )
