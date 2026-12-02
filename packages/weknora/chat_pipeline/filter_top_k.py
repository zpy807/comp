"""对照 chat_pipeline/filter_top_k.go。"""

from __future__ import annotations

from typing import Any, Callable

from weknora.chat_pipeline.errors import PluginError
from weknora.chat_pipeline.types import ChatManage, EventType

# 对照 types.MatchTypeParentChunk 常用取值
_MATCH_TYPE_PARENT = ("parent", "parent_chunk", 3)


def _hit_id(h: dict[str, Any]) -> str:
    return str(h.get("id") or h.get("chunk_id") or "")


def _parent_key(h: dict[str, Any]) -> str:
    pid = str(h.get("parent_chunk_id") or "").strip()
    return pid or _hit_id(h)


def _is_parent_match(h: dict[str, Any]) -> bool:
    mt = h.get("match_type")
    if mt in _MATCH_TYPE_PARENT:
        return True
    name = str(h.get("match_type_name") or "").lower()
    return name in ("parent", "parent_chunk", "matchtypeparentchunk")


def _is_kept_outside_top_k(h: dict[str, Any]) -> bool:
    meta = h.get("metadata") or {}
    if isinstance(meta, dict) and meta.get("kept_by"):
        return True
    return bool(h.get("kept_by"))


def _is_image_evidence(h: dict[str, Any]) -> bool:
    ctype = str(h.get("chunk_type") or "").lower()
    if ctype in ("image", "image_vector", "imagevector"):
        return True
    meta = h.get("metadata") or {}
    return isinstance(meta, dict) and bool(meta.get("image_vector_match"))


def sort_search_results_deterministically(results: list[dict[str, Any]]) -> None:
    """对照 sortSearchResultsDeterministically：原地稳定排序。"""

    def key(h: dict[str, Any]):
        return (
            -float(h.get("score") or 0.0),
            str(h.get("knowledge_id") or ""),
            str(h.get("chunk_type") or ""),
            int(h.get("start_at") or h.get("chunk_index") or 0),
            _hit_id(h),
        )

    results.sort(key=key)


def collapse_parent_slots(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """对照 collapseParentSlots：同父块只占一个 top-k 槽位。"""
    if not results:
        return results

    order: list[str] = []
    groups: dict[str, dict[str, Any]] = {}

    for result in results:
        if not result:
            continue
        key = _parent_key(result)
        group = groups.get(key)
        if group is None:
            group = {
                "parent": None,
                "best": None,
                "score": 0.0,
                "child_ids": [],
                "image_sources": [],
            }
            groups[key] = group
            order.append(key)

        score = float(result.get("score") or 0.0)
        if score > group["score"]:
            group["score"] = score
        if _is_image_evidence(result):
            group["image_sources"].append(result)

        if _is_parent_match(result):
            if group["parent"] is None:
                group["parent"] = result
            for sid in result.get("sub_chunk_ids") or []:
                sid = str(sid or "")
                if sid and sid != _hit_id(result):
                    group["child_ids"].append(sid)
            continue

        group["child_ids"].append(_hit_id(result))
        best = group["best"]
        if best is None or score > float(best.get("score") or 0.0):
            group["best"] = result

    collapsed: list[dict[str, Any]] = []
    for key in order:
        group = groups[key]
        chosen = group["parent"] or group["best"]
        if chosen is None:
            continue
        chosen = dict(chosen)
        chosen["score"] = group["score"]
        # 图像证据：把其它图像命中的 image_info 合并到代表槽上（轻量继承）
        for src in group["image_sources"]:
            if _hit_id(src) == _hit_id(chosen):
                continue
            if src.get("image_info") and not chosen.get("image_info"):
                chosen["image_info"] = src.get("image_info")
            meta = dict(chosen.get("metadata") or {})
            sm = src.get("metadata") or {}
            if isinstance(sm, dict) and sm.get("image_vector_match"):
                meta["image_vector_match"] = sm.get("image_vector_match")
                chosen["metadata"] = meta
        sub_ids: list[str] = []
        for sid in group["child_ids"]:
            if sid and sid != _hit_id(chosen) and sid not in sub_ids:
                sub_ids.append(sid)
        if sub_ids:
            chosen["sub_chunk_ids"] = sub_ids
        collapsed.append(chosen)
    return collapsed


def top_k_keeping_kept(results: list[dict[str, Any]], k: int) -> list[dict[str, Any]]:
    """对照 TopKKeepingKept：普通结果截 top-k，kept_by 结果跟在后面。"""
    ranked: list[dict[str, Any]] = []
    kept: list[dict[str, Any]] = []
    for r in results:
        if _is_kept_outside_top_k(r):
            kept.append(r)
        else:
            ranked.append(r)
    if k >= 0 and len(ranked) > k:
        ranked = ranked[:k]
    return ranked + kept


class PluginFilterTopK:
    def activation_events(self) -> list[str]:
        return [EventType.FILTER_TOP_K]

    def on_event(
        self,
        event_type: str,
        chat: ChatManage,
        next_fn: Callable[[], PluginError | None],
        *,
        session: Any = None,
        retrieve: Any = None,
    ) -> PluginError | None:
        _ = event_type, session, retrieve
        if not chat.needs_retrieval():
            return next_fn()

        top_k = int(chat.rerank_top_k or 0)

        def cut(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
            rows = list(rows)
            aggregate = getattr(chat, "parent_slot_aggregation", False)
            if aggregate:
                rows = collapse_parent_slots(rows)
            sort_search_results_deterministically(rows)
            if top_k > 0 and len(rows) > top_k:
                before = len(rows)
                filtered = top_k_keeping_kept(rows, top_k)
                if len(filtered) < before:
                    cuts = getattr(chat, "retrieval_cuts", None)
                    if isinstance(cuts, list):
                        cuts.append({"stage": "filter_top_k", "before": before})
                return filtered
            return rows

        if chat.merge_result:
            chat.merge_result = cut(chat.merge_result)
        elif chat.rerank_result:
            chat.rerank_result = cut(chat.rerank_result)
        elif chat.search_result:
            chat.search_result = cut(chat.search_result)
        return next_fn()
