"""Neo4j / 图谱后端开关，对齐 WeKnora NEO4J_ENABLE 与 system info。"""

from __future__ import annotations

import os


def neo4j_enabled() -> bool:
    return (os.environ.get("NEO4J_ENABLE") or "").strip().lower() == "true"


def neo4j_uri() -> str:
    return (os.environ.get("NEO4J_URI") or "bolt://neo4j:7687").strip()


def neo4j_username() -> str:
    return (os.environ.get("NEO4J_USERNAME") or "neo4j").strip()


def neo4j_password() -> str:
    return os.environ.get("NEO4J_PASSWORD") or "password"


def neo4j_connect_retries() -> int:
    raw = (os.environ.get("NEO4J_CONNECT_RETRIES") or "").strip()
    if raw:
        try:
            return max(1, int(raw))
        except ValueError:
            pass
    return 30


def graph_backend() -> str:
    """memory / neo4j / auto。测试可设 WEKNORA_GRAPH_BACKEND=memory。"""
    return (os.environ.get("WEKNORA_GRAPH_BACKEND") or "auto").strip().lower()


def graph_store_available() -> bool:
    """入库抽取与 SearchNode 是否有可用后端（含测试用 memory）。"""
    if graph_backend() == "memory":
        return True
    return neo4j_enabled()


def graph_database_engine(*, driver_ready: bool | None = None) -> str:
    """对齐 getGraphDatabaseEngine：有可用 Neo4j driver 才报 Neo4j。"""
    if driver_ready is None:
        from weknora.graph.client import is_neo4j_driver_ready

        driver_ready = is_neo4j_driver_ready()
    if driver_ready:
        return "Neo4j"
    return "Not Enabled"
