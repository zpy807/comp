"""向量存储 CRUD，对齐 /api/v1/vector-stores。"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from common.models import _utcnow
from ragbase.retrieve.bootstrap import build_engine_for_type
from ragbase.retrieve.factory import engine_type_for_store_row
from ragbase.retrieve.registry import get_default_registry
from ragbase.retrieve.types import ENGINE_SUPPORT, EngineType
from ragbase.services.util import new_id


_DISPLAY = {
    EngineType.MEMORY: "Memory（进程内）",
    EngineType.SQLITE: "SQLite",
    EngineType.POSTGRES: "PostgreSQL",
    EngineType.ELASTICSEARCH_V7: "Elasticsearch v7",
    EngineType.ELASTICSEARCH_V8: "Elasticsearch v8",
    EngineType.OPENSEARCH: "OpenSearch",
    EngineType.QDRANT: "Qdrant",
    EngineType.MILVUS: "Milvus",
    EngineType.WEAVIATE: "Weaviate",
    EngineType.DORIS: "Doris",
    EngineType.TENCENT_VECTORDB: "Tencent VectorDB",
}


def list_vector_store_types() -> list[dict[str, Any]]:
    out = []
    for et, support in ENGINE_SUPPORT.items():
        out.append(
            {
                "type": et,
                "display_name": _DISPLAY.get(et, et),
                "support": support,
                "connection_fields": [],
                "index_fields": [],
            }
        )
    return out


class VectorStoreService:
    def __init__(self, session: Session, tenant_id: int = 1):
        self.session = session
        self.tenant_id = tenant_id

    def List(self) -> list[dict[str, Any]]:
        from ragbase.store.db import RagbaseVectorStore

        rows = (
            self.session.query(RagbaseVectorStore)
            .filter_by(tenant_id=self.tenant_id)
            .filter(RagbaseVectorStore.deleted_at.is_(None))
            .order_by(RagbaseVectorStore.created_at.desc())
            .all()
        )
        return [self._to_dict(r, source="user") for r in rows]

    def Get(self, store_id: str) -> dict[str, Any]:
        row = self._get_row(store_id)
        return self._to_dict(row, source="user")

    def Create(self, data: dict[str, Any]) -> dict[str, Any]:
        from ragbase.store.db import RagbaseVectorStore

        name = (data.get("name") or "").strip()
        engine_type = (data.get("engine_type") or "").strip()
        if not name:
            raise ValueError("name is required")
        if not engine_type:
            raise ValueError("engine_type is required")
        if engine_type not in ENGINE_SUPPORT:
            raise ValueError(f"unsupported engine_type: {engine_type}")
        row = RagbaseVectorStore(
            id=new_id(),
            tenant_id=self.tenant_id,
            name=name,
            engine_type=engine_type,
            connection_config=data.get("connection_config") or {},
            index_config=data.get("index_config") or {},
            status="ready",
            created_at=_utcnow(),
            updated_at=_utcnow(),
        )
        self.session.add(row)
        self.session.flush()
        self._register(row)
        return self._to_dict(row, source="user")

    def Delete(self, store_id: str) -> None:
        row = self._get_row(store_id)
        row.deleted_at = _utcnow()
        try:
            get_default_registry().UnregisterByStoreID(store_id)
        except Exception:  # noqa: BLE001
            pass

    def TestConnection(self, data: dict[str, Any] | None = None, store_id: str | None = None) -> dict:
        if store_id:
            row = self._get_row(store_id)
            et = row.engine_type
        else:
            et = (data or {}).get("engine_type") or ""
        et_n = engine_type_for_store_row(et)
        if et_n in (EngineType.MEMORY, EngineType.SQLITE):
            return {"ok": True, "message": f"{et_n} engine ready"}
        try:
            build_engine_for_type(et_n or et, session=self.session)
            return {"ok": True, "message": f"{et_n or et} engine constructible"}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "message": str(exc)}

    def _get_row(self, store_id: str):
        from ragbase.store.db import RagbaseVectorStore

        row = self.session.get(RagbaseVectorStore, store_id)
        if row is None or row.deleted_at is not None:
            raise ValueError("vector store not found")
        if int(row.tenant_id) != int(self.tenant_id):
            raise PermissionError("vector store access denied")
        return row

    def _register(self, row) -> None:
        registry = get_default_registry()
        svc = build_engine_for_type(row.engine_type, session=self.session)
        # 绑定 store 时 EngineType 保持实现类型（memory / stub）
        registry.RegisterWithStoreID(row.id, svc)

    @staticmethod
    def _to_dict(row, *, source: str = "user") -> dict[str, Any]:
        return {
            "id": row.id,
            "tenant_id": row.tenant_id,
            "name": row.name,
            "engine_type": row.engine_type,
            "connection_config": row.connection_config or {},
            "index_config": getattr(row, "index_config", None) or {},
            "status": getattr(row, "status", None) or "ready",
            "source": source,
            "readonly": False,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        }


class VectorStoreRepoAdapter:
    """给 registry rehydrate 用的简单仓库。"""

    def __init__(self, session: Session):
        self.session = session

    def GetByID(self, tenant_id: int, store_id: str):
        from ragbase.store.db import RagbaseVectorStore

        row = self.session.get(RagbaseVectorStore, store_id)
        if row is None or row.deleted_at is not None:
            return None
        if int(row.tenant_id) != int(tenant_id):
            return None
        return row
