"""混合检索：BM25 关键词 + 本地向量，RRF 融合。"""

from __future__ import annotations

import math
import re
from collections import Counter

from sqlalchemy.orm import Session

from common.platform_models import KbChunk, KbDocument, KnowledgeBase
from knowledge.service import _bag_embedding, _cosine

_TOKEN = re.compile(r"[\w\u4e00-\u9fff]+", re.UNICODE)


def _tokenize(text: str) -> list[str]:
    return [t.lower() for t in _TOKEN.findall(text or "")]


def _bm25_scores(query: str, docs: list[str], k1: float = 1.5, b: float = 0.75) -> list[float]:
    q_terms = _tokenize(query)
    if not q_terms or not docs:
        return [0.0] * len(docs)
    tokenized = [_tokenize(d) for d in docs]
    N = len(tokenized)
    avgdl = sum(len(t) for t in tokenized) / N
    df: Counter[str] = Counter()
    for toks in tokenized:
        for term in set(toks):
            df[term] += 1
    scores = []
    for toks in tokenized:
        tf = Counter(toks)
        dl = len(toks) or 1
        s = 0.0
        for term in q_terms:
            if term not in tf:
                continue
            n_q = df.get(term, 0) or 1
            idf = math.log(1 + (N - n_q + 0.5) / (n_q + 0.5))
            freq = tf[term]
            s += idf * (freq * (k1 + 1)) / (freq + k1 * (1 - b + b * dl / avgdl))
        scores.append(s)
    return scores


def _rrf(rank_lists: list[list[int]], k: int = 60) -> dict[int, float]:
    """rank_lists: 每个列表是 chunk_id 按相关性从高到低。"""
    scores: dict[int, float] = {}
    for ranks in rank_lists:
        for i, cid in enumerate(ranks):
            scores[cid] = scores.get(cid, 0.0) + 1.0 / (k + i + 1)
    return scores


class RetrieveService:
    def __init__(self, session: Session):
        self.session = session

    def search(
        self,
        query: str,
        *,
        kb_id: int | None = None,
        scene_code: str | None = None,
        limit: int = 5,
    ) -> list[dict]:
        q = self.session.query(KbChunk)
        if kb_id is not None:
            q = q.filter(KbChunk.kb_id == kb_id)
        elif scene_code:
            kb_ids = [
                kb.id
                for kb in self.session.query(KnowledgeBase).all()
                if self._kb_matches_scene(kb, scene_code)
            ]
            if not kb_ids:
                return []
            q = q.filter(KbChunk.kb_id.in_(kb_ids))

        chunks = list(q.all())
        if not chunks or not (query or "").strip():
            return []

        contents = [c.content for c in chunks]
        bm25 = _bm25_scores(query, contents)
        q_emb = _bag_embedding(query)

        bm25_order = sorted(range(len(chunks)), key=lambda i: bm25[i], reverse=True)
        vec_scores = []
        for ch in chunks:
            emb = ch.embedding or _bag_embedding(ch.content)
            vec_scores.append(_cosine(q_emb, emb) if emb else 0.0)
        vec_order = sorted(range(len(chunks)), key=lambda i: vec_scores[i], reverse=True)

        rrf = _rrf(
            [
                [chunks[i].id for i in bm25_order if bm25[i] > 0 or True],
                [chunks[i].id for i in vec_order],
            ]
        )
        # 关键词子串额外加分
        q_lower = query.lower()
        for ch in chunks:
            if q_lower and q_lower in ch.content.lower():
                rrf[ch.id] = rrf.get(ch.id, 0.0) + 0.05

        ranked = sorted(rrf.items(), key=lambda x: x[1], reverse=True)[:limit]
        by_id = {c.id: c for c in chunks}
        results = []
        for cid, score in ranked:
            ch = by_id[cid]
            doc = self.session.get(KbDocument, ch.document_id)
            results.append(
                {
                    "score": round(score, 6),
                    "kb_id": ch.kb_id,
                    "document_id": ch.document_id,
                    "chunk_id": ch.id,
                    "content": ch.content,
                    "citation": {
                        "document_title": doc.title if doc else "",
                        "filename": doc.filename if doc else "",
                        "chunk_id": ch.id,
                        "version": ch.version,
                        "offsets": [ch.start_offset, ch.end_offset],
                    },
                }
            )
        return results

    def _kb_matches_scene(self, kb: KnowledgeBase, scene_code: str) -> bool:
        from common.models import OrgScene

        if kb.scene_id is None:
            return False
        scene = self.session.get(OrgScene, kb.scene_id)
        return bool(scene and scene.code == scene_code)
