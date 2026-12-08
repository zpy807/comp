"""从环境变量读取各检索引擎连接配置（命名对齐 Ragbase）。"""

from __future__ import annotations

import os
from typing import Any
from urllib.parse import quote_plus


def env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def env_int(name: str, default: int = 0) -> int:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def resolve_postgres_dsn() -> str | None:
    """优先 RETRIEVE_POSTGRES_DSN / DATABASE_URL，否则拼 DB_*。"""
    for key in ("RETRIEVE_POSTGRES_DSN", "DATABASE_URL"):
        val = env(key)
        if val:
            return val
    host = env("DB_HOST")
    if not host:
        return None
    user = env("DB_USER", "postgres")
    password = env("DB_PASSWORD", "")
    port = env("DB_PORT", "5432")
    name = env("DB_NAME", "Ragbase")
    return f"postgresql://{quote_plus(user)}:{quote_plus(password)}@{host}:{port}/{name}"


def elasticsearch_config() -> dict[str, Any]:
    return {
        "addr": env("ELASTICSEARCH_ADDR"),
        "username": env("ELASTICSEARCH_USERNAME"),
        "password": env("ELASTICSEARCH_PASSWORD"),
        "index": env("ELASTICSEARCH_INDEX", "Ragbase"),
    }


def opensearch_config() -> dict[str, Any]:
    return {
        "addr": env("OPENSEARCH_ADDR"),
        "username": env("OPENSEARCH_USERNAME"),
        "password": env("OPENSEARCH_PASSWORD"),
        "index": env("OPENSEARCH_INDEX", "Ragbase"),
        "insecure_skip_verify": env_bool("OPENSEARCH_INSECURE_SKIP_VERIFY", False),
    }


def qdrant_config() -> dict[str, Any]:
    return {
        "host": env("QDRANT_HOST"),
        "port": env_int("QDRANT_PORT", 6334),
        "rest_port": env_int("QDRANT_REST_PORT", 6333),
        "collection": env("QDRANT_COLLECTION", "ragbase_embeddings"),
        "api_key": env("QDRANT_API_KEY"),
        "use_tls": env_bool("QDRANT_USE_TLS", False),
    }


def milvus_config() -> dict[str, Any]:
    return {
        "address": env("MILVUS_ADDRESS"),
        "collection": env("MILVUS_COLLECTION", "ragbase_embeddings"),
        "metric_type": env("MILVUS_METRIC_TYPE", "IP"),
        "username": env("MILVUS_USERNAME"),
        "password": env("MILVUS_PASSWORD"),
        "db_name": env("MILVUS_DB_NAME"),
    }


def weaviate_config() -> dict[str, Any]:
    return {
        "host": env("WEAVIATE_HOST"),
        "grpc_address": env("WEAVIATE_GRPC_ADDRESS"),
        "scheme": env("WEAVIATE_SCHEME", "http"),
        "auth_enabled": env_bool("WEAVIATE_AUTH_ENABLED", False),
        "api_key": env("WEAVIATE_API_KEY"),
        "collection": env("WEAVIATE_COLLECTION", "Ragbase"),
    }


def doris_config() -> dict[str, Any]:
    return {
        "addr": env("DORIS_ADDR"),
        "http_port": env_int("DORIS_HTTP_PORT", 8030),
        "database": env("DORIS_DATABASE", "ragbase"),
        "username": env("DORIS_USERNAME", "root"),
        "password": env("DORIS_PASSWORD"),
        "table_prefix": env("DORIS_TABLE_PREFIX", "ragbase_embeddings"),
    }


def tencent_vectordb_config() -> dict[str, Any]:
    return {
        "addr": env("TENCENT_VECTORDB_ADDR"),
        "username": env("TENCENT_VECTORDB_USERNAME", "root"),
        "api_key": env("TENCENT_VECTORDB_API_KEY"),
        "database": env("TENCENT_VECTORDB_DATABASE", "ragbase"),
        "collection": env("TENCENT_VECTORDB_COLLECTION", "ragbase_embeddings"),
        "replica_number": env_int("TENCENT_VECTORDB_REPLICA_NUMBER", 1),
    }
