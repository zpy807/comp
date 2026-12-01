"""图谱仓库协议与全局注入点（测试可 reset/inject）。"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from weknora.graph.types import (
    GraphData,
    GraphSearchCandidates,
    NameSpace,
)


@runtime_checkable
class RetrieveGraphRepository(Protocol):
    def AddGraph(self, namespace: NameSpace, graphs: list[GraphData]) -> None: ...

    def DelGraph(self, namespaces: list[NameSpace]) -> None: ...

    def SearchNode(self, namespace: NameSpace, nodes: list[str]) -> GraphData | None: ...


@runtime_checkable
class GraphSearchRepository(Protocol):
    def SearchGraph(
        self, namespace: NameSpace, query: str
    ) -> GraphSearchCandidates | None: ...


class NullGraphRepository:
    """对齐 Go nil driver：写/内部搜 no-op；公共 SearchGraph 返回 None → 503。"""

    def AddGraph(self, namespace: NameSpace, graphs: list[GraphData]) -> None:
        return None

    def DelGraph(self, namespaces: list[NameSpace]) -> None:
        return None

    def SearchNode(self, namespace: NameSpace, nodes: list[str]) -> GraphData | None:
        return None

    def SearchGraph(
        self, namespace: NameSpace, query: str
    ) -> GraphSearchCandidates | None:
        return None


_repo: RetrieveGraphRepository | GraphSearchRepository | None = None


def get_graph_repository() -> RetrieveGraphRepository | GraphSearchRepository:
    global _repo
    if _repo is None:
        from weknora.graph.client import select_repository

        _repo = select_repository()
    return _repo


def set_graph_repository(repo: RetrieveGraphRepository | GraphSearchRepository | None) -> None:
    global _repo
    _repo = repo


def reset_graph_repository() -> None:
    """测试用：清掉缓存，下次 get 会按环境变量重新选。"""
    global _repo
    _repo = None
