from __future__ import annotations

from sqlalchemy.orm import Session

from retrieve.service import RetrieveService


class KnowledgeStoreAdapter:
    """给审核流水线用的 KnowledgeStore 协议实现：只检索补证据。"""

    def __init__(self, session: Session):
        self.retrieve = RetrieveService(session)

    def search(self, scene_code: str, query: str, limit: int = 5) -> list[dict]:
        hits = self.retrieve.search(query=query, scene_code=scene_code, limit=limit)
        return [
            {
                "text": h["content"],
                "meta": {
                    "kb_id": h["kb_id"],
                    "document_id": h["document_id"],
                    "chunk_id": h["chunk_id"],
                    "score": h["score"],
                    "citation": h["citation"],
                },
            }
            for h in hits
        ]
