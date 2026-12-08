"""腾讯云 VectorDB 适配器（tcvectordb SDK 可选）。"""

from __future__ import annotations

import logging
from typing import Any

from ragbase.retrieve.engines.base import (
    ConfigError,
    embedding_from_info,
    estimate_storage_size,
    keyword_hits_from_rows,
    to_index_with_score,
)
from ragbase.retrieve.engines.env_config import tencent_vectordb_config
from ragbase.retrieve.types import (
    ENGINE_SUPPORT,
    EngineType,
    RetrieveParams,
    RetrieveResult,
    RetrieverType,
)
from ragbase.types.models import MatchType

logger = logging.getLogger(__name__)


class TencentVectorDBRetrieveEngine:
    def __init__(self, session=None, config: dict[str, Any] | None = None):
        _ = session
        cfg = config or tencent_vectordb_config()
        if not cfg.get("addr") or not cfg.get("api_key"):
            raise ConfigError(
                "tencent_vectordb requires TENCENT_VECTORDB_ADDR and "
                "TENCENT_VECTORDB_API_KEY (plus DATABASE/COLLECTION)"
            )
        try:
            import tcvectordb  # type: ignore
            from tcvectordb.model.enum import FieldType, IndexType, MetricType  # type: ignore
            from tcvectordb.model.index import FilterIndex, Index, VectorIndex  # type: ignore
        except ImportError as exc:
            raise ConfigError(
                "tcvectordb SDK required; pip install tcvectordb "
                "or choose another RETRIEVE_DRIVER"
            ) from exc
        self._tcvectordb = tcvectordb
        self._FieldType = FieldType
        self._IndexType = IndexType
        self._MetricType = MetricType
        self._FilterIndex = FilterIndex
        self._Index = Index
        self._VectorIndex = VectorIndex
        self._client = tcvectordb.VectorDBClient(
            url=cfg["addr"],
            username=cfg.get("username") or "root",
            key=cfg["api_key"],
            read_consistency="eventualConsistency",
        )
        self._db_name = cfg.get("database") or "ragbase"
        self._coll_prefix = cfg.get("collection") or "ragbase_embeddings"
        self._replica = int(cfg.get("replica_number") or 1)
        self._db = self._client.create_database_if_not_exists(database_name=self._db_name)

    def set_session(self, session) -> None:
        _ = session

    def EngineType(self) -> str:
        return EngineType.TENCENT_VECTORDB

    def Support(self) -> list[str]:
        return list(ENGINE_SUPPORT[EngineType.TENCENT_VECTORDB])

    def _coll_name(self, dimension: int) -> str:
        return f"{self._coll_prefix}_{int(dimension)}"

    def _ensure(self, dimension: int):
        name = self._coll_name(dimension)
        try:
            return self._db.describe_collection(name)
        except Exception:  # noqa: BLE001
            index = self._Index(
                [
                    self._FilterIndex(
                        name="id", field_type=self._FieldType.String, index_type=self._IndexType.PRIMARY_KEY
                    ),
                    self._VectorIndex(
                        name="embedding",
                        dimension=dimension,
                        index_type=self._IndexType.HNSW,
                        metric_type=self._MetricType.COSINE,
                        params={"M": 16, "efConstruction": 200},
                    ),
                    self._FilterIndex(
                        name="knowledge_base_id",
                        field_type=self._FieldType.String,
                        index_type=self._IndexType.FILTER,
                    ),
                    self._FilterIndex(
                        name="knowledge_id",
                        field_type=self._FieldType.String,
                        index_type=self._IndexType.FILTER,
                    ),
                    self._FilterIndex(
                        name="chunk_id",
                        field_type=self._FieldType.String,
                        index_type=self._IndexType.FILTER,
                    ),
                    self._FilterIndex(
                        name="is_enabled",
                        field_type=self._FieldType.String,
                        index_type=self._IndexType.FILTER,
                    ),
                ]
            )
            return self._db.create_collection(
                name=name,
                shard=1,
                replicas=self._replica,
                description="ragbase",
                index=index,
            )

    def Save(self, index_info: dict[str, Any], params: dict[str, Any] | None = None) -> None:
        self.BatchSave([index_info], params)

    def BatchSave(
        self, index_infos: list[dict[str, Any]], params: dict[str, Any] | None = None
    ) -> None:
        from tcvectordb.model.document import Document  # type: ignore

        by_dim: dict[int, list] = {}
        for info in index_infos or []:
            emb = embedding_from_info(info, params)
            if not emb:
                continue
            dim = int(info.get("dimension") or len(emb))
            rid = str(info.get("id") or info.get("chunk_id") or "")
            by_dim.setdefault(dim, []).append(
                Document(
                    id=rid,
                    embedding=emb,
                    content=info.get("content") or "",
                    knowledge_base_id=info.get("knowledge_base_id") or "",
                    knowledge_id=info.get("knowledge_id") or "",
                    chunk_id=info.get("chunk_id") or rid,
                    tag_id=info.get("tag_id") or "",
                    is_enabled="1" if info.get("is_enabled", True) else "0",
                    source_id=info.get("source_id") or rid,
                    chunk_type=info.get("chunk_type") or "text",
                )
            )
        for dim, docs in by_dim.items():
            coll = self._ensure(dim)
            coll.upsert(documents=docs, build_index=True)

    def DeleteByChunkIDList(self, chunk_ids: list[str], dimension: int = 0) -> None:
        self._delete_filter("chunk_id", chunk_ids, dimension)

    def DeleteByKnowledgeIDList(self, knowledge_ids: list[str], dimension: int = 0) -> None:
        self._delete_filter("knowledge_id", knowledge_ids, dimension)

    def DeleteByKnowledgeBaseID(self, knowledge_base_id: str, dimension: int = 0) -> None:
        if knowledge_base_id:
            self._delete_filter("knowledge_base_id", [knowledge_base_id], dimension)

    def _delete_filter(self, field: str, values: list[str], dimension: int) -> None:
        if not values:
            return
        for name in self._names(dimension):
            try:
                coll = self._db.collection(name)
                # 过滤删除：in 语法因 SDK 版本可能不同，逐条删
                for v in values:
                    coll.delete(filter=f'{field}="{v}"')
            except Exception as exc:  # noqa: BLE001
                logger.debug("tencent vectordb delete skip: %s", exc)

    def BatchUpdateChunkEnabledStatus(self, chunk_status: dict[str, bool]) -> None:
        _ = chunk_status
        logger.debug("tencent_vectordb BatchUpdateChunkEnabledStatus: reindex recommended")

    def EstimateStorageSize(self, index_infos: list[dict[str, Any]]) -> int:
        return estimate_storage_size(index_infos)

    def Retrieve(self, params: RetrieveParams) -> list[RetrieveResult]:
        if params.retriever_type == RetrieverType.KEYWORDS:
            hits = self._keyword(params)
        else:
            hits = self._vector(params)
        return [
            RetrieveResult(
                results=hits,
                engine_type=EngineType.TENCENT_VECTORDB,
                retriever_type=params.retriever_type,
            )
        ]

    def _vector(self, params: RetrieveParams):
        q_emb = list(params.embedding or [])
        if not q_emb:
            return []
        coll = self._ensure(len(q_emb))
        top_k = params.top_k if params.top_k > 0 else 50
        filt = 'is_enabled="1"'
        if params.knowledge_base_ids:
            kb = ",".join(f'"{x}"' for x in params.knowledge_base_ids)
            filt += f" and knowledge_base_id in ({kb})"
        res = coll.search(
            vectors=[q_emb],
            filter=filt,
            params={"ef": 200},
            retrieve_vector=False,
            limit=top_k,
        )
        hits = []
        for group in res:
            for doc in group:
                score = float(getattr(doc, "score", 0) or 0)
                if params.threshold > 0 and score < params.threshold:
                    continue
                row = {
                    "id": getattr(doc, "id", ""),
                    "content": getattr(doc, "content", "") or "",
                    "knowledge_base_id": getattr(doc, "knowledge_base_id", "") or "",
                    "knowledge_id": getattr(doc, "knowledge_id", "") or "",
                    "chunk_id": getattr(doc, "chunk_id", "") or "",
                    "tag_id": getattr(doc, "tag_id", "") or "",
                    "source_id": getattr(doc, "source_id", "") or "",
                    "chunk_type": getattr(doc, "chunk_type", "") or "text",
                    "is_enabled": True,
                }
                hits.append(
                    to_index_with_score(
                        row, score, match_type=int(MatchType.VECTOR), vector_score=score
                    )
                )
        return hits

    def _keyword(self, params: RetrieveParams):
        rows: list[dict[str, Any]] = []
        for name in self._names(0):
            try:
                coll = self._db.collection(name)
                docs = coll.query(
                    filter='is_enabled="1"',
                    limit=500,
                    output_fields=[
                        "id",
                        "content",
                        "knowledge_base_id",
                        "knowledge_id",
                        "chunk_id",
                        "tag_id",
                        "source_id",
                        "chunk_type",
                    ],
                )
                for doc in docs or []:
                    rows.append(
                        {
                            "id": getattr(doc, "id", ""),
                            "content": getattr(doc, "content", "") or "",
                            "knowledge_base_id": getattr(doc, "knowledge_base_id", "") or "",
                            "knowledge_id": getattr(doc, "knowledge_id", "") or "",
                            "chunk_id": getattr(doc, "chunk_id", "") or "",
                            "tag_id": getattr(doc, "tag_id", "") or "",
                            "source_id": getattr(doc, "source_id", "") or "",
                            "chunk_type": getattr(doc, "chunk_type", "") or "text",
                            "is_enabled": True,
                            "metadata": {},
                        }
                    )
            except Exception as exc:  # noqa: BLE001
                logger.debug("tencent keyword skip: %s", exc)
        return keyword_hits_from_rows(rows, params)

    def _names(self, dimension: int) -> list[str]:
        try:
            cols = self._db.list_collections()
            names = [getattr(c, "collection_name", None) or getattr(c, "name", "") for c in cols]
        except Exception:  # noqa: BLE001
            return []
        if dimension > 0:
            name = self._coll_name(dimension)
            return [name] if name in names else []
        prefix = self._coll_prefix + "_"
        return [n for n in names if n and n.startswith(prefix)]
