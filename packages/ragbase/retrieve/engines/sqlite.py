"""SQLite 检索引擎：ragbase_lite_embeddings + 可选 FTS5；向量用 JSON + Python 余弦。"""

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
from ragbase.retrieve.engines.chunk_backed import ChunkBackedRetrieveEngine
from ragbase.retrieve.types import (
    ENGINE_SUPPORT,
    EngineType,
    RetrieveParams,
    RetrieveResult,
    RetrieverType,
)

logger = logging.getLogger(__name__)

_TABLE = "ragbase_lite_embeddings"
_FTS = "ragbase_lite_embeddings_fts"
_DDL = f"""
CREATE TABLE IF NOT EXISTS {_TABLE} (
    id TEXT PRIMARY KEY,
    content TEXT NOT NULL DEFAULT '',
    embedding TEXT,
    dimension INTEGER NOT NULL DEFAULT 0,
    knowledge_base_id TEXT,
    knowledge_id TEXT,
    chunk_id TEXT,
    tag_id TEXT DEFAULT '',
    is_enabled INTEGER DEFAULT 1,
    source_id TEXT,
    chunk_type TEXT DEFAULT 'text',
    created_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_wek_lite_kb ON {_TABLE}(knowledge_base_id);
CREATE INDEX IF NOT EXISTS idx_wek_lite_kid ON {_TABLE}(knowledge_id);
CREATE INDEX IF NOT EXISTS idx_wek_lite_chunk ON {_TABLE}(chunk_id);
"""


