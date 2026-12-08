"""对照官方 storageurl.go：整段文本里的存储引用改写。"""

from __future__ import annotations

import re
import threading
from typing import Any, Callable, Protocol

# 对照 types.StorageReferencePattern
PATTERN = re.compile(
    r"\b(?:resource://[0-9A-Za-z_-]+|(?:storage://[0-9A-Za-z_-]+/)?"
    r"(?:local|minio|s3|cos|tos|oss|obs|ks3)://[^\s)\]>\"]+)"
)


def IsHTTPURL(s: str) -> bool:
    if len(s) >= 7 and s[:7].lower() == "http://":
        return True
    if len(s) >= 8 and s[:8].lower() == "https://":
        return True
    return False


class FileService(Protocol):
    def GetFileURL(self, ref: str) -> str: ...


class Resolver(Protocol):
    def ResolveFileService(self, ref: str) -> FileService | None: ...


class Rewriter:
    def __init__(self, resolver: Resolver | None, log_prefix: str = "") -> None:
        self.resolver = resolver
        self.log_prefix = log_prefix
        self._lock = threading.Lock()
        self._memo: dict[str, str] = {}

    def Enabled(self) -> bool:
        return self.resolver is not None

    def String(self, content: str) -> str:
        if not self.Enabled() or not content:
            return content
        return PATTERN.sub(lambda m: self._ref(m.group(0)), content)

    def Ref(self, ref: str) -> str:
        if not self.Enabled() or not ref:
            return ref
        if not PATTERN.fullmatch(ref):
            return ref
        return self.String(ref)

    def _ref(self, ref: str) -> str:
        with self._lock:
            cached = self._memo.get(ref)
            if cached is not None:
                return cached
            resolved = self._resolve(ref)
            self._memo[ref] = resolved
            return resolved

    def _resolve(self, ref: str) -> str:
        assert self.resolver is not None
        file_svc = self.resolver.ResolveFileService(ref)
        if file_svc is None:
            return ref
        try:
            http_url = file_svc.GetFileURL(ref)
        except Exception:
            return ref
        if not IsHTTPURL(http_url):
            return ref
        return http_url


def NewRewriter(resolver: Resolver | None, log_prefix: str = "") -> Rewriter:
    return Rewriter(resolver, log_prefix)


def Rewrite(content: str, resolver: Resolver | None, log_prefix: str = "") -> str:
    return NewRewriter(resolver, log_prefix).String(content)


def NewRequestRewriter(
    mode: str,
    get_file_url: Callable[[str], str] | None = None,
    *,
    default_svc: Any = None,
    storage_resolver: Any = None,
    tenant: Any = None,
) -> Rewriter:
    """对照 NewRequestRewriter：非 public 返回禁用改写器。

    优先走 FileServiceResolver（default_svc + storage_resolver）；
    测试可继续注入 get_file_url 短路。
    """
    if mode != "public":
        return NewRewriter(None, "API")

    if get_file_url is not None:

        class _Svc:
            def GetFileURL(self, ref: str) -> str:
                return get_file_url(ref)

        class _Res:
            def ResolveFileService(self, ref: str) -> Any:
                return _Svc()

        return NewRewriter(_Res(), "API")

    if default_svc is None and storage_resolver is None:
        return NewRewriter(None, "API")

    from ragbase.storageurl.resolver import NewFileServiceResolver

    resolver = NewFileServiceResolver(tenant, default_svc, storage_resolver)
    return NewRewriter(resolver, "API")
