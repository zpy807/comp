from __future__ import annotations

import difflib
from pathlib import Path

from sqlalchemy.orm import Session

from common.adapters import FileStore, LocalFileStore
from common.models import AuditEvent, _utcnow
from common.platform_models import (
    IndexJob,
    KbChunk,
    KbChunkVersion,
    KbDocument,
    KbFolder,
    KnowledgeBase,
)
from ingest.registry import ParserRegistry


def _bag_embedding(text: str, dim: int = 64) -> list[float]:
    """无外网简易向量：字符 hash 袋，便于本地混合检索演示。"""
    vec = [0.0] * dim
    for ch in text.lower():
        vec[hash(ch) % dim] += 1.0
    norm = sum(x * x for x in vec) ** 0.5 or 1.0
    return [x / norm for x in vec]


def _cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


class KnowledgeService:
    def __init__(self, session: Session, file_store: FileStore | None = None):
        self.session = session
        self.file_store = file_store or LocalFileStore(Path("data/files"))
        self.parsers = ParserRegistry()

    def create_kb(
        self,
        code: str,
        name: str,
        *,
        scene_id: int | None = None,
        description: str = "",
        kb_type: str = "document",
        created_by: str = "system",
    ) -> KnowledgeBase:
        kb = KnowledgeBase(
            code=code,
            name=name,
            scene_id=scene_id,
            description=description,
            kb_type=kb_type,
            created_by=created_by,
        )
        self.session.add(kb)
        self.session.flush()
        self._audit(created_by, "kb_create", {"kb_id": kb.id, "code": code})
        return kb

    def list_kbs(self) -> list[KnowledgeBase]:
        return list(self.session.query(KnowledgeBase).order_by(KnowledgeBase.id).all())

    def get_kb(self, kb_id: int) -> KnowledgeBase:
        kb = self.session.get(KnowledgeBase, kb_id)
        if kb is None:
            raise ValueError("knowledge base not found")
        return kb

    def add_folder(self, kb_id: int, name: str, parent_id: int | None = None) -> KbFolder:
        parent_path = "/"
        if parent_id:
            parent = self.session.get(KbFolder, parent_id)
            if parent:
                parent_path = parent.path.rstrip("/") + "/" + parent.name
        folder = KbFolder(kb_id=kb_id, parent_id=parent_id, name=name, path=parent_path)
        self.session.add(folder)
        self.session.flush()
        return folder

    def import_document(
        self,
        kb_id: int,
        path: Path,
        *,
        title: str | None = None,
        folder_id: int | None = None,
        tags: list[str] | None = None,
        actor: str = "system",
    ) -> KbDocument:
        self.get_kb(kb_id)
        raw = path.read_bytes()
        storage = self.file_store.save(f"kb_{kb_id}/{path.name}", raw)
        doc = KbDocument(
            kb_id=kb_id,
            folder_id=folder_id,
            title=title or path.stem,
            filename=path.name,
            storage_path=storage,
            mime=path.suffix.lower().lstrip(".") or "txt",
            status="uploaded",
            tags=tags or [],
        )
        self.session.add(doc)
        self.session.flush()
        self._audit(actor, "kb_document_import", {"kb_id": kb_id, "document_id": doc.id})
        return doc

    def process_document(self, document_id: int, actor: str = "system") -> IndexJob:
        from pipeline.service import ParsePipeline

        return ParsePipeline(self.session, self.file_store).process_document(
            document_id, actor=actor
        )

    def retry_document(self, document_id: int, actor: str = "system") -> IndexJob:
        doc = self.session.get(KbDocument, document_id)
        if doc is None:
            raise ValueError("document not found")
        return self.process_document(document_id, actor=actor)

    def get_document(self, document_id: int) -> KbDocument:
        doc = self.session.get(KbDocument, document_id)
        if doc is None:
            raise ValueError("document not found")
        return doc

    def move_document(self, document_id: int, folder_id: int | None, actor: str) -> KbDocument:
        doc = self.get_document(document_id)
        doc.folder_id = folder_id
        self._audit(actor, "kb_document_move", {"document_id": document_id, "folder_id": folder_id})
        self.session.flush()
        return doc

    def batch_reprocess(self, document_ids: list[int], actor: str) -> list[IndexJob]:
        return [self.process_document(did, actor=actor) for did in document_ids]

    def list_chunk_versions(self, chunk_id: int) -> list[KbChunkVersion]:
        return list(
            self.session.query(KbChunkVersion)
            .filter_by(chunk_id=chunk_id)
            .order_by(KbChunkVersion.version)
            .all()
        )

    def latest_job(self, document_id: int) -> IndexJob | None:
        return (
            self.session.query(IndexJob)
            .filter_by(document_id=document_id)
            .order_by(IndexJob.id.desc())
            .first()
        )

    def document_summary(self, kb_id: int) -> dict:
        docs = self.list_documents(kb_id)
        counts: dict[str, int] = {}
        for d in docs:
            counts[d.status] = counts.get(d.status, 0) + 1
        return {"total": len(docs), "by_status": counts}

    def get_chunk(self, chunk_id: int) -> KbChunk:
        chunk = self.session.get(KbChunk, chunk_id)
        if chunk is None:
            raise ValueError("chunk not found")
        return chunk

    def apply_chunk_edit(
        self, chunk_id: int, new_content: str, editor: str, note: str = ""
    ) -> KbChunk:
        chunk = self.get_chunk(chunk_id)
        chunk.version += 1
        chunk.content = new_content
        chunk.embedding = _bag_embedding(new_content)
        chunk.updated_at = _utcnow()
        self.session.add(
            KbChunkVersion(
                chunk_id=chunk.id,
                version=chunk.version,
                content=new_content,
                editor=editor,
                note=note,
            )
        )
        self._audit(editor, "kb_chunk_edit", {"chunk_id": chunk_id, "version": chunk.version})
        self.session.flush()
        return chunk

    def rollback_chunk(self, chunk_id: int, to_version: int, editor: str) -> KbChunk:
        ver = (
            self.session.query(KbChunkVersion)
            .filter_by(chunk_id=chunk_id, version=to_version)
            .one_or_none()
        )
        if ver is None:
            raise ValueError("version not found")
        return self.apply_chunk_edit(chunk_id, ver.content, editor=editor, note=f"rollback to v{to_version}")

    def chunk_diff(self, chunk_id: int, from_version: int, to_version: int) -> str:
        a = (
            self.session.query(KbChunkVersion)
            .filter_by(chunk_id=chunk_id, version=from_version)
            .one_or_none()
        )
        b = (
            self.session.query(KbChunkVersion)
            .filter_by(chunk_id=chunk_id, version=to_version)
            .one_or_none()
        )
        if a is None or b is None:
            raise ValueError("version not found")
        return "\n".join(
            difflib.unified_diff(
                a.content.splitlines(),
                b.content.splitlines(),
                fromfile=f"v{from_version}",
                tofile=f"v{to_version}",
                lineterm="",
            )
        )

    def list_documents(self, kb_id: int) -> list[KbDocument]:
        return list(
            self.session.query(KbDocument)
            .filter_by(kb_id=kb_id)
            .order_by(KbDocument.id.desc())
            .all()
        )

    def list_folders(self, kb_id: int) -> list[KbFolder]:
        return list(self.session.query(KbFolder).filter_by(kb_id=kb_id).order_by(KbFolder.id).all())

    def list_chunks(self, kb_id: int, document_id: int | None = None) -> list[KbChunk]:
        q = self.session.query(KbChunk).filter_by(kb_id=kb_id)
        if document_id is not None:
            q = q.filter_by(document_id=document_id)
        return list(q.order_by(KbChunk.ordinal).all())

    def import_bytes(
        self,
        kb_id: int,
        filename: str,
        data: bytes,
        *,
        title: str | None = None,
        folder_id: int | None = None,
        tags: list[str] | None = None,
        actor: str = "system",
    ) -> KbDocument:
        self.get_kb(kb_id)
        storage = self.file_store.save(f"kb_{kb_id}/{filename}", data)
        ext = Path(filename).suffix.lstrip(".").lower() or "txt"
        doc = KbDocument(
            kb_id=kb_id,
            folder_id=folder_id,
            title=title or Path(filename).stem,
            filename=filename,
            storage_path=storage,
            mime=ext,
            status="uploaded",
            tags=tags or [],
        )
        self.session.add(doc)
        self.session.flush()
        self._audit(actor, "kb_document_upload", {"kb_id": kb_id, "document_id": doc.id})
        return doc

    @staticmethod
    def _split(text: str, size: int = 400, overlap: int = 40) -> list[tuple[int, int, str]]:
        text = text.replace("\r\n", "\n").strip()
        if not text:
            return []
        out: list[tuple[int, int, str]] = []
        i = 0
        n = len(text)
        while i < n:
            j = min(i + size, n)
            out.append((i, j, text[i:j]))
            if j >= n:
                break
            i = max(j - overlap, i + 1)
        return out

    def _audit(self, actor: str, action: str, detail: dict) -> None:
        self.session.add(AuditEvent(actor=actor, action=action, detail=detail))
