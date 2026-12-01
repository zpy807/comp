"""RetrieveEngineRegistry：byEngineType（RETRIEVE_DRIVER）+ byStoreID。"""

from __future__ import annotations

import threading
import time
from typing import Any, Callable

ENGINE_BUILD_TIMEOUT = 10.0
REBUILD_COOLDOWN = 30.0

ErrVectorStoreNotFound = LookupError("vector store not available")
ErrVectorStoreUnavailable = RuntimeError("vector store engine unavailable")
ErrVectorStoreForbidden = PermissionError("vector store access denied")
ErrTenantInfoMissing = RuntimeError("tenant info not found in context")


class RetrieveEngineRegistry:
    def __init__(
        self,
        repo: Any | None = None,
        factory: Callable[..., Any] | None = None,
    ):
        self._by_engine_type: dict[str, Any] = {}
        self._by_store_id: dict[str, Any] = {}
        self._lock = threading.RLock()
        self._repo = repo
        self._factory = factory
        self._store_gen: dict[str, int] = {}
        self._failed_until: dict[str, float] = {}
        self._inflight: dict[str, threading.Event] = {}

    def Register(self, svc: Any) -> None:
        with self._lock:
            et = svc.EngineType()
            if et in self._by_engine_type:
                raise ValueError(f"repository type {et} already registered")
            self._by_engine_type[et] = svc

    def RegisterOrReplace(self, svc: Any) -> None:
        with self._lock:
            self._by_engine_type[svc.EngineType()] = svc

    def GetRetrieveEngineService(self, engine_type: str) -> Any:
        with self._lock:
            svc = self._by_engine_type.get(engine_type)
            if svc is None:
                raise LookupError(f"repository of type {engine_type} not found")
            return svc

    def GetAllRetrieveEngineServices(self) -> list[Any]:
        with self._lock:
            return list(self._by_engine_type.values())

    def ListEngineTypes(self) -> list[dict[str, Any]]:
        with self._lock:
            out = []
            for et, svc in self._by_engine_type.items():
                out.append(
                    {
                        "engine_type": et,
                        "support": list(svc.Support()),
                        "configured": True,
                    }
                )
            return out

    def RegisterWithStoreID(self, store_id: str, svc: Any) -> None:
        with self._lock:
            self._by_store_id[store_id] = svc
            self._bump_gen(store_id)
            self._failed_until.pop(store_id, None)

    def GetByStoreID(self, store_id: str) -> Any:
        with self._lock:
            svc = self._by_store_id.get(store_id)
            if svc is None:
                raise ErrVectorStoreNotFound
            return svc

    def UnregisterByStoreID(self, store_id: str) -> None:
        with self._lock:
            self._by_store_id.pop(store_id, None)
            self._bump_gen(store_id)
            self._failed_until.pop(store_id, None)

    def CanRebuildStores(self) -> bool:
        return self._repo is not None and self._factory is not None

    def ConfigureRehydrate(
        self,
        repo: Any | None = None,
        factory: Callable[..., Any] | None = None,
    ) -> None:
        """注入按需重建用的仓库与工厂（对齐 Go registry 构造参数）。"""
        with self._lock:
            if repo is not None:
                self._repo = repo
            if factory is not None:
                self._factory = factory

    def configure_rehydrate(
        self,
        repo: Any | None = None,
        factory: Callable[..., Any] | None = None,
    ) -> None:
        self.ConfigureRehydrate(repo, factory)

    def _bump_gen(self, store_id: str) -> None:
        self._store_gen[store_id] = self._store_gen.get(store_id, 0) + 1

    def GetOrLoadByStoreID(self, tenant_id: int, store_id: str) -> Any:
        try:
            return self.GetByStoreID(store_id)
        except LookupError:
            pass
        if self._repo is None or self._factory is None:
            raise ErrVectorStoreNotFound
        with self._lock:
            until = self._failed_until.get(store_id, 0)
            if until and time.time() < until:
                raise ErrVectorStoreUnavailable
            gen = self._store_gen.get(store_id, 0)

        # 简化版 rehydrate：无 singleflight 库时用锁串行
        try:
            store = self._repo.GetByID(tenant_id, store_id)
            if store is None:
                raise ErrVectorStoreNotFound
            svc = self._factory(store)
            if svc is None:
                raise ErrVectorStoreUnavailable
            with self._lock:
                if self._store_gen.get(store_id, 0) != gen:
                    raise ErrVectorStoreUnavailable
                self._by_store_id[store_id] = svc
                self._failed_until.pop(store_id, None)
            return svc
        except (LookupError, PermissionError):
            raise
        except Exception:
            with self._lock:
                self._failed_until[store_id] = time.time() + REBUILD_COOLDOWN
            raise ErrVectorStoreUnavailable

    def set_session(self, session) -> None:
        with self._lock:
            for svc in list(self._by_engine_type.values()) + list(self._by_store_id.values()):
                if hasattr(svc, "set_session"):
                    svc.set_session(session)


# 进程级默认注册表
_DEFAULT_REGISTRY: RetrieveEngineRegistry | None = None
_DEFAULT_LOCK = threading.Lock()


def get_default_registry() -> RetrieveEngineRegistry:
    global _DEFAULT_REGISTRY
    with _DEFAULT_LOCK:
        if _DEFAULT_REGISTRY is None:
            from weknora.retrieve.bootstrap import init_retrieve_engine_registry

            _DEFAULT_REGISTRY = init_retrieve_engine_registry()
        return _DEFAULT_REGISTRY


def reset_default_registry() -> None:
    """测试用：清空进程级注册表。"""
    global _DEFAULT_REGISTRY
    with _DEFAULT_LOCK:
        _DEFAULT_REGISTRY = None