class SQLiteRetrieveEngine:
    """专用 lite 表；无数据时回退读 RagbaseChunk（方便单体本地路径）。"""

    def __init__(self, session=None, *, sync_chunks: bool = True):
        self.session = session
        self._sync_chunks = sync_chunks
        self._ensured = False
        self._fts = False
        self._chunk_fallback = ChunkBackedRetrieveEngine(
            session=session, engine_type=EngineType.SQLITE
        )
        if session is None:
            raise ConfigError("sqlite retrieve engine requires a SQLAlchemy session")

    def set_session(self, session) -> None:
        self.session = session
        self._chunk_fallback.set_session(session)

    def EngineType(self) -> str:
        return EngineType.SQLITE

    def Support(self) -> list[str]:
        return list(ENGINE_SUPPORT[EngineType.SQLITE])

    def _conn(self):
        if self.session is None:
            raise ConfigError("sqlite retrieve engine: session not bound")
        bind = self.session.get_bind()
        return bind.raw_connection()

    def _ensure_schema(self) -> None:
        if self._ensured:
            return
        conn = self._conn()
        try:
            cur = conn.cursor()
            for stmt in _DDL.split(";"):
                s = stmt.strip()
                if s:
                    cur.execute(s)
            try:
                cur.execute(
                    f"""
                    CREATE VIRTUAL TABLE IF NOT EXISTS {_FTS} USING fts5(
                        content, source_id, chunk_id, knowledge_id, knowledge_base_id,
                        content='{_TABLE}', content_rowid='rowid'
                    )
                    """
                )
                self._fts = True
            except Exception as exc:  # noqa: BLE001
                logger.info("sqlite FTS5 unavailable, keyword uses BM25: %s", exc)
                self._fts = False
            conn.commit()
        finally:
            conn.close()
        self._ensured = True

    def Save(self, index_info: dict[str, Any], params: dict[str, Any] | None = None) -> None:
        self.BatchSave([index_info], params)

    def BatchSave(
        self, index_infos: list[dict[str, Any]], params: dict[str, Any] | None = None
    ) -> None:
        if not index_infos:
            return
        self._ensure_schema()
        now = datetime.now(timezone.utc).isoformat()
        conn = self._conn()
        try:
            cur = conn.cursor()
            for info in index_infos:
                emb = embedding_from_info(info, params)
                rid = str(info.get("id") or info.get("chunk_id") or info.get("source_id") or "")
                if not rid:
                    continue
                cur.execute(
                    f"""
                    INSERT INTO {_TABLE} (
                        id, content, embedding, dimension, knowledge_base_id, knowledge_id,
                        chunk_id, tag_id, is_enabled, source_id, chunk_type, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        content=excluded.content,
                        embedding=excluded.embedding,
                        dimension=excluded.dimension,
                        knowledge_base_id=excluded.knowledge_base_id,
                        knowledge_id=excluded.knowledge_id,
                        chunk_id=excluded.chunk_id,
                        tag_id=excluded.tag_id,
                        is_enabled=excluded.is_enabled,
                        source_id=excluded.source_id,
                        chunk_type=excluded.chunk_type
                    """,
                    (
                        rid,
                        info.get("content") or "",
                        json.dumps(emb),
                        int(info.get("dimension") or len(emb) or 0),
                        info.get("knowledge_base_id") or "",
                        info.get("knowledge_id") or "",
                        info.get("chunk_id") or rid,
                        info.get("tag_id") or "",
                        1 if info.get("is_enabled", True) else 0,
                        info.get("source_id") or rid,
                        info.get("chunk_type") or "text",
                        info.get("created_at") or now,
                    ),
                )
            conn.commit()
        finally:
            conn.close()

    def DeleteByChunkIDList(self, chunk_ids: list[str], dimension: int = 0) -> None:
        _ = dimension
        if not chunk_ids:
            return
        self._ensure_schema()
        conn = self._conn()
        try:
            cur = conn.cursor()
            cur.executemany(
                f"DELETE FROM {_TABLE} WHERE chunk_id = ?",
                [(c,) for c in chunk_ids],
            )
            conn.commit()
        finally:
            conn.close()

    def DeleteByKnowledgeIDList(self, knowledge_ids: list[str], dimension: int = 0) -> None:
        _ = dimension
        if not knowledge_ids:
            return
        self._ensure_schema()
        conn = self._conn()
        try:
            cur = conn.cursor()
            cur.executemany(
                f"DELETE FROM {_TABLE} WHERE knowledge_id = ?",
                [(k,) for k in knowledge_ids],
            )
            conn.commit()
        finally:
            conn.close()

    def DeleteByKnowledgeBaseID(self, knowledge_base_id: str, dimension: int = 0) -> None:
        _ = dimension
        if not knowledge_base_id:
            return
        self._ensure_schema()
        conn = self._conn()
        try:
            cur = conn.cursor()
            cur.execute(
                f"DELETE FROM {_TABLE} WHERE knowledge_base_id = ?",
                (knowledge_base_id,),
            )
            conn.commit()
        finally:
            conn.close()

    def BatchUpdateChunkEnabledStatus(self, chunk_status: dict[str, bool]) -> None:
        if not chunk_status:
            return
        self._ensure_schema()
        conn = self._conn()
        try:
            cur = conn.cursor()
            for cid, enabled in chunk_status.items():
                cur.execute(
                    f"UPDATE {_TABLE} SET is_enabled = ? WHERE chunk_id = ?",
                    (1 if enabled else 0, cid),
                )
            conn.commit()
        finally:
            conn.close()
        self._chunk_fallback.BatchUpdateChunkEnabledStatus(chunk_status)

    def EstimateStorageSize(self, index_infos: list[dict[str, Any]]) -> int:
        return estimate_storage_size(index_infos)

    def Retrieve(self, params: RetrieveParams) -> list[RetrieveResult]:
        self._ensure_schema()
        rows = self._load_rows(params)
        if not rows and self._sync_chunks:
            # lite 表空时从业务分块表同步再检索
            return self._chunk_fallback.Retrieve(params)
        if params.retriever_type == RetrieverType.KEYWORDS:
            hits = keyword_hits_from_rows(rows, params)
        else:
            hits = vector_hits_from_rows(rows, params)
        return [
            RetrieveResult(
                results=hits,
                engine_type=EngineType.SQLITE,
                retriever_type=params.retriever_type,
            )
        ]

    def _load_rows(self, params: RetrieveParams) -> list[dict[str, Any]]:
        clauses = ["(is_enabled = 1 OR is_enabled IS NULL)"]
        args: list[Any] = []
        if params.knowledge_base_ids:
            placeholders = ",".join("?" * len(params.knowledge_base_ids))
            clauses.append(f"knowledge_base_id IN ({placeholders})")
            args.extend(params.knowledge_base_ids)
        if params.knowledge_ids:
            placeholders = ",".join("?" * len(params.knowledge_ids))
            clauses.append(f"knowledge_id IN ({placeholders})")
            args.extend(params.knowledge_ids)
        if params.exclude_knowledge_ids:
            placeholders = ",".join("?" * len(params.exclude_knowledge_ids))
            clauses.append(f"knowledge_id NOT IN ({placeholders})")
            args.extend(params.exclude_knowledge_ids)
        if params.exclude_chunk_ids:
            placeholders = ",".join("?" * len(params.exclude_chunk_ids))
            clauses.append(f"chunk_id NOT IN ({placeholders})")
            args.extend(params.exclude_chunk_ids)
        sql = (
            f"SELECT id, content, embedding, dimension, knowledge_base_id, knowledge_id, "
            f"chunk_id, tag_id, is_enabled, source_id, chunk_type FROM {_TABLE} WHERE "
            + " AND ".join(clauses)
        )
        conn = self._conn()
        try:
            cur = conn.cursor()
            cur.execute(sql, args)
            raw = cur.fetchall()
        finally:
            conn.close()
        rows: list[dict[str, Any]] = []
        for r in raw:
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
                    "dimension": r[3] or 0,
                    "knowledge_base_id": r[4] or "",
                    "knowledge_id": r[5] or "",
                    "chunk_id": r[6] or r[0],
                    "tag_id": r[7] or "",
                    "is_enabled": True if r[8] in (1, None) else bool(r[8]),
                    "source_id": r[9] or r[0],
                    "chunk_type": r[10] or "text",
                    "metadata": {},
                }
            )
        return rows
