"""CreateRetrieveEngineForKB：未绑定走 env 默认引擎，绑定走 store ID。"""

from __future__ import annotations

import os
from typing import Any

from ragbase.retrieve.composite import CompositeRetrieveEngine
from ragbase.retrieve.registry import (
    ErrTenantInfoMissing,
    ErrVectorStoreForbidden,
    ErrVectorStoreNotFound,
    ErrVectorStoreUnavailable,
)
from ragbase.retrieve.types import (
    EngineType,
    RetrieverEngineParams,
    default_engine_params_for_driver,
    normalize_engine_type,
)

# 产品默认：与 Ragbase 官方一致
_DEFAULT_RETRIEVE_DRIVER = "postgres"


def parse_retrieve_drivers(raw: str | None = None) -> list[str]:
    env = raw if raw is not None else os.environ.get("RETRIEVE_DRIVER", _DEFAULT_RETRIEVE_DRIVER)
    drivers: list[str] = []
    for part in (env or _DEFAULT_RETRIEVE_DRIVER).split(","):
        d = part.strip()
        if not d:
            continue
        drivers.append(d)
    if not drivers:
        drivers = [_DEFAULT_RETRIEVE_DRIVER]
    return drivers


def get_default_retriever_engines(raw: str | None = None) -> list[RetrieverEngineParams]:
    seen: set[str] = set()
    result: list[RetrieverEngineParams] = []
    for driver in parse_retrieve_drivers(raw):
        for p in default_engine_params_for_driver(driver):
            key = f"{p.retriever_type}:{p.engine_type}"
            if key not in seen:
                seen.add(key)
                result.append(p)
    return result


class TenantStoreOwnership:
    """校验向量存储是否属于租户。"""

    def __init__(self, session=None, stores: dict[str, Any] | None = None):
        self.session = session
        self._stores = stores  # store_id -> {tenant_id, ...}

    def StoreOwnedBy(self, store_id: str, tenant_id: int) -> bool:
        if self._stores is not None:
            row = self._stores.get(store_id)
            if row is None:
                return False
            return int(row.get("tenant_id", -1)) == int(tenant_id)
        if self.session is None:
            return False
        from ragbase.store.db import RagbaseVectorStore

        row = self.session.get(RagbaseVectorStore, store_id)
        if row is None or getattr(row, "deleted_at", None) is not None:
            return False
        return int(row.tenant_id) == int(tenant_id)


def CreateRetrieveEngineForKB(
    registry: Any,
    ownership: TenantStoreOwnership | None,
    tenant_id: int,
    vector_store_id: str | None,
    *,
    effective_engines: list[RetrieverEngineParams] | None = None,
    tenant_info_ok: bool = True,
) -> CompositeRetrieveEngine:
    if not vector_store_id:
        if not tenant_info_ok:
            raise ErrTenantInfoMissing
        engines = effective_engines or get_default_retriever_engines()
        return CompositeRetrieveEngine.from_registry(registry, engines)

    return _resolve_bound_engine(registry, ownership, tenant_id, vector_store_id)


def create_retrieve_engine_for_kb(
    registry: Any,
    ownership: TenantStoreOwnership | None,
    tenant_id: int,
    vector_store_id: str | None,
    **kwargs,
) -> CompositeRetrieveEngine:
    return CreateRetrieveEngineForKB(
        registry, ownership, tenant_id, vector_store_id, **kwargs
    )


def _resolve_bound_engine(
    registry: Any,
    ownership: TenantStoreOwnership | None,
    tenant_id: int,
    store_id: str,
) -> CompositeRetrieveEngine:
    if ownership is None:
        raise ErrVectorStoreForbidden
    try:
        owned = ownership.StoreOwnedBy(store_id, tenant_id)
    except Exception as exc:  # noqa: BLE001
        raise ErrVectorStoreUnavailable from exc
    if not owned:
        raise ErrVectorStoreForbidden
    try:
        svc = registry.GetOrLoadByStoreID(tenant_id, store_id)
    except LookupError as exc:
        raise ErrVectorStoreNotFound from exc
    except PermissionError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ErrVectorStoreUnavailable from exc
    return CompositeRetrieveEngine.from_single_service(svc)


def engine_type_for_store_row(engine_type: str) -> str:
    """库表中的 engine_type 规范化。"""
    return normalize_engine_type(engine_type) or (engine_type or "").strip().lower()
