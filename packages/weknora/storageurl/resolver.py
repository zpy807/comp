"""对照官方 storageurl/resolver.go：按引用选 FileService。"""

from __future__ import annotations

import os
from typing import Any, Callable, Protocol

from weknora.storageurl.local_file import LocalFileService, LocalStorageBaseDir
from weknora.storageurl.paths import ParseProviderScheme, ParseResourcePath, ParseStorageBackendPath


class FileService(Protocol):
    def GetFileURL(self, ref: str) -> str: ...


class StorageBackendResolver(Protocol):
    def ResolveFileService(
        self,
        tenant: Any,
        backend_id: str,
        provider: str,
        local_base_dir: str = "",
    ) -> tuple[Any, str]:
        """返回 (FileService, provider)。失败时抛异常。"""


class FileServiceResolver:
    """对照 NewFileServiceResolver：请求级缓存；非线程安全。"""

    def __init__(
        self,
        tenant: Any = None,
        default_svc: FileService | None = None,
        storage_resolver: StorageBackendResolver | None = None,
    ) -> None:
        self.tenant = tenant
        self.default_svc = default_svc
        self.storage_resolver = storage_resolver
        self.resource_catalog: Any = None
        self.tenant_service: Any = None
        self.authorize: Callable[[str], None] | None = None
        self._cache: dict[tuple[Any, str, str], FileService] = {}
        self._owners: dict[Any, Any] = {}

    def WithResources(self, catalog: Any, tenants: Any = None) -> FileServiceResolver:
        self.resource_catalog = catalog
        self.tenant_service = tenants
        return self

    def WithAuthorization(self, authorize: Callable[[str], None]) -> FileServiceResolver:
        self.authorize = authorize
        return self

    def ResolveFileService(self, file_path: str) -> FileService | None:
        if self.authorize is not None:
            try:
                self.authorize(file_path)
            except Exception:
                return None

        _, is_res = ParseResourcePath(file_path)
        if is_res:
            if self.resource_catalog is not None:
                return self._resolve_resource(file_path)
            return self.default_svc

        backend_id, _, _ = ParseStorageBackendPath(file_path)
        provider = ParseProviderScheme(file_path)
        if not provider:
            return None
        return self._resolve_storage(self.tenant, backend_id, provider, allow_fallback=backend_id == "")

    def _resolve_resource(self, reference: str) -> FileService | None:
        resolve = getattr(self.resource_catalog, "ResolveStorageBinding", None) or getattr(
            self.resource_catalog, "Resolve", None
        )
        if resolve is None:
            return None
        try:
            resource = resolve(reference)
        except Exception:
            return None
        if resource is None:
            return None
        tenant_id = getattr(resource, "TenantID", None) or (
            resource.get("tenant_id") if isinstance(resource, dict) else None
        )
        if not tenant_id:
            return None
        tenant = self.tenant
        if tenant is None or getattr(tenant, "ID", None) != tenant_id:
            tenant = self._owners.get(tenant_id)
            if tenant is None and self.tenant_service is not None:
                getter = getattr(self.tenant_service, "GetTenantByID", None)
                if getter is not None:
                    try:
                        tenant = getter(tenant_id)
                    except Exception:
                        tenant = None
            if tenant is None or getattr(tenant, "ID", None) != tenant_id:
                return None
            self._owners[tenant_id] = tenant

        backend_id = getattr(resource, "StorageBackendID", None) or (
            resource.get("storage_backend_id") if isinstance(resource, dict) else ""
        ) or ""
        physical = getattr(resource, "PhysicalPath", None) or (
            resource.get("physical_path") if isinstance(resource, dict) else ""
        ) or ""
        if not backend_id:
            backend_id, _, _ = ParseStorageBackendPath(physical)
        if not backend_id:
            return None
        provider = getattr(resource, "Provider", None) or (
            resource.get("provider") if isinstance(resource, dict) else ""
        ) or ""
        if not provider:
            provider = ParseProviderScheme(physical)
        return self._resolve_storage(tenant, backend_id, provider, allow_fallback=False)

    def _resolve_storage(
        self,
        tenant: Any,
        backend_id: str,
        provider: str,
        *,
        allow_fallback: bool,
    ) -> FileService | None:
        cache_key = (getattr(tenant, "ID", None), backend_id or "", provider or "")
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached

        if self.storage_resolver is not None and tenant is not None:
            try:
                svc, _ = self.storage_resolver.ResolveFileService(
                    tenant, backend_id, provider, LocalStorageBaseDir()
                )
            except Exception:
                svc = None
            if svc is not None:
                self._cache[cache_key] = svc
                return svc

        if not allow_fallback:
            return None

        svc = BuildFileServiceForProvider(tenant, provider, self.default_svc)
        if svc is not None:
            self._cache[cache_key] = svc
        return svc


def BuildFileServiceForProvider(
    tenant: Any,
    provider: str,
    default_svc: FileService | None,
) -> FileService | None:
    """对照 BuildFileServiceForProvider：local 走本地仓，其它回退 default。"""
    base_dir = LocalStorageBaseDir()
    if (provider or "").lower() == "local":
        external = (os.getenv("APP_EXTERNAL_URL") or "").strip()
        return LocalFileService(base_dir, external)
    return default_svc


def NewFileServiceResolver(
    tenant: Any = None,
    default_svc: FileService | None = None,
    storage_resolver: StorageBackendResolver | None = None,
) -> FileServiceResolver:
    return FileServiceResolver(tenant, default_svc, storage_resolver)
