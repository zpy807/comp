"""Weaviate 适配器（weaviate-client v4）。"""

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
from ragbase.retrieve.engines.env_config import weaviate_config
from ragbase.retrieve.types import (
    ENGINE_SUPPORT,
    EngineType,
    RetrieveParams,
    RetrieveResult,
    RetrieverType,
)
from ragbase.types.models import MatchType

logger = logging.getLogger(__name__)


class WeaviateRetrieveEngine:
    def __init__(self, session=None, config: dict[str, Any] | None = None):
        _ = session
        cfg = config or weaviate_config()
        if not cfg.get("host"):
            raise ConfigError(
                "weaviate requires WEAVIATE_HOST "
                "(and optional SCHEME/API_KEY/COLLECTION/GRPC_ADDRESS)"
            )
        try:
            import weaviate  # type: ignore
            from weaviate.classes.init import Auth  # type: ignore
        except ImportError as exc:
            raise ConfigError(
                "weaviate-client required; "
                "install with: pip install 'duty-platform[retrieve-weaviate]'"
            ) from exc
        host = cfg["host"]
        # host 可能是 host:port
        if "://" in host:
            url = host
        else:
            url = f"{cfg.get('scheme') or 'http'}://{host}"
        auth = None
        if cfg.get("auth_enabled") or cfg.get("api_key"):
            auth = Auth.api_key(cfg.get("api_key") or "")
        self._client = weaviate.connect_to_custom(
            http_host=_host_only(url),
            http_port=_port_of(url, 8080),
            http_secure=url.startswith("https"),
            grpc_host=_grpc_host(cfg),
            grpc_port=_grpc_port(cfg),
            grpc_secure=url.startswith("https"),
            auth_credentials=auth,
        )
        self._collection_name = cfg.get("collection") or "Ragbase"
        self._ensured_dims: set[int] = set()

    def set_session(self, session) -> None:
        _ = session

    def EngineType(self) -> str:
        return EngineType.WEAVIATE

    def Support(self) -> list[str]:
        return list(ENGINE_SUPPORT[EngineType.WEAVIATE])

    def _coll_name(self, dimension: int) -> str:
        return f"{self._collection_name}_{dimension}"

    def _ensure(self, dimension: int) -> Any:
        from weaviate.classes.config import Configure, DataType, Property  # type: ignore

        name = self._coll_name(dimension)
        if self._client.collections.exists(name):
            return self._client.collections.get(name)
        self._client.collections.create(
            name=name,
            properties=[
                Property(name="content", data_type=DataType.TEXT),
                Property(name="knowledge_base_id", data_type=DataType.TEXT),
                Property(name="knowledge_id", data_type=DataType.TEXT),
                Property(name="chunk_id", data_type=DataType.TEXT),
                Property(name="tag_id", data_type=DataType.TEXT),
                Property(name="is_enabled", data_type=DataType.BOOL),
                Property(name="source_id", data_type=DataType.TEXT),
                Property(name="chunk_type", data_type=DataType.TEXT),
            ],
            vectorizer_config=Configure.Vectorizer.none(),
        )
        self._ensured_dims.add(dimension)
        return self._client.collections.get(name)

    def Save(self, index_info: dict[str, Any], params: dict[str, Any] | None = None) -> None:
        self.BatchSave([index_info], params)

    def BatchSave(
        self, index_infos: list[dict[str, Any]], params: dict[str, Any] | None = None
    ) -> None:
        by_dim: dict[int, list[tuple[dict[str, Any], list[float]]]] = {}
        for info in index_infos or []:
            emb = embedding_from_info(info, params)
            if not emb:
                continue
            dim = int(info.get("dimension") or len(emb))
            by_dim.setdefault(dim, []).append((info, emb))
        for dim, items in by_dim.items():
            coll = self._ensure(dim)
            with coll.batch.dynamic() as batch:
                for info, emb in items:
                    rid = str(info.get("id") or info.get("chunk_id") or "")
                    batch.add_object(
                        properties={
                            "content": info.get("content") or "",
                            "knowledge_base_id": info.get("knowledge_base_id") or "",
                            "knowledge_id": info.get("knowledge_id") or "",
                            "chunk_id": info.get("chunk_id") or rid,
                            "tag_id": info.get("tag_id") or "",
                            "is_enabled": bool(info.get("is_enabled", True)),
                            "source_id": info.get("source_id") or rid,
                            "chunk_type": info.get("chunk_type") or "text",
                        },
                        vector=emb,
                        uuid=rid if _is_uuid(rid) else None,
                    )

    def DeleteByChunkIDList(self, chunk_ids: list[str], dimension: int = 0) -> None:
        self._delete("chunk_id", chunk_ids, dimension)

    def DeleteByKnowledgeIDList(self, knowledge_ids: list[str], dimension: int = 0) -> None:
        self._delete("knowledge_id", knowledge_ids, dimension)

    def DeleteByKnowledgeBaseID(self, knowledge_base_id: str, dimension: int = 0) -> None:
        if knowledge_base_id:
            self._delete("knowledge_base_id", [knowledge_base_id], dimension)

    def _delete(self, field: str, values: list[str], dimension: int) -> None:
        from weaviate.classes.query import Filter  # type: ignore

        if not values:
            return
        for name in self._names(dimension):
            try:
                coll = self._client.collections.get(name)
                coll.data.delete_many(where=Filter.by_property(field).contains_any(values))
            except Exception as exc:  # noqa: BLE001
                logger.debug("weaviate delete skip: %s", exc)

    def BatchUpdateChunkEnabledStatus(self, chunk_status: dict[str, bool]) -> None:
        _ = chunk_status
        logger.debug("weaviate BatchUpdateChunkEnabledStatus: reindex recommended")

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
                engine_type=EngineType.WEAVIATE,
                retriever_type=params.retriever_type,
            )
        ]

    def _vector(self, params: RetrieveParams):
        from weaviate.classes.query import Filter, MetadataQuery  # type: ignore

        q_emb = list(params.embedding or [])
        if not q_emb:
            return []
        coll = self._ensure(len(q_emb))
        top_k = params.top_k if params.top_k > 0 else 50
        where = Filter.by_property("is_enabled").equal(True)
        if params.knowledge_base_ids:
            where = where & Filter.by_property("knowledge_base_id").contains_any(
                params.knowledge_base_ids
            )
        res = coll.query.near_vector(
            near_vector=q_emb,
            limit=top_k,
            filters=where,
            return_metadata=MetadataQuery(distance=True),
        )
        hits = []
        for obj in res.objects:
            props = dict(obj.properties or {})
            dist = float(getattr(obj.metadata, "distance", 0) or 0)
            score = max(0.0, 1.0 - dist)
            if params.threshold > 0 and score < params.threshold:
                continue
            hits.append(
                to_index_with_score(
                    {"id": props.get("chunk_id") or str(obj.uuid), **props},
                    score,
                    match_type=int(MatchType.VECTOR),
                    vector_score=score,
                )
            )
        return hits

    def _keyword(self, params: RetrieveParams):
        from weaviate.classes.query import Filter  # type: ignore

        rows: list[dict[str, Any]] = []
        for name in self._names(0):
            try:
                coll = self._client.collections.get(name)
                where = Filter.by_property("is_enabled").equal(True)
                if params.knowledge_base_ids:
                    where = where & Filter.by_property("knowledge_base_id").contains_any(
                        params.knowledge_base_ids
                    )
                res = coll.query.fetch_objects(limit=500, filters=where)
                for obj in res.objects:
                    props = dict(obj.properties or {})
                    rows.append({"id": props.get("chunk_id") or str(obj.uuid), **props})
            except Exception as exc:  # noqa: BLE001
                logger.debug("weaviate keyword skip: %s", exc)
        return keyword_hits_from_rows(rows, params)

    def _names(self, dimension: int) -> list[str]:
        try:
            all_names = list(self._client.collections.list_all().keys())
        except Exception:  # noqa: BLE001
            return []
        if dimension > 0:
            name = self._coll_name(dimension)
            return [name] if name in all_names else []
        prefix = self._collection_name + "_"
        return [n for n in all_names if n.startswith(prefix)]


def _host_only(url: str) -> str:
    from urllib.parse import urlparse

    p = urlparse(url if "://" in url else f"http://{url}")
    return p.hostname or "localhost"


def _port_of(url: str, default: int) -> int:
    from urllib.parse import urlparse

    p = urlparse(url if "://" in url else f"http://{url}")
    return int(p.port or default)


def _grpc_host(cfg: dict[str, Any]) -> str:
    raw = cfg.get("grpc_address") or ""
    if not raw:
        return _host_only(cfg.get("host") or "localhost")
    return raw.split(":")[0]


def _grpc_port(cfg: dict[str, Any]) -> int:
    raw = cfg.get("grpc_address") or ""
    if ":" in raw:
        try:
            return int(raw.rsplit(":", 1)[-1])
        except ValueError:
            return 50051
    return 50051


def _is_uuid(value: str) -> bool:
    import uuid

    try:
        uuid.UUID(value)
        return True
    except ValueError:
        return False
