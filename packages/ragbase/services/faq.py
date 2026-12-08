"""对齐 Ragbase FAQ 库条目：以 faq 类型 chunk 存储（单标签在 metadata.tag_id）。"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from common.models import _utcnow
from ragbase.services.util import bag_embedding, new_id
from ragbase.store.db import RagbaseChunk, RagbaseKnowledge, RagbaseKnowledgeBase


class FAQService:
    def __init__(self, session: Session):
        self.session = session

    def _require_faq_kb(self, kb_id: str) -> RagbaseKnowledgeBase:
        kb = (
            self.session.query(RagbaseKnowledgeBase)
            .filter_by(id=kb_id)
            .filter(RagbaseKnowledgeBase.deleted_at.is_(None))
            .one_or_none()
        )
        if kb is None:
            raise ValueError("knowledge base not found")
        if kb.type != "faq":
            raise ValueError("knowledge base is not faq type")
        return kb

    def _ensure_container(self, kb: RagbaseKnowledgeBase) -> RagbaseKnowledge:
        row = (
            self.session.query(RagbaseKnowledge)
            .filter_by(knowledge_base_id=kb.id, type="faq")
            .filter(RagbaseKnowledge.deleted_at.is_(None))
            .order_by(RagbaseKnowledge.created_at)
            .first()
        )
        if row:
            return row
        row = RagbaseKnowledge(
            id=new_id(),
            tenant_id=kb.tenant_id,
            knowledge_base_id=kb.id,
            type="faq",
            title="FAQ",
            file_name="faq",
            file_type="faq",
            parse_status="completed",
            enable_status="enabled",
            channel="web",
            source="faq",
        )
        self.session.add(row)
        self.session.flush()
        return row

    def ListEntries(
        self,
        kb_id: str,
        *,
        keyword: str = "",
        page: int = 1,
        page_size: int = 50,
        tag_id: str = "",
    ) -> tuple[list[dict[str, Any]], int]:
        self._require_faq_kb(kb_id)
        q = (
            self.session.query(RagbaseChunk)
            .filter_by(knowledge_base_id=kb_id, chunk_type="faq")
            .filter(RagbaseChunk.deleted_at.is_(None))
            .order_by(RagbaseChunk.chunk_index, RagbaseChunk.created_at)
        )
        rows = q.all()
        items = []
        for r in rows:
            meta = r.metadata_json or {}
            question = meta.get("question") or ""
            answer = meta.get("answer") or r.content
            if keyword:
                blob = f"{question} {answer}".lower()
                if keyword.lower() not in blob:
                    continue
            if tag_id and meta.get("tag_id") != tag_id:
                continue
            items.append(self._to_dict(r))
        total = len(items)
        page = max(1, page)
        page_size = max(1, min(page_size, 200))
        start = (page - 1) * page_size
        return items[start : start + page_size], total

    def CreateEntry(
        self,
        kb_id: str,
        *,
        question: str,
        answer: str,
        tag_id: str = "",
        standard_answer: str = "",
        negative_questions: list[str] | None = None,
    ) -> dict[str, Any]:
        kb = self._require_faq_kb(kb_id)
        if not (question or "").strip():
            raise ValueError("question is required")
        container = self._ensure_container(kb)
        content = f"Q: {question.strip()}\nA: {(answer or '').strip()}"
        cfg = kb.faq_config or {}
        index_mode = cfg.get("index_mode") or "question_answer"
        embed_text = question.strip() if index_mode == "question_only" else content
        row = RagbaseChunk(
            id=new_id(),
            tenant_id=kb.tenant_id,
            knowledge_id=container.id,
            knowledge_base_id=kb.id,
            content=content,
            source_content=content,
            chunk_type="faq",
            chunk_index=self._next_index(kb.id),
            embedding=bag_embedding(embed_text),
            index_status="ready",
            metadata_json={
                "question": question.strip(),
                "answer": (answer or "").strip(),
                "standard_answer": standard_answer or (answer or "").strip(),
                "negative_questions": negative_questions or [],
                "tag_id": tag_id or "",
            },
        )
        self.session.add(row)
        self.session.flush()
        return self._to_dict(row)

    def UpdateEntry(self, kb_id: str, entry_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        kb = self._require_faq_kb(kb_id)
        row = self._get_entry(kb_id, entry_id)
        meta = dict(row.metadata_json or {})
        if "question" in patch and patch["question"] is not None:
            meta["question"] = str(patch["question"]).strip()
        if "answer" in patch and patch["answer"] is not None:
            meta["answer"] = str(patch["answer"]).strip()
            meta["standard_answer"] = meta.get("standard_answer") or meta["answer"]
        if "standard_answer" in patch and patch["standard_answer"] is not None:
            meta["standard_answer"] = str(patch["standard_answer"]).strip()
        if "tag_id" in patch:
            meta["tag_id"] = patch.get("tag_id") or ""
        if "negative_questions" in patch and patch["negative_questions"] is not None:
            meta["negative_questions"] = list(patch["negative_questions"] or [])
        content = f"Q: {meta.get('question','')}\nA: {meta.get('answer','')}"
        row.content = content
        row.metadata_json = meta
        cfg = kb.faq_config or {}
        index_mode = cfg.get("index_mode") or "question_answer"
        embed_text = meta.get("question") if index_mode == "question_only" else content
        row.embedding = bag_embedding(embed_text or content)
        row.updated_at = _utcnow()
        self.session.flush()
        return self._to_dict(row)

    def DeleteEntries(self, kb_id: str, ids: list[str]) -> dict[str, Any]:
        self._require_faq_kb(kb_id)
        deleted = 0
        for eid in ids or []:
            row = (
                self.session.query(RagbaseChunk)
                .filter_by(id=eid, knowledge_base_id=kb_id, chunk_type="faq")
                .filter(RagbaseChunk.deleted_at.is_(None))
                .one_or_none()
            )
            if row is None:
                continue
            row.deleted_at = _utcnow()
            row.is_enabled = False
            deleted += 1
        self.session.flush()
        return {"deleted": deleted}

    def SetEntriesTag(self, kb_id: str, ids: list[str], tag_id: str) -> int:
        self._require_faq_kb(kb_id)
        n = 0
        for eid in ids or []:
            row = self._get_entry(kb_id, eid)
            meta = dict(row.metadata_json or {})
            meta["tag_id"] = tag_id or ""
            row.metadata_json = meta
            row.updated_at = _utcnow()
            n += 1
        self.session.flush()
        return n

    def Search(
        self, kb_id: str, query_text: str, *, match_count: int = 5
    ) -> list[dict[str, Any]]:
        self._require_faq_kb(kb_id)
        entries, _ = self.ListEntries(kb_id, page=1, page_size=10000)
        q = (query_text or "").strip().lower()
        if not q:
            return []
        scored = []
        for e in entries:
            blob = f"{e.get('question','')} {e.get('answer','')}".lower()
            score = 0.0
            if q in blob:
                score += 1.0
            # 负例过滤：命中 negative_questions 则降权
            for neg in e.get("negative_questions") or []:
                if str(neg).lower() in q or q in str(neg).lower():
                    score -= 0.5
            if score > 0:
                scored.append((score, e))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [e for _, e in scored[: max(1, match_count)]]

    def _next_index(self, kb_id: str) -> int:
        row = (
            self.session.query(RagbaseChunk)
            .filter_by(knowledge_base_id=kb_id, chunk_type="faq")
            .order_by(RagbaseChunk.chunk_index.desc())
            .first()
        )
        return (row.chunk_index + 1) if row else 0

    def _get_entry(self, kb_id: str, entry_id: str) -> RagbaseChunk:
        row = (
            self.session.query(RagbaseChunk)
            .filter_by(id=entry_id, knowledge_base_id=kb_id, chunk_type="faq")
            .filter(RagbaseChunk.deleted_at.is_(None))
            .one_or_none()
        )
        if row is None:
            raise ValueError("faq entry not found")
        return row

    def _to_dict(self, row: RagbaseChunk) -> dict[str, Any]:
        meta = row.metadata_json or {}
        return {
            "id": row.id,
            "knowledge_base_id": row.knowledge_base_id,
            "knowledge_id": row.knowledge_id,
            "question": meta.get("question") or "",
            "answer": meta.get("answer") or "",
            "standard_answer": meta.get("standard_answer") or meta.get("answer") or "",
            "negative_questions": meta.get("negative_questions") or [],
            "tag_id": meta.get("tag_id") or "",
            "is_enabled": row.is_enabled,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        }
