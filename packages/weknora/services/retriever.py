from __future__ import annotations

from sqlalchemy.orm import Session

from weknora.services.util import bag_embedding, bm25_scores, cosine, rrf
from weknora.store.db import WekChunk, WekKnowledge
from weknora.types.models import MatchType, SearchParams, SearchResult


class HybridSearchService:
    """对齐 WeKnora HybridSearch：向量 + 关键词，RRF 融合。"""

    def __init__(self, session: Session):
        self.session = session

    def HybridSearch(self, knowledge_base_id: str, params: SearchParams) -> list[SearchResult]:
        if not (params.query_text or "").strip() and not params.query_embedding:
            raise ValueError("query_text is required")

        kb_ids = params.knowledge_base_ids or [knowledge_base_id]
        q = (
            self.session.query(WekChunk)
            .filter(WekChunk.knowledge_base_id.in_(kb_ids))
            .filter(WekChunk.deleted_at.is_(None))
            .filter_by(is_enabled=True)
        )
        if params.knowledge_ids:
            q = q.filter(WekChunk.knowledge_id.in_(params.knowledge_ids))
        chunks = list(q.all())
        if not chunks:
            return []

        limit = params.match_count or 5
        if limit > 30:
            limit = 30

        contents = [c.content for c in chunks]
        q_emb = params.query_embedding or bag_embedding(params.query_text)

        keyword_ranks: list[str] = []
        vector_ranks: list[str] = []
        keyword_scores = [0.0] * len(chunks)
        vector_scores = [0.0] * len(chunks)

        if not params.disable_keywords_match:
            keyword_scores = bm25_scores(params.query_text, contents)
            order = sorted(range(len(chunks)), key=lambda i: keyword_scores[i], reverse=True)
            keyword_ranks = [
                chunks[i].id
                for i in order
                if keyword_scores[i] >= params.keyword_threshold
            ]

        if not params.disable_vector_match:
            for i, ch in enumerate(chunks):
                emb = ch.embedding or bag_embedding(ch.content)
                vector_scores[i] = cosine(list(q_emb), emb) if emb else 0.0
            order = sorted(range(len(chunks)), key=lambda i: vector_scores[i], reverse=True)
            vector_ranks = [
                chunks[i].id
                for i in order
                if vector_scores[i] >= params.vector_threshold
            ]

        lists = []
        if keyword_ranks:
            lists.append(keyword_ranks)
        if vector_ranks:
            lists.append(vector_ranks)
        if not lists:
            return []

        fused = rrf(lists)
        # 子串命中加分
        q_lower = (params.query_text or "").lower()
        by_id = {c.id: c for c in chunks}
        for cid in list(fused):
            if q_lower and q_lower in (by_id[cid].content or "").lower():
                fused[cid] += 0.05

        ranked = sorted(fused.items(), key=lambda x: x[1], reverse=True)[:limit]
        results: list[SearchResult] = []
        for cid, score in ranked:
            ch = by_id[cid]
            kn = self.session.get(WekKnowledge, ch.knowledge_id)
            idx = next(i for i, c in enumerate(chunks) if c.id == cid)
            if keyword_scores[idx] >= vector_scores[idx] and keyword_scores[idx] > 0:
                match_type = MatchType.KEYWORD
            elif vector_scores[idx] > 0:
                match_type = MatchType.VECTOR
            else:
                match_type = MatchType.HYBRID
            results.append(
                SearchResult(
                    id=ch.id,
                    content=ch.content,
                    knowledge_id=ch.knowledge_id,
                    knowledge_base_id=ch.knowledge_base_id,
                    score=round(score, 6),
                    match_type=int(match_type),
                    chunk_index=ch.chunk_index,
                    knowledge_title=kn.title if kn else "",
                    knowledge_filename=kn.file_name if kn else "",
                    knowledge_source=kn.source if kn else "",
                    knowledge_channel=kn.channel if kn else "web",
                    start_at=ch.start_at,
                    end_at=ch.end_at,
                    seq=ch.chunk_index,
                    chunk_type=ch.chunk_type,
                    parent_chunk_id=ch.parent_chunk_id,
                )
            )
        return results
