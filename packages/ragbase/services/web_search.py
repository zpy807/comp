"""对照官方 WebSearchService：按 provider_id 解析可抓页的客户端。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Protocol


class WebFetcher(Protocol):
    def Fetch(self, url: str) -> str: ...


@dataclass
class _FnFetcher:
    fn: Callable[[str], str]

    def Fetch(self, url: str) -> str:
        return self.fn(url)


@dataclass
class WebSearchService:
    """最小注册表：Resolve(provider_id) → WebFetcher；未注册则报错由调用方降级。"""

    _fetchers: dict[str, WebFetcher] = field(default_factory=dict)

    def Register(self, provider_id: str, fetcher: WebFetcher) -> None:
        pid = str(provider_id or "").strip()
        if not pid:
            raise ValueError("provider_id required")
        self._fetchers[pid] = fetcher

    def RegisterFn(self, provider_id: str, fn: Callable[[str], str]) -> None:
        self.Register(provider_id, _FnFetcher(fn))

    def Resolve(self, provider_id: str) -> WebFetcher:
        pid = str(provider_id or "").strip()
        if not pid:
            raise ValueError("provider_id required")
        got = self._fetchers.get(pid)
        if got is None:
            raise KeyError(f"web search provider not registered: {pid}")
        return got


_DEFAULT = WebSearchService()


def get_web_search_service() -> WebSearchService:
    return _DEFAULT


def reset_web_search_service_for_tests() -> WebSearchService:
    global _DEFAULT
    _DEFAULT = WebSearchService()
    return _DEFAULT
