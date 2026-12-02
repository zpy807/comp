"""对照 chat_pipeline/memory_affinity.go：按个人文档亲和度加权重排结果。"""

from __future__ import annotations

import math
from typing import Any, Callable

from weknora.chat_pipeline.errors import PluginError
from weknora.chat_pipeline.types import ChatManage, EventType
from weknora.types.memory import MEMORY_DOC_AFFINITY_MIN_HITS

AFFINITY_MAX_BOOST = 1.15
AFFINITY_FULL_HITS = 8.0
AFFINITY_MAX_LOOKUP = 200


def affinity_factor(hits: int) -> float:
    """对照 affinityFactor：随使用次数对数增长后封顶。"""
    if hits < MEMORY_DOC_AFFINITY_MIN_HITS:
        return 1.0
    ratio = math.log1p(float(hits)) / math.log1p(AFFINITY_FULL_HITS)
    if ratio > 1:
        ratio = 1.0
    return 1.0 + (AFFINITY_MAX_BOOST - 1.0) * ratio


class PluginMemoryAffinity:
    """挂在 CHUNK_RERANK：先跑 next（rerank / wiki），再按文档亲和度加权。"""

    def __init__(self, memory_service: Any | None = None) -> None:
        self.memory_service = memory_service

    def activation_events(self) -> list[str]:
        return [EventType.CHUNK_RERANK]

    def on_event(
        self,
        event_type: str,
        chat: ChatManage,
        next_fn: Callable[[], PluginError | None],
        *,
        session: Any = None,
        retrieve: Any = None,
    ) -> PluginError | None:
        _ = event_type, retrieve
        err = next_fn()
        if err is not None:
            return err

        rows = list(chat.rerank_result or [])
        if not rows:
            return None

        svc = self.memory_service
        if svc is None and session is not None:
            try:
                from weknora.services.memory import MemoryService

                svc = MemoryService(session)
            except Exception:
                return None
        if svc is None or not hasattr(svc, "DocumentAffinity"):
            return None

        ids: list[str] = []
        seen: set[str] = set()
        for r in rows:
            kid = str(r.get("knowledge_id") or "").strip()
            if not kid or kid in seen:
                continue
            seen.add(kid)
            ids.append(kid)
            if len(ids) >= AFFINITY_MAX_LOOKUP:
                break
        if not ids:
            return None

        try:
            affinity = svc.DocumentAffinity(ids) or {}
        except Exception:
            return None
        if not affinity:
            return None

        boosted = 0
        for r in rows:
            kid = str(r.get("knowledge_id") or "").strip()
            hits = int(affinity.get(kid) or 0)
            if hits < MEMORY_DOC_AFFINITY_MIN_HITS:
                continue
            r["score"] = float(r.get("score") or 0.0) * affinity_factor(hits)
            boosted += 1
        if boosted == 0:
            return None

        rows.sort(key=lambda h: float(h.get("score") or 0.0), reverse=True)
        chat.rerank_result = rows
        return None
