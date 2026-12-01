"""Apache Doris 适配器：经 MySQL 协议写入/检索；完整 Stream Load 可后续补齐。"""

from __future__ import annotations

import json
import logging
from typing import Any

from weknora.retrieve.engines.base import (
    ConfigError,
    embedding_from_info,
    estimate_storage_size,
    keyword_hits_from_rows,
    vector_hits_from_rows,
)
from weknora.retrieve.engines.env_config import doris_config
from weknora.retrieve.types import (
    ENGINE_SUPPORT,
    EngineType,
    RetrieveParams,
    RetrieveResult,
    RetrieverType,
)

logger = logging.getLogger(__name__)


class DorisRetrieveEngine:
    """用 pymysql 连 FE MySQL 口；向量检索当前为拉回后 Python 余弦（JDBC/ANN 为后续缺口）。"""

    def __init__(self, session=None, config: dict[str, Any] | None = None):
        _ = session
        cfg = config or doris_config()
        if not cfg.get("addr"):
            raise ConfigError(
                "doris requires DORIS_ADDR (host:port) and optional "
                "DATABASE/USERNAME/PASSWORD/TABLE_PREFIX"
            )
        try:
            import pymysql  # type: ignore
        except ImportError as exc:
            raise ConfigError(
                "pymysql required for Doris MySQL protocol; "
                "install pymysql or use another RETRIEVE_DRIVER"
            ) from exc
        host, port = _split_addr(cfg["addr"], 9030)
        self._pymysql = pymysql
        self._conn_kwargs = {
            "host": host,
            "port": port,
            "user": cfg.get("username") or "root",
            "password": cfg.get("password") or "",
            "database": cfg.get("database") or "weknora",
            "charset": "utf8mb4",
            "autocommit": True,
        }
        self._prefix = cfg.get("table_prefix") or "weknora_embeddings"
        self._http_port = int(cfg.get("http_port") or 8030)
        # 探测连接
        conn = self._connect()
        conn.close()

    def set_session(self, session) -> None:
        _ = session

    def EngineType(self) -> str:
        return EngineType.DORIS

    def Support(self) -> list[str]:
        return list(ENGINE_SUPPORT[EngineType.DORIS])

    def _table(self, dimension: int) -> str:
        return f"{self._prefix}_{int(dimension)}"

    def _connect(self):
        return self._pymysql.connect(**self._conn_kwargs)

    def _ensure(self, dimension: int) -> None:
        table = self._table(dimension)
        ddl = f"""
        CREATE TABLE IF NOT EXISTS {table} (
            id VARCHAR(64),
            content STRING,
            embedding STRING,
            dimension INT,
            knowledge_base_id VARCHAR(64),
            knowledge_id VARCHAR(64),
            chunk_id VARCHAR(64),
            tag_id VARCHAR(64),
            is_enabled BOOLEAN,
            source_id VARCHAR(64),
            chunk_type VARCHAR(32)
        )
        DUPLICATE KEY(id)
        DISTRIBUTED BY HASH(id) BUCKETS 8
        PROPERTIES ("replication_num" = "1")
        """
        conn = self._connect()
        try:
            with conn.cursor() as cur:
                cur.execute(ddl)
        finally:
            conn.close()

    def Save(self, index_info: dict[str, Any], params: dict[str, Any] | None = None) -> None:
        self.BatchSave([index_info], params)

    def BatchSave(
        self, index_infos: list[dict[str, Any]], params: dict[str, Any] | None = None
    ) -> None:
        by_dim: dict[int, list[tuple]] = {}
        for info in index_infos or []:
            emb = embedding_from_info(info, params)
            if not emb:
                continue
            dim = int(info.get("dimension") or len(emb))
            rid = str(info.get("id") or info.get("chunk_id") or "")
            by_dim.setdefault(dim, []).append(
                (
                    rid,
                    info.get("content") or "",
                    json.dumps(emb),
                    dim,
                    info.get("knowledge_base_id") or "",
                    info.get("knowledge_id") or "",
                    info.get("chunk_id") or rid,
                    info.get("tag_id") or "",
                    1 if info.get("is_enabled", True) else 0,
                    info.get("source_id") or rid,
                    info.get("chunk_type") or "text",
                )
            )
        conn = self._connect()
        try:
            with conn.cursor() as cur:
                for dim, rows in by_dim.items():
                    self._ensure(dim)
                    table = self._table(dim)
                    cur.executemany(
                        f"""
                        INSERT INTO {table}
                        (id, content, embedding, dimension, knowledge_base_id, knowledge_id,
                         chunk_id, tag_id, is_enabled, source_id, chunk_type)
                        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                        """,
                        rows,
                    )
        finally:
            conn.close()

    def DeleteByChunkIDList(self, chunk_ids: list[str], dimension: int = 0) -> None:
        self._delete("chunk_id", chunk_ids, dimension)

    def DeleteByKnowledgeIDList(self, knowledge_ids: list[str], dimension: int = 0) -> None:
        self._delete("knowledge_id", knowledge_ids, dimension)

    def DeleteByKnowledgeBaseID(self, knowledge_base_id: str, dimension: int = 0) -> None:
        if knowledge_base_id:
            self._delete("knowledge_base_id", [knowledge_base_id], dimension)

    def _delete(self, field: str, values: list[str], dimension: int) -> None:
        if not values:
            return
        conn = self._connect()
        try:
            with conn.cursor() as cur:
                for table in self._tables(dimension, cur):
                    placeholders = ",".join(["%s"] * len(values))
                    cur.execute(
                        f"DELETE FROM {table} WHERE {field} IN ({placeholders})",
                        list(values),
                    )
        finally:
            conn.close()

    def BatchUpdateChunkEnabledStatus(self, chunk_status: dict[str, bool]) -> None:
        if not chunk_status:
            return
        conn = self._connect()
        try:
            with conn.cursor() as cur:
                for table in self._tables(0, cur):
                    for cid, enabled in chunk_status.items():
                        cur.execute(
                            f"UPDATE {table} SET is_enabled=%s WHERE chunk_id=%s",
                            (1 if enabled else 0, cid),
                        )
        finally:
            conn.close()

    def EstimateStorageSize(self, index_infos: list[dict[str, Any]]) -> int:
        return estimate_storage_size(index_infos)

    def Retrieve(self, params: RetrieveParams) -> list[RetrieveResult]:
        rows = self._load_rows(params)
        if params.retriever_type == RetrieverType.KEYWORDS:
            hits = keyword_hits_from_rows(rows, params)
        else:
            hits = vector_hits_from_rows(rows, params)
        return [
            RetrieveResult(
                results=hits,
                engine_type=EngineType.DORIS,
                retriever_type=params.retriever_type,
            )
        ]

    def _load_rows(self, params: RetrieveParams) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        conn = self._connect()
        try:
            with conn.cursor() as cur:
                for table in self._tables(0, cur):
                    clauses = ["is_enabled = 1"]
                    args: list[Any] = []
                    if params.knowledge_base_ids:
                        ph = ",".join(["%s"] * len(params.knowledge_base_ids))
                        clauses.append(f"knowledge_base_id IN ({ph})")
                        args.extend(params.knowledge_base_ids)
                    sql = (
                        f"SELECT id, content, embedding, knowledge_base_id, knowledge_id, "
                        f"chunk_id, tag_id, is_enabled, source_id, chunk_type FROM {table} "
                        f"WHERE {' AND '.join(clauses)} LIMIT 2000"
                    )
                    cur.execute(sql, args)
                    for r in cur.fetchall():
                        emb = r[2]
                        if isinstance(emb, str):
                            try:
                                emb = json.loads(emb)
                            except json.JSONDecodeError:
                                emb = []
                        rows.append(
                            {
                                "id": r[0],
                                "content": r[1] or "",
                                "embedding": list(emb or []),
                                "knowledge_base_id": r[3] or "",
                                "knowledge_id": r[4] or "",
                                "chunk_id": r[5] or r[0],
                                "tag_id": r[6] or "",
                                "is_enabled": bool(r[7]),
                                "source_id": r[8] or "",
                                "chunk_type": r[9] or "text",
                                "metadata": {},
                            }
                        )
        finally:
            conn.close()
        return rows

    def _tables(self, dimension: int, cur) -> list[str]:
        if dimension > 0:
            return [self._table(dimension)]
        cur.execute("SHOW TABLES")
        names = [r[0] for r in cur.fetchall()]
        return [n for n in names if n.startswith(self._prefix + "_")]


def _split_addr(addr: str, default_port: int) -> tuple[str, int]:
    if ":" in addr:
        host, port_s = addr.rsplit(":", 1)
        try:
            return host, int(port_s)
        except ValueError:
            return addr, default_port
    return addr, default_port
