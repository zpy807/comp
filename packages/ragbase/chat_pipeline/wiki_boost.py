"""对照 chat_pipeline/wiki_boost.go：wiki_page 分块分数加权。"""

from __future__ import annotations

from typing import Any, Callable

from ragbase.chat_pipeline.errors import PluginError
from ragbase.chat_pipeline.types import ChatManage, EventType

WIKI_BOOST_FACTOR = 1.3


def _is_wiki_chunk(hit: dict[str, Any]) -> bool:
    ctype = str(hit.get("chunk_type") or "").lower()
    return ctype in ("wiki_page", "wikipage", "wiki")


class PluginWikiBoost:
    """挂在 CHUNK_RERANK：先跑 next（真 rerank），再对 wiki 分块加权。"""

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
        if not rows or not any(_is_wiki_chunk(r) for r in rows):
            return None

        # 有 session 时确认检索目标里存在 wiki 知识库；无 session 则只要命中 wiki_page 就加权
        has_wiki_kb = session is None
        if session is not None:
            try:
                from ragbase.services.knowledge_base import KnowledgeBaseService

                kb_svc = KnowledgeBaseService(session)
                for t in chat.search_targets or []:
                    kbid = str(getattr(t, "knowledge_base_id", "") or "")
                    if not kbid:
                        continue
                    try:
                        kb = kb_svc.GetKnowledgeBase(kbid)
                    except Exception:
                        continue
                    wiki_cfg = getattr(kb, "wiki_config", None) or {}
                    enabled = False
                    if isinstance(wiki_cfg, dict):
                        enabled = bool(wiki_cfg.get("enabled") or wiki_cfg.get("Enabled"))
                    if enabled or str(getattr(kb, "type", "") or "").lower() == "wiki":
                        has_wiki_kb = True
                        break
            except Exception:
                has_wiki_kb = True

        if not has_wiki_kb:
            return None

        for r in rows:
            if _is_wiki_chunk(r):
                r["score"] = float(r.get("score") or 0.0) * WIKI_BOOST_FACTOR
        rows.sort(key=lambda h: float(h.get("score") or 0.0), reverse=True)
        chat.rerank_result = rows
        return None
