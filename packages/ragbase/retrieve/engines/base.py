"""检索引擎共享工具：过滤、余弦、容量估算、IndexInfo 形状。"""

from __future__ import annotations

import json
from typing import Any

from ragbase.retrieve.types import IndexWithScore, RetrieveParams, RetrieverType
from ragbase.types.models import MatchType


class ConfigError(RuntimeError):
    """环境或依赖未就绪，无法构造该检索引擎。"""


# IndexInfo 约定字段（写入各后端时统一）
_INDEX_KEYS = (
    "id",
    "content",
    "embedding",
    "dimension",
    "knowledge_base_id",
    "knowledge_id",
    "chunk_id",
    "tag_id",
    "is_enabled",
    "source_id",
    "created_at",
    "chunk_type",
    "metadata",
)


def IndexInfo(**kwargs: Any) -> dict[str, Any]:
    """构造写入检索引擎的索引行；缺省字段补空值。"""
    info = {k: kwargs.get(k) for k in _INDEX_KEYS}
    if info.get("embedding") is None:
        info["embedding"] = []
    if info.get("dimension") is None:
        emb = info.get("embedding") or []
        info["dimension"] = len(emb) if isinstance(emb, list) else 0
    if info.get("is_enabled") is None:
        info["is_enabled"] = True
    if info.get("metadata") is None:
        info["metadata"] = {}
    if not info.get("source_id"):
        info["source_id"] = info.get("chunk_id") or info.get("id") or ""
    if not info.get("id"):
        info["id"] = info.get("chunk_id") or info.get("source_id") or ""
    return info


def estimate_storage_size(index_infos: list[dict[str, Any]]) -> int:
    """粗估占用：正文字节 + 向量 float32 + 固定元数据开销。"""
    total = 0
    for info in index_infos:
        content = info.get("content") or ""
        emb = info.get("embedding") or []
        dim = int(info.get("dimension") or len(emb) or 0)
        total += len(str(content).encode("utf-8")) + dim * 4 + 200
    return total


def cosine(a: list[float], b: list[float]) -> float:
    from ragbase.services.util import cosine as _cosine

    return float(_cosine(a, b))


def bm25_scores(query: str, docs: list[str]) -> list[float]:
    from ragbase.services.util import bm25_scores as _bm25

    return list(_bm25(query, docs))


def embedding_from_info(info: dict[str, Any], params: dict[str, Any] | None = None) -> list[float]:
    """从 index_info 或 BatchSave 附加参数里取出向量。"""
    emb = info.get("embedding")
    if isinstance(emb, list) and emb:
        return [float(x) for x in emb]
    if isinstance(emb, str) and emb.strip():
        try:
            parsed = json.loads(emb)
            if isinstance(parsed, list):
                return [float(x) for x in parsed]
        except json.JSONDecodeError:
            pass
    params = params or {}
    emb_map = params.get("embedding")
    if isinstance(emb_map, dict):
        key = info.get("source_id") or info.get("chunk_id") or info.get("id") or ""
        vec = emb_map.get(key)
        if isinstance(vec, list):
            return [float(x) for x in vec]
    return []


def is_image_chunk(chunk_type: str) -> bool:
    ctype = chunk_type or "text"
    return ctype in ("image_ocr", "image_caption") or ctype.startswith("image")


def keep_for_vector(chunk_type: str, kb_id: str, image_on: dict[str, bool]) -> bool:
    """向量路径：跳过 parent_text；图片块仅在开启图片向量时保留。"""
    ctype = chunk_type or "text"
    if ctype == "parent_text":
        return False
    if is_image_chunk(ctype):
        return bool(image_on.get(kb_id))
    return True


def keep_for_keyword(chunk_type: str) -> bool:
    """关键词路径：丢弃全部 image_*。"""
    return not is_image_chunk(chunk_type or "text")


def row_matches_filters(row: dict[str, Any], params: RetrieveParams) -> bool:
    """通用字段过滤（知识库/知识/标签/排除列表/启用状态）。"""
    if params.knowledge_base_ids:
        if (row.get("knowledge_base_id") or "") not in params.knowledge_base_ids:
            return False
    if params.knowledge_ids:
        if (row.get("knowledge_id") or "") not in params.knowledge_ids:
            return False
    if params.exclude_knowledge_ids:
        if (row.get("knowledge_id") or "") in params.exclude_knowledge_ids:
            return False
    if params.exclude_chunk_ids:
        if (row.get("chunk_id") or row.get("id") or "") in params.exclude_chunk_ids:
            return False
    enabled = row.get("is_enabled")
    if enabled is False:
        return False
    if params.tag_ids:
        tag_set = set(params.tag_ids)
        tid = row.get("tag_id") or ""
        meta = row.get("metadata") or {}
        tags = meta.get("tag_ids") if isinstance(meta, dict) else None
        if not tags:
            tags = [tid] if tid else []
        if isinstance(tags, str):
            tags = [tags]
        if not tag_set.intersection(tags) and not (tid and tid in tag_set):
            return False
    ctype = (row.get("chunk_type") or "text").lower()
    if (params.knowledge_type or "").lower() == "faq":
        if ctype != "faq":
            return False
    elif params.retriever_type == RetrieverType.VECTOR and ctype == "faq":
        return False
    return True


