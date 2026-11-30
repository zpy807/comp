"""异步解析入库流水线：queued → parsing → chunking → indexing → done/failed。"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy.orm import Session

from common.adapters import FileStore, LocalFileStore
from common.models import AuditEvent, _utcnow
from common.platform_models import IndexJob, KbChunk, KbChunkVersion, KbDocument
from ingest.registry import ParserEngineRegistry
from knowledge.service import _bag_embedding


class ParsePipeline:
    def __init__(self, session: Session, file_store: FileStore | None = None):
        self.session = session
        self.file_store = file_store or LocalFileStore(Path("data/files"))
        self.parsers = ParserEngineRegistry()

    def enqueue(self, document_id: int, actor: str = "system") -> IndexJob:
        doc = self.session.get(KbDocument, document_id)
        if doc is None:
            raise ValueError("document not found")
        job = IndexJob(
            kb_id=doc.kb_id,
            document_id=doc.id,
            status="queued",
            stage="queued",
            progress=0,
            message="等待解析",
        )
        doc.status = "uploaded"
        doc.error_message = ""
        self.session.add(job)
        self.session.flush()
        self.session.add(
            AuditEvent(
                actor=actor,
                action="parse_enqueue",
                detail={"document_id": document_id, "job_id": job.id},
            )
        )
        return job

    def run_job(self, job_id: int, actor: str = "system") -> IndexJob:
        job = self.session.get(IndexJob, job_id)
        if job is None:
            raise ValueError("job not found")
        doc = self.session.get(KbDocument, job.document_id)
        if doc is None:
            raise ValueError("document not found")

        try:
            self._set(job, doc, "parsing", 15, "解析正文")
            path = Path(doc.storage_path)
            if not path.is_file():
                raise FileNotFoundError(f"missing file: {doc.storage_path}")
            text = self.parsers.parse_file(path, hint_ext=doc.mime)

            self._set(job, doc, "chunking", 45, "切分片段")
            old = list(self.session.query(KbChunk).filter_by(document_id=doc.id).all())
            for c in old:
                self.session.query(KbChunkVersion).filter_by(chunk_id=c.id).delete()
                self.session.delete(c)
            self.session.flush()

            chunks = self._split(text)
            self._set(job, doc, "indexing", 70, f"写入索引 chunks={len(chunks)}")
            for i, (start, end, content) in enumerate(chunks):
                chunk = KbChunk(
                    kb_id=doc.kb_id,
                    document_id=doc.id,
                    ordinal=i,
                    content=content,
                    version=1,
                    start_offset=start,
                    end_offset=end,
                    embedding=_bag_embedding(content),
                )
                self.session.add(chunk)
                self.session.flush()
                self.session.add(
                    KbChunkVersion(
                        chunk_id=chunk.id,
                        version=1,
                        content=content,
                        editor=actor,
                        note="pipeline",
                    )
                )

            doc.status = "indexed"
            doc.error_message = ""
            job.status = "done"
            job.stage = "done"
            job.progress = 100
            job.message = f"chunks={len(chunks)}"
            job.finished_at = _utcnow()
            self.session.add(
                AuditEvent(
                    actor=actor,
                    action="parse_done",
                    detail={"document_id": doc.id, "job_id": job.id, "chunks": len(chunks)},
                )
            )
        except Exception as exc:  # noqa: BLE001
            doc.status = "failed"
            doc.error_message = str(exc)
            doc.retry_count = int(doc.retry_count or 0) + 1
            job.status = "failed"
            job.stage = "failed"
            job.message = str(exc)
            job.finished_at = _utcnow()
        self.session.flush()
        return job

    def process_document(self, document_id: int, actor: str = "system") -> IndexJob:
        job = self.enqueue(document_id, actor=actor)
        return self.run_job(job.id, actor=actor)

    def list_jobs(self, kb_id: int | None = None, limit: int = 40) -> list[IndexJob]:
        q = self.session.query(IndexJob)
        if kb_id is not None:
            q = q.filter_by(kb_id=kb_id)
        return list(q.order_by(IndexJob.id.desc()).limit(limit).all())

    def get_job(self, job_id: int) -> IndexJob:
        job = self.session.get(IndexJob, job_id)
        if job is None:
            raise ValueError("job not found")
        return job

    def _set(self, job: IndexJob, doc: KbDocument, stage: str, progress: int, message: str) -> None:
        job.status = stage if stage not in ("done", "failed") else job.status
        job.stage = stage
        job.progress = progress
        job.message = message
        doc.status = "parsing" if stage in ("parsing", "chunking", "indexing") else doc.status
        if stage == "parsing":
            doc.status = "parsing"
        elif stage == "chunking":
            doc.status = "parsed"
        elif stage == "indexing":
            doc.status = "indexing"
        self.session.flush()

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
