"""对照 chat_pipeline/search_parallel.go：并行触发 CHUNK_SEARCH + ENTITY_SEARCH。"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

from weknora.chat_pipeline.errors import ErrSearchNothing, PluginError
from weknora.chat_pipeline.types import ChatManage, EventType


def _is_search_nothing(err: PluginError | None) -> bool:
    return err is ErrSearchNothing or (
        isinstance(err, PluginError) and err.error_type == "search_nothing"
    )


class PluginSearchParallel:
    def __init__(self, event_manager: Any) -> None:
        self._em = event_manager

    def activation_events(self) -> list[str]:
        return [EventType.CHUNK_SEARCH_PARALLEL]

    def on_event(
        self,
        event_type: str,
        chat: ChatManage,
        next_fn: Callable[[], PluginError | None],
        *,
        session: Any = None,
        retrieve: Any = None,
    ) -> PluginError | None:
        _ = event_type
        if not chat.needs_retrieval():
            return next_fn()

        # 深拷贝两份，子事件各写各的 search_result，再合并（对齐 Clone）
        chunk_cm = chat.clone()
        chunk_cm.search_result = []
        entity_cm = chat.clone()
        entity_cm.search_result = []

        err_chunk: PluginError | None = None
        err_entity: PluginError | None = None

        def run_chunk() -> PluginError | None:
            return self._em.trigger(
                EventType.CHUNK_SEARCH,
                chunk_cm,
                session=session,
                retrieve=retrieve,
            )

        def run_entity() -> PluginError | None:
            if not chat.entity:
                return None
            return self._em.trigger(
                EventType.ENTITY_SEARCH,
                entity_cm,
                session=session,
                retrieve=retrieve,
            )

        # 官方：始终 RunParallel；失败时回落串行
        try:
            with ThreadPoolExecutor(max_workers=2) as pool:
                f1 = pool.submit(run_chunk)
                f2 = pool.submit(run_entity)
                err_chunk = f1.result()
                err_entity = f2.result()
        except Exception:
            err_chunk = run_chunk()
            err_entity = run_entity()

        # 官方：单边 ErrSearchNothing 当作无结果，不阻断合并
        hard_errs: dict[str, PluginError] = {}
        if err_chunk is not None and not _is_search_nothing(err_chunk):
            hard_errs["chunk_search"] = err_chunk
        if err_entity is not None and not _is_search_nothing(err_entity):
            hard_errs["entity_search"] = err_entity

        from weknora.chat_pipeline.merge import remove_duplicate_results

        chat.search_result = remove_duplicate_results(
            list(chunk_cm.search_result) + list(entity_cm.search_result)
        )
        if entity_cm.graph_result:
            chat.graph_result = entity_cm.graph_result

        if not chat.search_result:
            if "chunk_search" in hard_errs:
                return hard_errs["chunk_search"]
            return ErrSearchNothing
        return next_fn()
