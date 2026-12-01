"""Elasticsearch 适配器：v7 仅关键词；v8 关键词 + 向量。"""

from __future__ import annotations

import logging
from typing import Any

from weknora.retrieve.engines.base import (
    ConfigError,
    embedding_from_info,
    estimate_storage_size,
    keyword_hits_from_rows,
    to_index_with_score,
    vector_hits_from_rows,
)
from weknora.retrieve.engines.env_config import elasticsearch_config
from weknora.retrieve.types import (
    ENGINE_SUPPORT,
    EngineType,
    RetrieveParams,
    RetrieveResult,
    RetrieverType,
)
from weknora.types.models import MatchType

logger = logging.getLogger(__name__)


class ElasticsearchRetrieveEngine:
    def __init__(self, version: str = "v8", session=None, config: dict[str, Any] | None = None):
        _ = session
        self._version = "v7" if version in ("v7", EngineType.ELASTICSEARCH_V7) else "v8"
        self._engine_type = (
            EngineType.ELASTICSEARCH_V7 if self._version == "v7" else EngineType.ELASTICSEARCH_V8
        )
        cfg = config or elasticsearch_config()
        if not cfg.get("addr"):
            raise ConfigError(
                f"{self._engine_type} requires ELASTICSEARCH_ADDR "
                "(and optional USERNAME/PASSWORD/INDEX)"
            )
        try:
            from elasticsearch import Elasticsearch  # type: ignore
        except ImportError as exc:
            raise ConfigError(
                "elasticsearch package required; "
                "install with: pip install 'duty-platform[retrieve-elasticsearch]'"
            ) from exc
        kwargs: dict[str, Any] = {"hosts": [cfg["addr"]]}
        if cfg.get("username"):
            kwargs["basic_auth"] = (cfg["username"], cfg.get("password") or "")
        self._client = Elasticsearch(**kwargs)
        self._index = cfg.get("index") or "WeKnora"

    def set_session(self, session) -> None:
        _ = session

    def EngineType(self) -> str:
        return self._engine_type

    def Support(self) -> list[str]:
        return list(ENGINE_SUPPORT[self._engine_type])

    def Save(self, index_info: dict[str, Any], params: dict[str, Any] | None = None) -> None:
        self.BatchSave([index_info], params)

    def BatchSave(
        self, index_infos: list[dict[str, Any]], params: dict[str, Any] | None = None
    ) -> None:
        if not index_infos:
            return
        self._ensure_index(index_infos)
        ops: list[dict[str, Any]] = []
        for info in index_infos:
            rid = str(info.get("id") or info.get("chunk_id") or "")
            if not rid:
                continue
            emb = embedding_from_info(info, params)
            doc = {
                "content": info.get("content") or "",
                "knowledge_base_id": info.get("knowledge_base_id") or "",
                "knowledge_id": info.get("knowledge_id") or "",
                "chunk_id": info.get("chunk_id") or rid,
                "tag_id": info.get("tag_id") or "",
                "is_enabled": bool(info.get("is_enabled", True)),
                "source_id": info.get("source_id") or rid,
                "chunk_type": info.get("chunk_type") or "text",
                "dimension": int(info.get("dimension") or len(emb) or 0),
            }
            if self._version == "v8" and emb:
                doc["embedding"] = emb
            ops.append({"index": {"_index": self._index, "_id": rid}})
            ops.append(doc)
        if ops:
            self._client.bulk(operations=ops, refresh=True)

    def DeleteByChunkIDList(self, chunk_ids: list[str], dimension: int = 0) -> None:
        _ = dimension
        if not chunk_ids:
            return
        self._client.delete_by_query(
            index=self._index,
            body={"query": {"terms": {"chunk_id": chunk_ids}}},
            refresh=True,
            conflicts="proceed",
        )

    def DeleteByKnowledgeIDList(self, knowledge_ids: list[str], dimension: int = 0) -> None:
        _ = dimension
        if not knowledge_ids:
            return
        self._client.delete_by_query(
            index=self._index,
            body={"query": {"terms": {"knowledge_id": knowledge_ids}}},
            refresh=True,
            conflicts="proceed",
        )

    def DeleteByKnowledgeBaseID(self, knowledge_base_id: str, dimension: int = 0) -> None:
        _ = dimension
        if not knowledge_base_id:
            return
        self._client.delete_by_query(
            index=self._index,
            body={"query": {"term": {"knowledge_base_id": knowledge_base_id}}},
            refresh=True,
            conflicts="proceed",
        )

    def BatchUpdateChunkEnabledStatus(self, chunk_status: dict[str, bool]) -> None:
        for cid, enabled in (chunk_status or {}).items():
            self._client.update_by_query(
                index=self._index,
                body={
                    "query": {"term": {"chunk_id": cid}},
                    "script": {
                        "source": "ctx._source.is_enabled = params.enabled",
                        "params": {"enabled": bool(enabled)},
                    },
                },
                conflicts="proceed",
            )

    def EstimateStorageSize(self, index_infos: list[dict[str, Any]]) -> int:
        return estimate_storage_size(index_infos)

    def Retrieve(self, params: RetrieveParams) -> list[RetrieveResult]:
        if params.retriever_type == RetrieverType.KEYWORDS:
            hits = self._keyword(params)
        else:
            if self._version == "v7":
                raise RuntimeError("elasticsearch_v7 does not support vector retrieval")
            hits = self._vector(params)
        return [
            RetrieveResult(
                results=hits,
                engine_type=self._engine_type,
                retriever_type=params.retriever_type,
            )
        ]

    def _ensure_index(self, sample: list[dict[str, Any]]) -> None:
        if self._client.indices.exists(index=self._index):
            return
        props: dict[str, Any] = {
            "content": {"type": "text"},
            "knowledge_base_id": {"type": "keyword"},
            "knowledge_id": {"type": "keyword"},
            "chunk_id": {"type": "keyword"},
            "tag_id": {"type": "keyword"},
            "is_enabled": {"type": "boolean"},
            "source_id": {"type": "keyword"},
            "chunk_type": {"type": "keyword"},
            "dimension": {"type": "integer"},
        }
        if self._version == "v8":
            dim = 0
            for info in sample:
                emb = embedding_from_info(info, None)
                if emb:
                    dim = len(emb)
                    break
            if dim > 0:
                props["embedding"] = {
                    "type": "dense_vector",
                    "dims": dim,
                    "index": True,
                    "similarity": "cosine",
                }
        self._client.indices.create(
            index=self._index, mappings={"properties": props}
        )

    def _base_filter(self, params: RetrieveParams) -> list[dict[str, Any]]:
        filters: list[dict[str, Any]] = [{"term": {"is_enabled": True}}]
        if params.knowledge_base_ids:
            filters.append({"terms": {"knowledge_base_id": params.knowledge_base_ids}})
        if params.knowledge_ids:
            filters.append({"terms": {"knowledge_id": params.knowledge_ids}})
        if params.exclude_knowledge_ids:
            filters.append(
                {"bool": {"must_not": [{"terms": {"knowledge_id": params.exclude_knowledge_ids}}]}}
            )
        if params.exclude_chunk_ids:
            filters.append(
                {"bool": {"must_not": [{"terms": {"chunk_id": params.exclude_chunk_ids}}]}}
            )
        return filters

    def _keyword(self, params: RetrieveParams):
        top_k = params.top_k if params.top_k > 0 else 50
        body = {
            "size": top_k,
            "query": {
                "bool": {
                    "must": [{"match": {"content": params.query or ""}}],
                    "filter": self._base_filter(params),
                }
            },
        }
        try:
            resp = self._client.search(index=self._index, body=body)
        except Exception:  # noqa: BLE001
            # 索引不存在等：空结果
            return []
        hits = []
        for h in resp.get("hits", {}).get("hits", []):
            src = h.get("_source") or {}
            score = float(h.get("_score") or 0)
            if params.threshold > 0 and score < params.threshold:
                continue
            hits.append(
                to_index_with_score(
                    {
                        "id": h.get("_id") or src.get("chunk_id"),
                        **src,
                    },
                    score,
                    match_type=int(MatchType.KEYWORD),
                )
            )
        return hits

    def _vector(self, params: RetrieveParams):
        q_emb = list(params.embedding or [])
        if not q_emb:
            return []
        top_k = params.top_k if params.top_k > 0 else 50
        body = {
            "size": top_k,
            "knn": {
                "field": "embedding",
                "query_vector": q_emb,
                "k": top_k,
                "num_candidates": max(top_k * 2, 100),
                "filter": {"bool": {"filter": self._base_filter(params)}},
            },
        }
        try:
            resp = self._client.search(index=self._index, body=body)
        except Exception:  # noqa: BLE001
            # 回退：拉一批文档本地余弦
            rows = self._scroll_rows(params)
            return vector_hits_from_rows(rows, params)
        hits = []
        for h in resp.get("hits", {}).get("hits", []):
            src = h.get("_source") or {}
            score = float(h.get("_score") or 0)
            if params.threshold > 0 and score < params.threshold:
                continue
            hits.append(
                to_index_with_score(
                    {"id": h.get("_id") or src.get("chunk_id"), **src},
                    score,
                    match_type=int(MatchType.VECTOR),
                    vector_score=score,
                )
            )
        return hits

    def _scroll_rows(self, params: RetrieveParams) -> list[dict[str, Any]]:
        try:
            resp = self._client.search(
                index=self._index,
                body={"size": 500, "query": {"bool": {"filter": self._base_filter(params)}}},
            )
        except Exception:  # noqa: BLE001
            return []
        rows = []
        for h in resp.get("hits", {}).get("hits", []):
            src = h.get("_source") or {}
            rows.append({"id": h.get("_id"), **src})
        return rows
