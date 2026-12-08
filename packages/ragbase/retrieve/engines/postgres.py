"""PostgreSQL 检索引擎：ragbase_embeddings 表；优先 pgvector / ParadeDB，否则 Python 回退。"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

from ragbase.retrieve.engines.base import (
    ConfigError,
    embedding_from_info,
    estimate_storage_size,
    keyword_hits_from_rows,
    vector_hits_from_rows,
)
from ragbase.retrieve.engines.env_config import resolve_postgres_dsn
from ragbase.retrieve.types import (
    ENGINE_SUPPORT,
    EngineType,
    RetrieveParams,
    RetrieveResult,
    RetrieverType,
)

logger = logging.getLogger(__name__)

_TABLE = "ragbase_embeddings"
_DDL = f"""
CREATE TABLE IF NOT EXISTS {_TABLE} (
    id TEXT PRIMARY KEY,
    content TEXT NOT NULL DEFAULT '',
    embedding JSONB,
    dimension INTEGER NOT NULL DEFAULT 0,
    knowledge_base_id TEXT,
    knowledge_id TEXT,
    chunk_id TEXT,
    tag_id TEXT DEFAULT '',
    is_enabled BOOLEAN DEFAULT TRUE,
    source_id TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_wek_emb_kb ON {_TABLE}(knowledge_base_id);
CREATE INDEX IF NOT EXISTS idx_wek_emb_kid ON {_TABLE}(knowledge_id);
CREATE INDEX IF NOT EXISTS idx_wek_emb_chunk ON {_TABLE}(chunk_id);
"""


class PostgresRetrieveEngine:
    def __init__(self, session=None, dsn: str | None = None):
        self.session = session
        self._dsn = dsn if dsn is not None else resolve_postgres_dsn()
        self._pgvector = False
        self._parade_score: str | None = None
        self._ensured = False
        if not self._can_connect():
            raise ConfigError(
                "postgres retrieve engine requires a PostgreSQL session "
                "or RETRIEVE_POSTGRES_DSN / DATABASE_URL / DB_HOST"
            )

    def set_session(self, session) -> None:
        self.session = session

    def EngineType(self) -> str:
        return EngineType.POSTGRES

    def Support(self) -> list[str]:
        return list(ENGINE_SUPPORT[EngineType.POSTGRES])

    def _can_connect(self) -> bool:
        if self.session is not None and self._session_is_postgres():
            return True
        return bool(self._dsn)

    def _session_is_postgres(self) -> bool:
        if self.session is None:
            return False
        try:
            bind = self.session.get_bind()
            name = getattr(getattr(bind, "dialect", None), "name", "") or ""
            return name == "postgresql"
        except Exception:  # noqa: BLE001
            return False

    def _ensure_schema(self) -> None:
        if self._ensured:
            return
        self._exec_script(_DDL)
        self._pgvector = self._probe_pgvector()
        self._parade_score = self._probe_parade_score()
        self._ensured = True

    def _probe_pgvector(self) -> bool:
        try:
            rows = self._fetchall(
                "SELECT 1 FROM pg_extension WHERE extname = 'vector' LIMIT 1"
            )
            return bool(rows)
        except Exception:  # noqa: BLE001
            return False

    def _probe_parade_score(self) -> str | None:
        sql = """
        SELECT n.nspname || '.score' AS score_function
        FROM pg_catalog.pg_proc p
        JOIN pg_catalog.pg_namespace n ON n.oid = p.pronamespace
        WHERE n.nspname IN ('paradedb', 'pgsearch')
          AND p.proname = 'score' AND p.prokind = 'f' AND p.pronargs = 1
        ORDER BY CASE n.nspname WHEN 'paradedb' THEN 0 ELSE 1 END
        LIMIT 1
        """
        try:
            rows = self._fetchall(sql)
            if rows and rows[0][0] in ("paradedb.score", "pgsearch.score"):
                return str(rows[0][0])
        except Exception:  # noqa: BLE001
            return None
        return None

    def Save(self, index_info: dict[str, Any], params: dict[str, Any] | None = None) -> None:
        self.BatchSave([index_info], params)

    def BatchSave(
        self, index_infos: list[dict[str, Any]], params: dict[str, Any] | None = None
    ) -> None:
        if not index_infos:
            return
        self._ensure_schema()
        now = datetime.now(timezone.utc).isoformat()
        for info in index_infos:
            emb = embedding_from_info(info, params)
            rid = str(info.get("id") or info.get("chunk_id") or info.get("source_id") or "")
            if not rid:
                continue
            sql = f"""
            INSERT INTO {_TABLE} (
                id, content, embedding, dimension, knowledge_base_id, knowledge_id,
                chunk_id, tag_id, is_enabled, source_id, created_at
            ) VALUES (
                %s, %s, %s::jsonb, %s, %s, %s, %s, %s, %s, %s, %s
            )
            ON CONFLICT (id) DO UPDATE SET
                content = EXCLUDED.content,
                embedding = EXCLUDED.embedding,
                dimension = EXCLUDED.dimension,
                knowledge_base_id = EXCLUDED.knowledge_base_id,
                knowledge_id = EXCLUDED.knowledge_id,
                chunk_id = EXCLUDED.chunk_id,
                tag_id = EXCLUDED.tag_id,
                is_enabled = EXCLUDED.is_enabled,
                source_id = EXCLUDED.source_id
            """
            self._execute(
                sql,
                (
                    rid,
                    info.get("content") or "",
                    json.dumps(emb),
                    int(info.get("dimension") or len(emb) or 0),
                    info.get("knowledge_base_id") or "",
                    info.get("knowledge_id") or "",
                    info.get("chunk_id") or rid,
                    info.get("tag_id") or "",
                    bool(info.get("is_enabled", True)),
                    info.get("source_id") or rid,
                    info.get("created_at") or now,
                ),
            )

    def DeleteByChunkIDList(self, chunk_ids: list[str], dimension: int = 0) -> None:
        _ = dimension
        if not chunk_ids:
            return
        self._ensure_schema()
        self._execute_many_ids(f"DELETE FROM {_TABLE} WHERE chunk_id = ANY(%s)", chunk_ids)

    def DeleteByKnowledgeIDList(self, knowledge_ids: list[str], dimension: int = 0) -> None:
        _ = dimension
        if not knowledge_ids:
            return
        self._ensure_schema()
        self._execute_many_ids(
            f"DELETE FROM {_TABLE} WHERE knowledge_id = ANY(%s)", knowledge_ids
        )

    def DeleteByKnowledgeBaseID(self, knowledge_base_id: str, dimension: int = 0) -> None:
        _ = dimension
        if not knowledge_base_id:
            return
        self._ensure_schema()
        self._execute(
            f"DELETE FROM {_TABLE} WHERE knowledge_base_id = %s", (knowledge_base_id,)
        )

    def BatchUpdateChunkEnabledStatus(self, chunk_status: dict[str, bool]) -> None:
        if not chunk_status:
            return
        self._ensure_schema()
        for cid, enabled in chunk_status.items():
            self._execute(
                f"UPDATE {_TABLE} SET is_enabled = %s WHERE chunk_id = %s",
                (bool(enabled), cid),
            )

    def EstimateStorageSize(self, index_infos: list[dict[str, Any]]) -> int:
        return estimate_storage_size(index_infos)

    def Retrieve(self, params: RetrieveParams) -> list[RetrieveResult]:
        self._ensure_schema()
        if params.retriever_type == RetrieverType.KEYWORDS:
            hits = self._keyword_retrieve(params)
        else:
            hits = self._vector_retrieve(params)
        return [
            RetrieveResult(
                results=hits,
                engine_type=EngineType.POSTGRES,
                retriever_type=params.retriever_type,
            )
        ]

    def _vector_retrieve(self, params: RetrieveParams):
        rows = self._load_filtered_rows(params)
        # 有 pgvector 时仍可用 SQL；当前以 JSON 存向量，统一走 Python 余弦，
        # 避免未建 vector 列时 SQL 失败。后续可扩展 <=> 路径。
        _ = self._pgvector
        return vector_hits_from_rows(rows, params)

    def _keyword_retrieve(self, params: RetrieveParams):
        rows = self._load_filtered_rows(params)
        if self._parade_score:
            # ParadeDB/pg_search 可用时仍回退 BM25：JSON 表未建 BM25 索引字段
            logger.debug("parade score detected (%s), using BM25 fallback on contents", self._parade_score)
        return keyword_hits_from_rows(rows, params)

    def _load_filtered_rows(self, params: RetrieveParams) -> list[dict[str, Any]]:
        clauses = ["(is_enabled IS TRUE OR is_enabled IS NULL)"]
        args: list[Any] = []
        if params.knowledge_base_ids:
            clauses.append("knowledge_base_id = ANY(%s)")
            args.append(list(params.knowledge_base_ids))
        if params.knowledge_ids:
            clauses.append("knowledge_id = ANY(%s)")
            args.append(list(params.knowledge_ids))
        if params.exclude_knowledge_ids:
            clauses.append("NOT (knowledge_id = ANY(%s))")
            args.append(list(params.exclude_knowledge_ids))
        if params.exclude_chunk_ids:
            clauses.append("NOT (chunk_id = ANY(%s))")
            args.append(list(params.exclude_chunk_ids))
        sql = (
            f"SELECT id, content, embedding, dimension, knowledge_base_id, knowledge_id, "
            f"chunk_id, tag_id, is_enabled, source_id FROM {_TABLE} WHERE "
            + " AND ".join(clauses)
        )
        raw = self._fetchall(sql, tuple(args))
        rows: list[dict[str, Any]] = []
        for r in raw:
            emb = r[2]
            if isinstance(emb, str):
                try:
                    emb = json.loads(emb)
                except json.JSONDecodeError:
                    emb = []
            elif emb is None:
                emb = []
            rows.append(
                {
                    "id": r[0],
                    "content": r[1] or "",
                    "embedding": list(emb or []),
                    "dimension": r[3] or 0,
                    "knowledge_base_id": r[4] or "",
                    "knowledge_id": r[5] or "",
                    "chunk_id": r[6] or r[0],
                    "tag_id": r[7] or "",
                    "is_enabled": True if r[8] is None else bool(r[8]),
                    "source_id": r[9] or r[0],
                    "chunk_type": "text",
                    "metadata": {},
                }
            )
        return rows

    # ---- 连接执行 ----

    def _execute_many_ids(self, sql: str, ids: list[str]) -> None:
        self._execute(sql, (list(ids),))

    def _exec_script(self, script: str) -> None:
        for stmt in script.split(";"):
            s = stmt.strip()
            if s:
                self._execute(s)

    def _execute(self, sql: str, args: tuple[Any, ...] | None = None) -> None:
        if self._session_is_postgres():
            from sqlalchemy import text

            # SQLAlchemy 用 :name；这里把 %s 换成绑定位需要转换
            sa_sql, sa_params = _psycopg_to_sa(sql, args)
            self.session.execute(text(sa_sql), sa_params)
            return
        conn = self._psycopg_conn()
        try:
            with conn.cursor() as cur:
                cur.execute(sql, args or ())
            conn.commit()
        finally:
            conn.close()

    def _fetchall(self, sql: str, args: tuple[Any, ...] | None = None) -> list[tuple]:
        if self._session_is_postgres():
            from sqlalchemy import text

            sa_sql, sa_params = _psycopg_to_sa(sql, args)
            result = self.session.execute(text(sa_sql), sa_params)
            return [tuple(r) for r in result.fetchall()]
        conn = self._psycopg_conn()
        try:
            with conn.cursor() as cur:
                cur.execute(sql, args or ())
                return list(cur.fetchall())
        finally:
            conn.close()

    def _psycopg_conn(self):
        try:
            import psycopg
        except ImportError as exc:
            raise ConfigError(
                "postgres retrieve engine requires psycopg; "
                "install with: pip install 'duty-platform[retrieve-postgres]'"
            ) from exc
        if not self._dsn:
            raise ConfigError("postgres DSN missing")
        return psycopg.connect(self._dsn)


def _psycopg_to_sa(sql: str, args: tuple[Any, ...] | None) -> tuple[str, dict[str, Any]]:
    """把 %s 占位符转成 SQLAlchemy 命名参数。"""
    if not args:
        return sql.replace("%s", ":_unused"), {}
    params: dict[str, Any] = {}
    out = []
    idx = 0
    i = 0
    while i < len(sql):
        if sql[i : i + 2] == "%s":
            key = f"p{idx}"
            out.append(f":{key}")
            params[key] = args[idx]
            idx += 1
            i += 2
        else:
            out.append(sql[i])
            i += 1
    return "".join(out), params
