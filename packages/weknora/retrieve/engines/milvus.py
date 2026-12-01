"""Milvus 适配器（pymilvus）。"""

from __future__ import annotations

import logging
from typing import Any

from weknora.retrieve.engines.base import (
    ConfigError,
    embedding_from_info,
    estimate_storage_size,
    keyword_hits_from_rows,
    to_index_with_score,
)
from weknora.retrieve.engines.env_config import milvus_config
from weknora.retrieve.types import (
    ENGINE_SUPPORT,
    EngineType,
    RetrieveParams,
    RetrieveResult,
    RetrieverType,
)
from weknora.types.models import MatchType

logger = logging.getLogger(__name__)


class MilvusRetrieveEngine:
    def __init__(self, session=None, config: dict[str, Any] | None = None):
        _ = session
        cfg = config or milvus_config()
        if not cfg.get("address"):
            raise ConfigError(
                "milvus requires MILVUS_ADDRESS (and optional COLLECTION/METRIC_TYPE/USER/PASSWORD/DB_NAME)"
            )
        try:
            from pymilvus import Collection, connections, utility  # type: ignore
        except ImportError as exc:
            raise ConfigError(
                "pymilvus required; install with: pip install 'duty-platform[retrieve-milvus]'"
            ) from exc
        self._Collection = Collection
        self._utility = utility
        user = cfg.get("username") or ""
        password = cfg.get("password") or ""
        db_name = cfg.get("db_name") or ""
        conn_kwargs: dict[str, Any] = {"alias": "weknora", "uri": _to_uri(cfg["address"])}
        if user:
            conn_kwargs["user"] = user
            conn_kwargs["password"] = password
        if db_name:
            conn_kwargs["db_name"] = db_name
        connections.connect(**conn_kwargs)
        self._prefix = cfg.get("collection") or "weknora_embeddings"
        self._metric = (cfg.get("metric_type") or "IP").upper()

    def set_session(self, session) -> None:
        _ = session

    def EngineType(self) -> str:
        return EngineType.MILVUS

    def Support(self) -> list[str]:
        return list(ENGINE_SUPPORT[EngineType.MILVUS])

    def _name(self, dimension: int) -> str:
        return f"{self._prefix}_{int(dimension)}"

    def _ensure(self, dimension: int) -> Any:
        from pymilvus import CollectionSchema, DataType, FieldSchema  # type: ignore

        name = self._name(dimension)
        if self._utility.has_collection(name):
            col = self._Collection(name)
            col.load()
            return col
        fields = [
            FieldSchema(name="id", dtype=DataType.VARCHAR, is_primary=True, max_length=64),
            FieldSchema(name="content", dtype=DataType.VARCHAR, max_length=65535),
            FieldSchema(name="knowledge_base_id", dtype=DataType.VARCHAR, max_length=64),
            FieldSchema(name="knowledge_id", dtype=DataType.VARCHAR, max_length=64),
            FieldSchema(name="chunk_id", dtype=DataType.VARCHAR, max_length=64),
            FieldSchema(name="tag_id", dtype=DataType.VARCHAR, max_length=64),
            FieldSchema(name="is_enabled", dtype=DataType.BOOL),
            FieldSchema(name="source_id", dtype=DataType.VARCHAR, max_length=64),
            FieldSchema(name="chunk_type", dtype=DataType.VARCHAR, max_length=32),
            FieldSchema(name="embedding", dtype=DataType.FLOAT_VECTOR, dim=dimension),
        ]
        schema = CollectionSchema(fields, description="weknora embeddings")
        col = self._Collection(name, schema)
        col.create_index(
            "embedding",
            {"index_type": "AUTOINDEX", "metric_type": self._metric, "params": {}},
        )
        col.load()
        return col

    def Save(self, index_info: dict[str, Any], params: dict[str, Any] | None = None) -> None:
        self.BatchSave([index_info], params)

    def BatchSave(
        self, index_infos: list[dict[str, Any]], params: dict[str, Any] | None = None
    ) -> None:
        by_dim: dict[int, list[dict[str, Any]]] = {}
        for info in index_infos or []:
            emb = embedding_from_info(info, params)
            if not emb:
                continue
            dim = int(info.get("dimension") or len(emb))
            rid = str(info.get("id") or info.get("chunk_id") or "")
            by_dim.setdefault(dim, []).append(
                {
                    "id": rid,
                    "content": info.get("content") or "",
                    "knowledge_base_id": info.get("knowledge_base_id") or "",
                    "knowledge_id": info.get("knowledge_id") or "",
                    "chunk_id": info.get("chunk_id") or rid,
                    "tag_id": info.get("tag_id") or "",
                    "is_enabled": bool(info.get("is_enabled", True)),
                    "source_id": info.get("source_id") or rid,
                    "chunk_type": info.get("chunk_type") or "text",
                    "embedding": emb,
                }
            )
        for dim, rows in by_dim.items():
            col = self._ensure(dim)
            # upsert：先删同 id
            ids = [r["id"] for r in rows]
            try:
                col.delete(expr=f"id in {ids!r}".replace("'", '"'))
            except Exception:  # noqa: BLE001
                pass
            col.insert(
                [
                    [r["id"] for r in rows],
                    [r["content"] for r in rows],
                    [r["knowledge_base_id"] for r in rows],
                    [r["knowledge_id"] for r in rows],
                    [r["chunk_id"] for r in rows],
                    [r["tag_id"] for r in rows],
                    [r["is_enabled"] for r in rows],
                    [r["source_id"] for r in rows],
                    [r["chunk_type"] for r in rows],
                    [r["embedding"] for r in rows],
                ]
            )
            col.flush()

    def DeleteByChunkIDList(self, chunk_ids: list[str], dimension: int = 0) -> None:
        self._delete_expr("chunk_id", chunk_ids, dimension)

    def DeleteByKnowledgeIDList(self, knowledge_ids: list[str], dimension: int = 0) -> None:
        self._delete_expr("knowledge_id", knowledge_ids, dimension)

    def DeleteByKnowledgeBaseID(self, knowledge_base_id: str, dimension: int = 0) -> None:
        if knowledge_base_id:
            self._delete_expr("knowledge_base_id", [knowledge_base_id], dimension)

    def _delete_expr(self, field: str, values: list[str], dimension: int) -> None:
        if not values:
            return
        for name in self._collections(dimension):
            try:
                col = self._Collection(name)
                col.delete(expr=f"{field} in {list(values)!r}".replace("'", '"'))
            except Exception as exc:  # noqa: BLE001
                logger.debug("milvus delete skip: %s", exc)

    def BatchUpdateChunkEnabledStatus(self, chunk_status: dict[str, bool]) -> None:
        # Milvus 标量更新因版本差异大，这里按 chunk 删后由上层重写；先记日志
        _ = chunk_status
        logger.debug("milvus BatchUpdateChunkEnabledStatus: no-op (reindex recommended)")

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
                engine_type=EngineType.MILVUS,
                retriever_type=params.retriever_type,
            )
        ]

    def _vector(self, params: RetrieveParams):
        q_emb = list(params.embedding or [])
        if not q_emb:
            return []
        col = self._ensure(len(q_emb))
        top_k = params.top_k if params.top_k > 0 else 50
        expr = self._expr(params)
        res = col.search(
            data=[q_emb],
            anns_field="embedding",
            param={"metric_type": self._metric, "params": {}},
            limit=top_k,
            expr=expr or None,
            output_fields=[
                "content",
                "knowledge_base_id",
                "knowledge_id",
                "chunk_id",
                "tag_id",
                "is_enabled",
                "source_id",
                "chunk_type",
            ],
        )
        hits = []
        for hits_group in res:
            for h in hits_group:
                entity = h.entity
                score = float(h.score or 0)
                if self._metric == "L2":
                    score = 1.0 / (1.0 + score)
                if params.threshold > 0 and score < params.threshold:
                    continue
                row = {
                    "id": entity.get("chunk_id") or h.id,
                    "content": entity.get("content") or "",
                    "knowledge_base_id": entity.get("knowledge_base_id") or "",
                    "knowledge_id": entity.get("knowledge_id") or "",
                    "chunk_id": entity.get("chunk_id") or "",
                    "tag_id": entity.get("tag_id") or "",
                    "is_enabled": entity.get("is_enabled", True),
                    "source_id": entity.get("source_id") or "",
                    "chunk_type": entity.get("chunk_type") or "text",
                }
                hits.append(
                    to_index_with_score(
                        row, score, match_type=int(MatchType.VECTOR), vector_score=score
                    )
                )
        return hits

    def _keyword(self, params: RetrieveParams):
        rows: list[dict[str, Any]] = []
        for name in self._collections(0):
            try:
                col = self._Collection(name)
                col.load()
                expr = self._expr(params) or "is_enabled == true"
                results = col.query(
                    expr=expr,
                    output_fields=[
                        "id",
                        "content",
                        "knowledge_base_id",
                        "knowledge_id",
                        "chunk_id",
                        "tag_id",
                        "is_enabled",
                        "source_id",
                        "chunk_type",
                    ],
                    limit=500,
                )
                rows.extend(results)
            except Exception as exc:  # noqa: BLE001
                logger.debug("milvus keyword query skip: %s", exc)
        return keyword_hits_from_rows(rows, params)

    def _expr(self, params: RetrieveParams) -> str:
        parts = ["is_enabled == true"]
        if params.knowledge_base_ids:
            parts.append(f"knowledge_base_id in {list(params.knowledge_base_ids)!r}".replace("'", '"'))
        if params.knowledge_ids:
            parts.append(f"knowledge_id in {list(params.knowledge_ids)!r}".replace("'", '"'))
        if params.exclude_knowledge_ids:
            parts.append(
                f"knowledge_id not in {list(params.exclude_knowledge_ids)!r}".replace("'", '"')
            )
        if params.exclude_chunk_ids:
            parts.append(f"chunk_id not in {list(params.exclude_chunk_ids)!r}".replace("'", '"'))
        return " and ".join(parts)

    def _collections(self, dimension: int) -> list[str]:
        try:
            names = self._utility.list_collections()
        except Exception:  # noqa: BLE001
            return []
        if dimension > 0:
            name = self._name(dimension)
            return [name] if name in names else []
        return [n for n in names if n.startswith(self._prefix + "_")]


def _to_uri(address: str) -> str:
    if "://" in address:
        return address
    return f"http://{address}"