def to_index_with_score(
    row: dict[str, Any],
    score: float,
    *,
    match_type: int,
    vector_score: float = 0.0,
) -> IndexWithScore:
    meta = row.get("metadata") or {}
    if not isinstance(meta, dict):
        meta = {}
    cid = str(row.get("chunk_id") or row.get("id") or "")
    return IndexWithScore(
        id=str(row.get("id") or cid),
        content=str(row.get("content") or ""),
        source_id=str(row.get("source_id") or cid),
        chunk_id=cid,
        knowledge_id=str(row.get("knowledge_id") or ""),
        knowledge_base_id=str(row.get("knowledge_base_id") or ""),
        tag_id=str(row.get("tag_id") or meta.get("tag_id") or ""),
        score=float(score),
        vector_score=float(vector_score),
        match_type=int(match_type),
        is_enabled=bool(row.get("is_enabled", True)),
        chunk_type=str(row.get("chunk_type") or "text"),
        chunk_index=int(row.get("chunk_index") or 0),
        metadata=dict(meta),
    )


def vector_hits_from_rows(
    rows: list[dict[str, Any]],
    params: RetrieveParams,
    *,
    query_embedding: list[float] | None = None,
) -> list[IndexWithScore]:
    """对内存中的索引行做余弦检索。"""
    from ragbase.services.util import bag_embedding

    image_on = params.image_vector_enabled_by_kb or {}
    q_emb = list(query_embedding) if query_embedding else list(params.embedding or [])
    if not q_emb and params.query:
        q_emb = bag_embedding(params.query)
    if not q_emb:
        return []
    scored: list[IndexWithScore] = []
    for row in rows:
        if not row_matches_filters(row, params):
            continue
        ctype = row.get("chunk_type") or "text"
        kb_id = row.get("knowledge_base_id") or ""
        if not keep_for_vector(ctype, kb_id, image_on):
            continue
        emb = row.get("embedding") or []
        if isinstance(emb, str):
            try:
                emb = json.loads(emb)
            except json.JSONDecodeError:
                emb = []
        emb = list(emb or [])
        if not emb:
            continue
        if len(emb) != len(q_emb):
            raise ValueError(
                f"embedding vector dimension does not match stored chunks: "
                f"expected_dimension={len(emb)} actual_dimension={len(q_emb)} "
                f"knowledge_base_id={kb_id}"
            )
        score = float(cosine(q_emb, emb))
        if params.threshold > 0 and score < params.threshold:
            continue
        score = max(0.0, min(1.0, score))
        scored.append(
            to_index_with_score(
                {**row, "embedding": emb},
                score,
                match_type=int(MatchType.VECTOR),
                vector_score=score,
            )
        )
    scored.sort(key=lambda x: (-x.score, x.chunk_id))
    top_k = params.top_k if params.top_k > 0 else 50
    return scored[:top_k]


def keyword_hits_from_rows(rows: list[dict[str, Any]], params: RetrieveParams) -> list[IndexWithScore]:
    """对内存中的索引行做 BM25 关键词检索。"""
    candidates = []
    for row in rows:
        if not row_matches_filters(row, params):
            continue
        if not keep_for_keyword(row.get("chunk_type") or "text"):
            continue
        candidates.append(row)
    if not candidates:
        return []
    contents = [str(c.get("content") or "") for c in candidates]
    scores = bm25_scores(params.query or "", contents)
    scored: list[IndexWithScore] = []
    for row, score in zip(candidates, scores):
        if params.threshold > 0 and score < params.threshold:
            continue
        if score <= 0:
            continue
        scored.append(
            to_index_with_score(row, float(score), match_type=int(MatchType.KEYWORD))
        )
    scored.sort(key=lambda x: (-x.score, x.chunk_id))
    top_k = params.top_k if params.top_k > 0 else 50
    return scored[:top_k]
