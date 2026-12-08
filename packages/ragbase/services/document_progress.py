"""系统管理：文档解析进度列表/详情（对齐 Ragbase runtime documents）。"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from ragbase.store.db import RagbaseKnowledge, RagbaseKnowledgeBase, RagbaseKnowledgeSpan, RagbaseTaskDeadLetter
from ragbase.types.models import ParseStatus

_UNFINISHED = {
    ParseStatus.PENDING,
    ParseStatus.PROCESSING,
    ParseStatus.FINALIZING,
}
_FAILED = {ParseStatus.FAILED}
_COMPLETED = {ParseStatus.COMPLETED, ParseStatus.CANCELLED}


class DocumentProgressService:
    def __init__(self, session: Session):
        self.session = session

    def List(
        self,
        *,
        page: int = 1,
        page_size: int = 20,
        status: str = "all",
        search: str = "",
        kb_id: str = "",
    ) -> dict[str, Any]:
        page = max(1, int(page or 1))
        page_size = max(1, min(int(page_size or 20), 100))
        q = self.session.query(RagbaseKnowledge).filter(RagbaseKnowledge.deleted_at.is_(None))
        if kb_id:
            q = q.filter(RagbaseKnowledge.knowledge_base_id == kb_id)
        if search:
            like = f"%{search.strip()}%"
            q = q.filter(
                (RagbaseKnowledge.title.ilike(like))
                | (RagbaseKnowledge.file_name.ilike(like))
                | (RagbaseKnowledge.id.ilike(like))
            )
        status = (status or "all").lower()
        if status == "unfinished":
            q = q.filter(RagbaseKnowledge.parse_status.in_(list(_UNFINISHED)))
        elif status == "failed":
            q = q.filter(RagbaseKnowledge.parse_status.in_(list(_FAILED)))
        elif status == "completed":
            q = q.filter(RagbaseKnowledge.parse_status.in_(list(_COMPLETED)))
        total = q.count()
        rows = (
            q.order_by(RagbaseKnowledge.updated_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
            .all()
        )
        kb_names = self._kb_names({r.knowledge_base_id for r in rows})
        docs = [self._to_progress(r, kb_names.get(r.knowledge_base_id, "")) for r in rows]
        return {
            "documents": docs,
            "total": total,
            "page": page,
            "page_size": page_size,
        }

    def Get(self, knowledge_id: str) -> dict[str, Any]:
        row = (
            self.session.query(RagbaseKnowledge)
            .filter_by(id=knowledge_id)
            .filter(RagbaseKnowledge.deleted_at.is_(None))
            .first()
        )
        if row is None:
            raise ValueError("knowledge not found")
        kb_name = self._kb_names({row.knowledge_base_id}).get(row.knowledge_base_id, "")
        failures = (
            self.session.query(RagbaseTaskDeadLetter)
            .filter(
                (RagbaseTaskDeadLetter.scope_id == knowledge_id)
                | (
                    (RagbaseTaskDeadLetter.scope == "knowledge")
                    & (RagbaseTaskDeadLetter.scope_id == knowledge_id)
                )
            )
            .order_by(RagbaseTaskDeadLetter.id.desc())
            .limit(50)
            .all()
        )
        return {
            "document": self._to_progress(row, kb_name),
            "failures": [
                {
                    "id": f.id,
                    "task_type": f.task_type,
                    "last_error": f.last_error or "",
                    "fail_count": 1,
                    "failed_at": f.created_at.isoformat() if f.created_at else "",
                }
                for f in failures
            ],
            "has_more_failures": len(failures) >= 50,
        }

    def _kb_names(self, ids: set[str]) -> dict[str, str]:
        if not ids:
            return {}
        rows = (
            self.session.query(RagbaseKnowledgeBase)
            .filter(RagbaseKnowledgeBase.id.in_(list(ids)))
            .all()
        )
        return {r.id: r.name for r in rows}

    def _to_progress(self, row: RagbaseKnowledge, kb_name: str) -> dict[str, Any]:
        spans = (
            self.session.query(RagbaseKnowledgeSpan)
            .filter_by(knowledge_id=row.id)
            .order_by(RagbaseKnowledgeSpan.started_at)
            .all()
        )
        attempt_ids = []
        for s in spans:
            if s.attempt_id and s.attempt_id not in attempt_ids:
                attempt_ids.append(s.attempt_id)
        attempt = len(attempt_ids) or 1
        from ragbase.services.knowledge import _official_stage_name

        stages = []
        latest_attempt = attempt_ids[-1] if attempt_ids else ""
        for s in spans:
            if latest_attempt and s.attempt_id != latest_attempt:
                continue
            stages.append(
                {
                    "name": _official_stage_name(s.stage),
                    "status": self._map_status(s.status),
                    "error_code": "",
                    "finished_at": s.ended_at.isoformat() if s.ended_at else None,
                }
            )
        parse = (row.parse_status or "").lower()
        wiki_meta = (row.metadata_json or {}).get("wiki") if isinstance(row.metadata_json, dict) else {}
        wiki_status = str((wiki_meta or {}).get("status") or "none")
        fail_count = (
            self.session.query(RagbaseTaskDeadLetter)
            .filter(RagbaseTaskDeadLetter.scope_id == row.id)
            .count()
        )
        can_start = parse in _COMPLETED or parse in _FAILED
        return {
            "id": row.id,
            "tenant_id": row.tenant_id or 0,
            "knowledge_base_id": row.knowledge_base_id,
            "knowledge_base_name": kb_name,
            "title": row.title or row.file_name or row.id,
            "parse_status": parse,
            "ingestion_status": "completed" if parse == ParseStatus.COMPLETED else parse,
            "attempt": attempt,
            "wiki_status": wiki_status,
            "wiki_pending": int((wiki_meta or {}).get("pending") or 0),
            "wiki_retries": int((wiki_meta or {}).get("retries") or 0),
            "failure_count": int(fail_count),
            "can_start": can_start,
            "stages": stages,
            "updated_at": row.updated_at.isoformat() if row.updated_at else "",
        }

    @staticmethod
    def _map_status(status: str) -> str:
        s = (status or "").lower()
        if s in {"success", "done", "completed"}:
            return "completed"
        if s in {"failed", "error"}:
            return "failed"
        if s in {"running", "processing"}:
            return "running"
        if s in {"pending", "queued"}:
            return "pending"
        return s or "pending"
