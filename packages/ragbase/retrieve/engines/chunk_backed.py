"""基于业务库 RagbaseChunk.embedding 的检索引擎（进程内 / 本地测试常用）。"""

from __future__ import annotations

from typing import Any

from ragbase.retrieve.engines.base import (
    estimate_storage_size,
    keep_for_keyword,
    keep_for_vector,
    keyword_hits_from_rows,
    vector_hits_from_rows,
)
from ragbase.retrieve.types import (
    ENGINE_SUPPORT,
    EngineType,
    RetrieveParams,
    RetrieveResult,
    RetrieverType,
)


class ChunkBackedRetrieveEngine:
    """从 RagbaseChunk 读向量与正文；Save/BatchSave 默认为空操作（分块入库时已写 embedding）。"""

    def __init__(self, session=None, engine_type: str = EngineType.MEMORY):
        self.session = session
        self._engine_type = engine_type

    def set_session(self, session) -> None:
        self.session = session

    def EngineType(self) -> str:
        return self._engine_type

    def Support(self) -> list[str]:
        return list(
            ENGINE_SUPPORT.get(self._engine_type)
            or ENGINE_SUPPORT.get(EngineType.MEMORY)
            or [RetrieverType.KEYWORDS, RetrieverType.VECTOR]
        )

    def Save(self, index_info: dict[str, Any], params: dict[str, Any] | None = None) -> None:
        _ = index_info, params

    def BatchSave(
        self, index_infos: list[dict[str, Any]], params: dict[str, Any] | None = None
    ) -> None:
        _ = index_infos, params

    def DeleteByChunkIDList(self, chunk_ids: list[str], dimension: int = 0) -> None:
        _ = chunk_ids, dimension

    def DeleteByKnowledgeIDList(self, knowledge_ids: list[str], dimension: int = 0) -> None:
        _ = knowledge_ids, dimension

    def DeleteByKnowledgeBaseID(self, knowledge_base_id: str, dimension: int = 0) -> None:
        _ = knowledge_base_id, dimension

    def BatchUpdateChunkEnabledStatus(self, chunk_status: dict[str, bool]) -> None:
        if not self.session or not chunk_status:
            return
        from ragbase.store.db import RagbaseChunk

        for cid, enabled in chunk_status.items():
            row = self.session.get(RagbaseChunk, cid)
            if row is not None:
                row.is_enabled = bool(enabled)

    def EstimateStorageSize(self, index_infos: list[dict[str, Any]]) -> int:
        return estimate_storage_size(index_infos)

    def BatchUpdateChunkTagID(self, chunk_tag_ids: dict[str, str]) -> None:
        if not self.session or not chunk_tag_ids:
            return
        from ragbase.store.db import RagbaseChunk

        for cid, tag_id in chunk_tag_ids.items():
            row = self.session.get(RagbaseChunk, cid)
            if row is None:
                continue
            meta = dict(row.metadata_json or {})
            meta["tag_id"] = tag_id
            row.metadata_json = meta

    def CopyIndices(
        self,
        source_ids: list[str],
        target_ids: list[str],
        dimension: int = 0,
    ) -> None:
        _ = source_ids, target_ids, dimension

    def Retrieve(self, params: RetrieveParams) -> list[RetrieveResult]:
        if self.session is None:
            raise RuntimeError(f"{self._engine_type} retrieve engine: session not bound")
        rows = self._load_rows(params)
        if params.retriever_type == RetrieverType.KEYWORDS:
            hits = keyword_hits_from_rows(rows, params)
        else:
            hits = vector_hits_from_rows(rows, params)
        return [
            RetrieveResult(
                results=hits,
                engine_type=self._engine_type,
                retriever_type=params.retriever_type,
            )
        ]

    def _load_rows(self, params: RetrieveParams) -> list[dict[str, Any]]:
        from sqlalchemy import or_

        from ragbase.store.db import RagbaseChunk

        q = self.session.query(RagbaseChunk).filter(RagbaseChunk.deleted_at.is_(None))
        if params.knowledge_base_ids:
            q = q.filter(RagbaseChunk.knowledge_base_id.in_(params.knowledge_base_ids))
        if params.knowledge_ids:
            q = q.filter(RagbaseChunk.knowledge_id.in_(params.knowledge_ids))
        if params.exclude_knowledge_ids:
            q = q.filter(~RagbaseChunk.knowledge_id.in_(params.exclude_knowledge_ids))
        if params.exclude_chunk_ids:
            q = q.filter(~RagbaseChunk.id.in_(params.exclude_chunk_ids))
        q = q.filter(or_(RagbaseChunk.is_enabled.is_(True), RagbaseChunk.is_enabled.is_(None)))
        if (params.knowledge_type or "").lower() == "faq":
            q = q.filter(RagbaseChunk.chunk_type == "faq")
        elif params.retriever_type == RetrieverType.VECTOR:
            q = q.filter(RagbaseChunk.chunk_type != "faq")
        chunks = list(q.all())
        rows: list[dict[str, Any]] = []
        image_on = params.image_vector_enabled_by_kb or {}
        for ch in chunks:
            ctype = ch.chunk_type or "text"
            if params.retriever_type == RetrieverType.KEYWORDS:
                if not keep_for_keyword(ctype):
                    continue
            elif not keep_for_vector(ctype, ch.knowledge_base_id, image_on):
                # 仍装入，vector_hits_from_rows 还会再过滤；这里提前跳过提升性能
                continue
            meta = dict(ch.metadata_json or {})
            rows.append(
                {
                    "id": ch.id,
                    "content": ch.content or "",
                    "embedding": list(ch.embedding or []),
                    "dimension": len(ch.embedding or []),
                    "knowledge_base_id": ch.knowledge_base_id,
                    "knowledge_id": ch.knowledge_id,
                    "chunk_id": ch.id,
                    "tag_id": meta.get("tag_id") or "",
                    "is_enabled": ch.is_enabled if ch.is_enabled is not None else True,
                    "source_id": ch.id,
                    "chunk_type": ctype,
                    "chunk_index": ch.chunk_index or 0,
                    "metadata": meta,
                }
            )
        if params.tag_ids:
            tag_set = set(params.tag_ids)
            filtered = []
            for row in rows:
                tid = row.get("tag_id") or ""
                tags = (row.get("metadata") or {}).get("tag_ids") or ([] if not tid else [tid])
                if isinstance(tags, str):
                    tags = [tags]
                if tag_set.intersection(tags) or (tid and tid in tag_set):
                    filtered.append(row)
            rows = filtered
        return rows
