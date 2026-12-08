"""启动时按 RETRIEVE_DRIVER 注册真实适配器；默认不注册空 stub。"""

from __future__ import annotations

import logging
import os

from ragbase.retrieve.engines.base import ConfigError
from ragbase.retrieve.factory import parse_retrieve_drivers
from ragbase.retrieve.kv_hybrid import KVHybridRetrieveEngine
from ragbase.retrieve.registry import RetrieveEngineRegistry
from ragbase.retrieve.types import EngineType, normalize_engine_type

logger = logging.getLogger(__name__)


def build_engine_for_type(engine_type: str, session=None) -> KVHybridRetrieveEngine:
    """按类型构造真实适配器并包一层 KVHybrid。"""
    et = normalize_engine_type(engine_type)
    raw = (engine_type or "").strip().lower()
    repo = _build_repository(et if et else raw, session=session, raw=raw)
    return KVHybridRetrieveEngine(repo, repo.EngineType())


def _build_repository(et: str, *, session=None, raw: str = ""):
    key = et or raw
    if key in (EngineType.MEMORY, "memory"):
        from ragbase.retrieve.engines.chunk_backed import ChunkBackedRetrieveEngine

        return ChunkBackedRetrieveEngine(session=session, engine_type=EngineType.MEMORY)

    if key in (EngineType.SQLITE, "sqlite"):
        from ragbase.retrieve.engines.sqlite import SQLiteRetrieveEngine

        return SQLiteRetrieveEngine(session=session)

    if key in (EngineType.POSTGRES, "postgres"):
        from ragbase.retrieve.engines.postgres import PostgresRetrieveEngine

        return PostgresRetrieveEngine(session=session)

    if key in (EngineType.ELASTICSEARCH_V7, "elasticsearch_v7", "elasticsearch"):
        from ragbase.retrieve.engines.elasticsearch import ElasticsearchRetrieveEngine

        # 无版本后缀时按 v8 能力；显式 v7 走关键词-only
        ver = "v7" if key in (EngineType.ELASTICSEARCH_V7, "elasticsearch_v7") else "v8"
        if key == "elasticsearch":
            ver = "v8"
        return ElasticsearchRetrieveEngine(version=ver, session=session)

    if key in (EngineType.ELASTICSEARCH_V8, "elasticsearch_v8"):
        from ragbase.retrieve.engines.elasticsearch import ElasticsearchRetrieveEngine

        return ElasticsearchRetrieveEngine(version="v8", session=session)

    if key in (EngineType.OPENSEARCH, "opensearch"):
        from ragbase.retrieve.engines.opensearch import OpenSearchRetrieveEngine

        return OpenSearchRetrieveEngine(session=session)

    if key in (EngineType.QDRANT, "qdrant"):
        from ragbase.retrieve.engines.qdrant import QdrantRetrieveEngine

        return QdrantRetrieveEngine(session=session)

    if key in (EngineType.MILVUS, "milvus"):
        from ragbase.retrieve.engines.milvus import MilvusRetrieveEngine

        return MilvusRetrieveEngine(session=session)

    if key in (EngineType.WEAVIATE, "weaviate"):
        from ragbase.retrieve.engines.weaviate import WeaviateRetrieveEngine

        return WeaviateRetrieveEngine(session=session)

    if key in (EngineType.DORIS, "doris"):
        from ragbase.retrieve.engines.doris import DorisRetrieveEngine

        return DorisRetrieveEngine(session=session)

    if key in (EngineType.TENCENT_VECTORDB, "tencent_vectordb"):
        from ragbase.retrieve.engines.tencent_vectordb import TencentVectorDBRetrieveEngine

        return TencentVectorDBRetrieveEngine(session=session)

    raise ConfigError(f"unsupported retrieve engine type: {engine_type}")


def init_retrieve_engine_registry(
    drivers: list[str] | None = None,
    session=None,
    *,
    register_all_stubs: bool = False,
    register_dev_fallback: bool | None = None,
) -> RetrieveEngineRegistry:
    """
    只注册 RETRIEVE_DRIVER 里能成功构造的引擎。
    单个驱动失败：记日志并跳过，不阻断启动（对齐 Go）。
    register_all_stubs 已废弃：保留参数兼容，忽略其 True（不再挂假引擎）。
    """
    _ = register_all_stubs
    registry = RetrieveEngineRegistry()
    seen: set[str] = set()
    for driver in drivers if drivers is not None else parse_retrieve_drivers():
        et = normalize_engine_type(driver)
        # memory 别名落到 memory；sqlite 保持 sqlite
        key = EngineType.MEMORY if et == EngineType.MEMORY else (et or driver)
        if key in seen:
            continue
        try:
            svc = build_engine_for_type(driver, session=session)
            registry.Register(svc)
            seen.add(svc.EngineType())
        except Exception as exc:  # noqa: BLE001
            logger.warning("skip retrieve driver %s: %s", driver, exc)
            continue

    if register_dev_fallback is None:
        register_dev_fallback = os.environ.get("RAGBASE_RETRIEVE_DEV_FALLBACK", "").strip() in (
            "1",
            "true",
            "yes",
            "on",
        )
    if register_dev_fallback:
        for fallback in (EngineType.MEMORY, EngineType.SQLITE):
            if fallback in seen:
                continue
            try:
                svc = build_engine_for_type(fallback, session=session)
                registry.Register(svc)
                seen.add(svc.EngineType())
            except Exception as exc:  # noqa: BLE001
                logger.warning("dev fallback %s failed: %s", fallback, exc)
    return registry
