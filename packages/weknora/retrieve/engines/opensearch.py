"""OpenSearch 适配器（关键词 + k-NN 向量）。"""

from __future__ import annotations

import logging
from typing import Any

from weknora.retrieve.engines.base import (
    ConfigError,
    embedding_from_info,
    estimate_storage_size,
    to_index_with_score,
    vector_hits_from_rows,
)
from weknora.retrieve.engines.env_config import opensearch_config
from weknora.retrieve.types import (
    ENGINE_SUPPORT,
    EngineType,
    RetrieveParams,
    RetrieveResult,
    RetrieverType,
)
from weknora.types.models import MatchType

logger = logging.getLogger(__name__)


class OpenSearchRetrieveEngine:
    def __init__(self, session=None, config: dict[str, Any] | None = None):
        _ = session
        cfg = config or opensearch_config()
        if not cfg.get("addr"):
            raise ConfigError(
                "opensearch requires OPENSEARCH_ADDR "
                "(and optional USERNAME/PASSWORD/INDEX)"
            )
        try:
            from opensearchpy import OpenSearch  # type: ignore
        except ImportError as exc:
            raise ConfigError(
                "opensearch-py required; "
                "install with: pip install 'duty-platform[retrieve-opensearch]'"
            ) from exc
        http_auth = None
        if cfg.get("username"):
            http_auth = (cfg["username"], cfg.get("password") or "")
        self._client = OpenSearch(
            hosts=[cfg["addr"]],
            http_auth=http_auth,
            use_ssl=str(cfg["addr"]).startswith("https"),
            verify_certs=not bool(cfg.get("insecure_skip_verify")),
        )
        self._index = cfg.get("index") or "WeKnora"

    def set_session(self, session) -> None:
        _ = session

    def EngineType(self) -> str:
        return EngineType.OPENSEARCH

    def Support(self) -> list[str]:
        return list(ENGINE_SUPPORT[EngineType.OPENSEARCH])

    def Save(self, index_info: dict[str, Any], params: dict[str, Any] | None = None) -> None:
        self.BatchSave([index_info], params)

    def BatchSave(
        self, index_infos: list[dict[str, Any]], params: dict[str, Any] | None = None
    ) -> None:
        if not index_infos:
            return
        self._ensure_index(index_infos)
        body: list[dict[str, Any]] = []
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
            }
            if emb:
                doc["embedding"] = emb
            body.append({"index": {"_index": self._index, "_id": rid}})
            body.append(doc)
        if body:
            self._client.bulk(body=body, refresh=True)

    def DeleteByChunkIDList(self, chunk_ids: list[str], dimension: int = 0) -> None:
        _ = dimension
        if chunk_ids:
            self._client.delete_by_query(
                index=self._index,
                body={"query": {"terms": {"chunk_id": chunk_ids}}},
                refresh=True,
            )

    def DeleteByKnowledgeIDList(self, knowledge_ids: list[str], dimension: int = 0) -> None:
        _ = dimension
        if knowledge_ids:
            self._client.delete_by_query(
                index=self._index,
                body={"query": {"terms": {"knowledge_id": knowledge_ids}}},
                refresh=True,
            )

    def DeleteByKnowledgeBaseID(self, knowledge_base_id: str, dimension: int = 0) -> None:
        _ = dimension
        if knowledge_base_id:
            self._client.delete_by_query(
                index=self._index,
                body={"query": {"term": {"knowledge_base_id": knowledge_base_id}}},
                refresh=True,
            )

    def BatchUpdateChunkEnabledStatus(self, chunk_status: dict[str, bool]) -> None:
        for cid, enabled in (chunk_status or {}).items():
            self._client.update_by_query(
                index=self._index,
                body={
                    "query": {"term": {"chunk_id": cid}},
                    "script": {
                        "source": "ctx._source.is_enabled = params.e",
                        "params": {"e": bool(enabled)},
                    },
                },
            )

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
                engine_type=EngineType.OPENSEARCH,
                retriever_type=params.retriever_type,
            )
        ]

    def _ensure_index(self, sample: list[dict[str, Any]]) -> None:
        if self._client.indices.exists(index=self._index):
            return
        dim = 0
        for info in sample:
            emb = embedding_from_info(info, None)
            if emb:
                dim = len(emb)
                break
        body: dict[str, Any] = {
            "mappings": {
                "properties": {
                    "content": {"type": "text"},
                    "knowledge_base_id": {"type": "keyword"},
                    "knowledge_id": {"type": "keyword"},
                    "chunk_id": {"type": "keyword"},
                    "tag_id": {"type": "keyword"},
                    "is_enabled": {"type": "boolean"},
                    "source_id": {"type": "keyword"},
                    "chunk_type": {"type": "keyword"},
                }
            }
        }
        if dim > 0:
            body["settings"] = {"index": {"knn": True}}
            body["mappings"]["properties"]["embedding"] = {
                "type": "knn_vector",
                "dimension": dim,
                "method": {"name": "hnsw", "space_type": "cosinesimil", "engine": "nmslib"},
            }
        self._client.indices.create(index=self._index, body=body)

    def _filters(self, params: RetrieveParams) -> list[dict[str, Any]]:
        filters: list[dict[str, Any]] = [{"term": {"is_enabled": True}}]
        if params.knowledge_base_ids:
            filters.append({"terms": {"knowledge_base_id": params.knowledge_base_ids}})
        if params.knowledge_ids:
            filters.append({"terms": {"knowledge_id": params.knowledge_ids}})
        return filters

    def _keyword(self, params: RetrieveParams):
        top_k = params.top_k if params.top_k > 0 else 50
        try:
            resp = self._client.search(
                index=self._index,
                body={
                    "size": top_k,
                    "query": {
                        "bool": {
                            "must": [{"match": {"content": params.query or ""}}],
                            "filter": self._filters(params),
                        }
                    },
                },
            )
        except Exception:  # noqa: BLE001
            return []
        out = []
        for h in resp.get("hits", {}).get("hits", []):
            src = h.get("_source") or {}
            score = float(h.get("_score") or 0)
            if params.threshold > 0 and score < params.threshold:
                continue
            out.append(
                to_index_with_score(
                    {"id": h.get("_id"), **src},
                    score,
                    match_type=int(MatchType.KEYWORD),
                )
            )
        return out

    def _vector(self, params: RetrieveParams):
        q_emb = list(params.embedding or [])
        if not q_emb:
            return []
        top_k = params.top_k if params.top_k > 0 else 50
        try:
            resp = self._client.search(
                index=self._index,
                body={
                    "size": top_k,
                    "query": {
                        "bool": {
                            "filter": self._filters(params),
                            "must": [
                                {
                                    "knn": {
                                        "embedding": {
                                            "vector": q_emb,
                                            "k": top_k,
                                        }
                                    }
                                }
                            ],
                        }
                    },
                },
            )
        except Exception:  # noqa: BLE001
            rows = []
            try:
                resp = self._client.search(
                    index=self._index,
                    body={"size": 500, "query": {"bool": {"filter": self._filters(params)}}},
                )
                for h in resp.get("hits", {}).get("hits", []):
                    rows.append({"id": h.get("_id"), **(h.get("_source") or {})})
            except Exception:  # noqa: BLE001
                return []
            return vector_hits_from_rows(rows, params)
        out = []
        for h in resp.get("hits", {}).get("hits", []):
            src = h.get("_source") or {}
            score = float(h.get("_score") or 0)
            if params.threshold > 0 and score < params.threshold:
                continue
            out.append(
                to_index_with_score(
                    {"id": h.get("_id"), **src},
                    score,
                    match_type=int(MatchType.VECTOR),
                    vector_score=score,
                )
            )
        return out
