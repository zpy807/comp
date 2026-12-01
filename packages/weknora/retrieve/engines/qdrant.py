"""Qdrant 适配器：按维度分 collection（{prefix}_{dim}）；关键词 MatchText 或本地 BM25。"""

from __future__ import annotations

import logging
import uuid
from typing import Any

from weknora.retrieve.engines.base import (
    ConfigError,
    embedding_from_info,
    estimate_storage_size,
    keyword_hits_from_rows,
    to_index_with_score,
)
from weknora.retrieve.engines.env_config import qdrant_config
from weknora.retrieve.types import (
    ENGINE_SUPPORT,
    EngineType,
    RetrieveParams,
    RetrieveResult,
    RetrieverType,
)
from weknora.types.models import MatchType

logger = logging.getLogger(__name__)


class QdrantRetrieveEngine:
    def __init__(self, session=None, config: dict[str, Any] | None = None):
        _ = session
        cfg = config or qdrant_config()
        if not cfg.get("host"):
            raise ConfigError(
                "qdrant requires QDRANT_HOST (and optional PORT/COLLECTION/API_KEY/USE_TLS)"
            )
        try:
            from qdrant_client import QdrantClient  # type: ignore
        except ImportError as exc:
            raise ConfigError(
                "qdrant-client required; "
                "install with: pip install 'duty-platform[retrieve-qdrant]'"
            ) from exc
        port = int(cfg.get("port") or 6334)
        # qdrant-client 默认走 REST；优先 REST 端口
        rest_port = int(cfg.get("rest_port") or 6333)
        self._client = QdrantClient(
            host=cfg["host"],
            port=rest_port,
            api_key=cfg.get("api_key") or None,
            https=bool(cfg.get("use_tls")),
            prefer_grpc=False,
        )
        self._prefix = cfg.get("collection") or "weknora_embeddings"
        self._grpc_port = port

    def set_session(self, session) -> None:
        _ = session

    def EngineType(self) -> str:
        return EngineType.QDRANT

    def Support(self) -> list[str]:
        return list(ENGINE_SUPPORT[EngineType.QDRANT])

    def _collection(self, dimension: int) -> str:
        return f"{self._prefix}_{int(dimension)}"

    def _ensure_collection(self, dimension: int) -> None:
        from qdrant_client.http import models as qm  # type: ignore

        name = self._collection(dimension)
        existing = {c.name for c in self._client.get_collections().collections}
        if name in existing:
            return
        self._client.create_collection(
            collection_name=name,
            vectors_config=qm.VectorParams(size=dimension, distance=qm.Distance.COSINE),
        )

    def Save(self, index_info: dict[str, Any], params: dict[str, Any] | None = None) -> None:
        self.BatchSave([index_info], params)

    def BatchSave(
        self, index_infos: list[dict[str, Any]], params: dict[str, Any] | None = None
    ) -> None:
        from qdrant_client.http import models as qm  # type: ignore

        by_dim: dict[int, list] = {}
        for info in index_infos or []:
            emb = embedding_from_info(info, params)
            if not emb:
                continue
            dim = int(info.get("dimension") or len(emb))
            by_dim.setdefault(dim, []).append((info, emb))
        for dim, items in by_dim.items():
            self._ensure_collection(dim)
            points = []
            for info, emb in items:
                rid = str(info.get("id") or info.get("chunk_id") or uuid.uuid4())
                points.append(
                    qm.PointStruct(
                        id=_point_id(rid),
                        vector=emb,
                        payload={
                            "content": info.get("content") or "",
                            "knowledge_base_id": info.get("knowledge_base_id") or "",
                            "knowledge_id": info.get("knowledge_id") or "",
                            "chunk_id": info.get("chunk_id") or rid,
                            "tag_id": info.get("tag_id") or "",
                            "is_enabled": bool(info.get("is_enabled", True)),
                            "source_id": info.get("source_id") or rid,
                            "chunk_type": info.get("chunk_type") or "text",
                            "raw_id": rid,
                        },
                    )
                )
            if points:
                self._client.upsert(collection_name=self._collection(dim), points=points)

    def DeleteByChunkIDList(self, chunk_ids: list[str], dimension: int = 0) -> None:
        self._delete_by_field("chunk_id", chunk_ids, dimension)

    def DeleteByKnowledgeIDList(self, knowledge_ids: list[str], dimension: int = 0) -> None:
        self._delete_by_field("knowledge_id", knowledge_ids, dimension)

    def DeleteByKnowledgeBaseID(self, knowledge_base_id: str, dimension: int = 0) -> None:
        if not knowledge_base_id:
            return
        self._delete_by_field("knowledge_base_id", [knowledge_base_id], dimension)

    def _delete_by_field(self, field: str, values: list[str], dimension: int) -> None:
        from qdrant_client.http import models as qm  # type: ignore

        if not values:
            return
        for name in self._target_collections(dimension):
            try:
                self._client.delete(
                    collection_name=name,
                    points_selector=qm.FilterSelector(
                        filter=qm.Filter(
                            must=[qm.FieldCondition(key=field, match=qm.MatchAny(any=values))]
                        )
                    ),
                )
            except Exception as exc:  # noqa: BLE001
                logger.debug("qdrant delete skip %s: %s", name, exc)

    def BatchUpdateChunkEnabledStatus(self, chunk_status: dict[str, bool]) -> None:
        from qdrant_client.http import models as qm  # type: ignore

        for name in self._all_collections():
            for cid, enabled in (chunk_status or {}).items():
                try:
                    self._client.set_payload(
                        collection_name=name,
                        payload={"is_enabled": bool(enabled)},
                        points=qm.FilterSelector(
                            filter=qm.Filter(
                                must=[
                                    qm.FieldCondition(
                                        key="chunk_id", match=qm.MatchValue(value=cid)
                                    )
                                ]
                            )
                        ),
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.debug("qdrant set_payload skip: %s", exc)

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
                engine_type=EngineType.QDRANT,
                retriever_type=params.retriever_type,
            )
        ]

    def _vector(self, params: RetrieveParams):
        from qdrant_client.http import models as qm  # type: ignore

        q_emb = list(params.embedding or [])
        if not q_emb:
            return []
        dim = len(q_emb)
        name = self._collection(dim)
        top_k = params.top_k if params.top_k > 0 else 50
        try:
            resp = self._client.search(
                collection_name=name,
                query_vector=q_emb,
                limit=top_k,
                query_filter=self._filter(params),
                with_payload=True,
            )
        except Exception as exc:  # noqa: BLE001
            logger.debug("qdrant search failed: %s", exc)
            return []
        hits = []
        for pt in resp:
            payload = dict(pt.payload or {})
            score = float(pt.score or 0)
            if params.threshold > 0 and score < params.threshold:
                continue
            hits.append(
                to_index_with_score(
                    {
                        "id": payload.get("raw_id") or payload.get("chunk_id") or str(pt.id),
                        **payload,
                    },
                    score,
                    match_type=int(MatchType.VECTOR),
                    vector_score=score,
                )
            )
        return hits

    def _keyword(self, params: RetrieveParams):
        from qdrant_client.http import models as qm  # type: ignore

        # 优先 MatchText；失败则 scroll + 本地 BM25
        rows: list[dict[str, Any]] = []
        for name in self._all_collections():
            try:
                points, _ = self._client.scroll(
                    collection_name=name,
                    scroll_filter=self._filter(params),
                    limit=500,
                    with_payload=True,
                    with_vectors=False,
                )
                for pt in points:
                    payload = dict(pt.payload or {})
                    rows.append(
                        {
                            "id": payload.get("raw_id") or payload.get("chunk_id"),
                            **payload,
                        }
                    )
            except Exception as exc:  # noqa: BLE001
                logger.debug("qdrant scroll skip %s: %s", name, exc)
        # 尝试 MatchText 缩小集合（部分部署无全文索引）
        query = (params.query or "").strip()
        if query:
            try:
                narrowed = []
                for name in self._all_collections():
                    points, _ = self._client.scroll(
                        collection_name=name,
                        scroll_filter=qm.Filter(
                            must=[
                                *(self._filter(params).must if self._filter(params) else []),
                                qm.FieldCondition(
                                    key="content", match=qm.MatchText(text=query)
                                ),
                            ]
                        ),
                        limit=200,
                        with_payload=True,
                    )
                    for pt in points:
                        payload = dict(pt.payload or {})
                        narrowed.append(
                            {
                                "id": payload.get("raw_id") or payload.get("chunk_id"),
                                **payload,
                            }
                        )
                if narrowed:
                    rows = narrowed
            except Exception:  # noqa: BLE001
                pass
        return keyword_hits_from_rows(rows, params)

    def _filter(self, params: RetrieveParams):
        from qdrant_client.http import models as qm  # type: ignore

        must = [
            qm.FieldCondition(key="is_enabled", match=qm.MatchValue(value=True)),
        ]
        if params.knowledge_base_ids:
            must.append(
                qm.FieldCondition(
                    key="knowledge_base_id", match=qm.MatchAny(any=params.knowledge_base_ids)
                )
            )
        if params.knowledge_ids:
            must.append(
                qm.FieldCondition(
                    key="knowledge_id", match=qm.MatchAny(any=params.knowledge_ids)
                )
            )
        must_not = []
        if params.exclude_knowledge_ids:
            must_not.append(
                qm.FieldCondition(
                    key="knowledge_id", match=qm.MatchAny(any=params.exclude_knowledge_ids)
                )
            )
        if params.exclude_chunk_ids:
            must_not.append(
                qm.FieldCondition(
                    key="chunk_id", match=qm.MatchAny(any=params.exclude_chunk_ids)
                )
            )
        return qm.Filter(must=must, must_not=must_not or None)

    def _all_collections(self) -> list[str]:
        try:
            return [
                c.name
                for c in self._client.get_collections().collections
                if c.name.startswith(self._prefix + "_")
            ]
        except Exception:  # noqa: BLE001
            return []

    def _target_collections(self, dimension: int) -> list[str]:
        if dimension and dimension > 0:
            return [self._collection(dimension)]
        return self._all_collections()


def _point_id(raw: str):
    """Qdrant point id：UUID 或无符号整数哈希。"""
    try:
        return str(uuid.UUID(raw))
    except ValueError:
        return str(uuid.uuid5(uuid.NAMESPACE_URL, raw))
