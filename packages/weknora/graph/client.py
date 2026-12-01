"""图谱客户端初始化与仓库选择。"""

from __future__ import annotations

import logging
import threading

from weknora.graph.config import (
    graph_backend,
    neo4j_connect_retries,
    neo4j_enabled,
    neo4j_password,
    neo4j_uri,
    neo4j_username,
)
from weknora.graph.memory import MemoryGraphRepository
from weknora.graph.repository import NullGraphRepository

logger = logging.getLogger(__name__)

_driver = None
_driver_lock = threading.Lock()
_memory_singleton: MemoryGraphRepository | None = None


def is_neo4j_driver_ready() -> bool:
    return _driver is not None


def get_memory_repository() -> MemoryGraphRepository:
    global _memory_singleton
    if _memory_singleton is None:
        _memory_singleton = MemoryGraphRepository()
    return _memory_singleton


def reset_memory_repository() -> MemoryGraphRepository:
    global _memory_singleton
    _memory_singleton = MemoryGraphRepository()
    return _memory_singleton


def init_neo4j_client(*, force: bool = False):
    """对齐 initNeo4jClient：未启用返回 None；启用则带重试建连。"""
    global _driver
    with _driver_lock:
        if _driver is not None and not force:
            return _driver
        if not neo4j_enabled():
            _driver = None
            return None
        try:
            from weknora.graph.neo4j_repo import create_neo4j_driver

            _driver = create_neo4j_driver(
                neo4j_uri(),
                neo4j_username(),
                neo4j_password(),
                retries=neo4j_connect_retries(),
            )
            return _driver
        except Exception as exc:  # noqa: BLE001
            logger.warning("init neo4j client failed: %s", exc)
            _driver = None
            return None


def close_neo4j_client() -> None:
    global _driver
    with _driver_lock:
        if _driver is not None:
            try:
                _driver.close()
            except Exception:  # noqa: BLE001
                pass
            _driver = None


def select_repository():
    """
    - WEKNORA_GRAPH_BACKEND=memory → MemoryGraphRepository
    - NEO4J_ENABLE=true 且连上 → Neo4jGraphRepository
    - 否则 NullGraphRepository（写/内部搜 no-op；SearchGraph=None→503）
    """
    backend = graph_backend()
    if backend == "memory":
        return get_memory_repository()

    if neo4j_enabled():
        driver = init_neo4j_client()
        if driver is not None:
            try:
                from weknora.graph.neo4j_repo import Neo4jGraphRepository

                return Neo4jGraphRepository(driver)
            except Exception as exc:  # noqa: BLE001
                logger.warning("neo4j repository unavailable: %s", exc)
        # 启用了但连不上：仍返回 Null（对齐 nil driver 行为）
        return NullGraphRepository()

    return NullGraphRepository()
