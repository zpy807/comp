"""对照 Ragbase chat_pipeline/merge.go + merge_expand + merge_faq + merge_overlap 主路径。"""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Callable

from ragbase.chat_pipeline.errors import PluginError
from ragbase.chat_pipeline.types import ChatManage, EventType
from ragbase.searchutil.content import (
    append_trusted_content,
    build_content_signature,
    contains_chunk_content,
    join_chunk_content,
    rune_len,
)

_MERGE_SEPARATE = "separate"
_MERGE_EXTEND = "extend"
_MERGE_SUBSUME = "subsume"
_MERGE_JOIN_DISTINCT = "join_distinct"
_MERGE_JOIN_TEXT = "join_text"

_MATCH_TYPE_GRAPH = 8  # types.MatchTypeGraph
_MATCH_TYPE_HISTORY = 3  # types.MatchTypeHistory
_EXPAND_MIN = 350
_EXPAND_MAX = 850

_HISTORY_MIN_SIMILARITY = 0.3
_HISTORY_SCORE_DISCOUNT = 0.6
_MAX_HISTORY_RESULTS = 3

_OVERLAP_THRESHOLD = 0.85
_MAX_OVERLAP_SIZE_RATIO = 3
_MAX_SHORTER_ONLY_FRACTION = 0.02


def _hit_id(h: dict[str, Any]) -> str:
    return str(h.get("id") or h.get("chunk_id") or "")


def _is_graph_hit(h: dict[str, Any]) -> bool:
    mt = h.get("match_type")
    if mt == _MATCH_TYPE_GRAPH or mt == "graph":
        return True
    return str(h.get("match_type_name") or "").lower() == "graph"


def remove_duplicate_results(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """对照 removeDuplicateResults：按 ID + 内容签名去重。"""
    seen: set[str] = set()
    content_sig: dict[str, dict[str, Any]] = {}
    out: list[dict[str, Any]] = []
    for r in results:
        rid = _hit_id(r)
        if rid and rid in seen:
            continue
        sig = build_content_signature(str(r.get("content") or ""))
        if sig and sig in content_sig:
            continue
        if sig:
            content_sig[sig] = r
        if rid:
            seen.add(rid)
        out.append(r)
    return out


def select_input_results(chat: ChatManage) -> list[dict[str, Any]]:
    """对照 selectInputResults。"""
    if chat.rerank_result:
        return [dict(x) for x in chat.rerank_result]
    result = sorted(
        [dict(x) for x in chat.search_result],
        key=lambda h: float(h.get("score") or 0.0),
        reverse=True,
    )
    k = int(chat.rerank_top_k or 0)
    if k > 0 and len(result) > k:
        kept = result[:k]
        for r in result[k:]:
            if _is_graph_hit(r):
                kept.append(r)
        result = kept
    return result


def _list_chunks(session: Any, ids: list[str]) -> dict[str, Any]:
    if session is None or not ids:
        return {}
    from ragbase.services.chunk import ChunkService

    rows = ChunkService(session).ListChunksByIDOnly(ids)
    return {c.id: c for c in rows}


def _assign_scoped_image_info(
    r: dict[str, Any], scoped: dict[str, str] | None, text_child_id: str
) -> None:
    from ragbase.searchutil.imageinfo import filter_image_info_by_content_urls

    if scoped:
        info = scoped.get(text_child_id) or ""
        if info:
            r["image_info"] = info
            return
    if r.get("image_info"):
        r["image_info"] = filter_image_info_by_content_urls(
            str(r.get("content") or ""), str(r.get("image_info") or "")
        )


def _collect_scoped_text_child_ids(
    results: list[dict[str, Any]], parent_map: dict[str, Any]
) -> list[str]:
    from ragbase.searchutil.imageinfo import is_image_child_chunk_type

    seen: set[str] = set()
    ids: list[str] = []
    for r in results:
        pid = str(r.get("parent_chunk_id") or "")
        if not pid:
            continue
        ctype = str(r.get("chunk_type") or "")
        if ctype == "text":
            parent = parent_map.get(pid)
            if parent is None or (parent.chunk_type or "") != "parent_text":
                continue
            rid = _hit_id(r)
            if not rid or rid in seen:
                continue
            seen.add(rid)
            ids.append(rid)
        elif is_image_child_chunk_type(ctype):
            if pid in seen:
                continue
            seen.add(pid)
            ids.append(pid)
    return ids


def resolve_parent_chunks(session: Any, results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """对照 resolveParentChunks：text / 图像孙块扩父上下文 + 作用域 image_info。"""
    from ragbase.searchutil.imageinfo import (
        clear_image_info_text_matching_body,
        collect_image_info_by_chunk_ids_only,
        filter_image_info_by_content_urls,
        is_image_child_chunk_type,
        prune_markdown_images_by_image_info,
    )

    parent_ids = {
        str(r.get("parent_chunk_id") or "")
        for r in results
        if r.get("parent_chunk_id")
    }
    parent_ids.discard("")
    if not parent_ids:
        return results
    parent_map = _list_chunks(session, list(parent_ids))

    # 图像命中：再取 grandparent（parent_text）
    image_text_parent_ids = {
        str(r.get("parent_chunk_id") or "")
        for r in results
        if is_image_child_chunk_type(str(r.get("chunk_type") or ""))
        and r.get("parent_chunk_id")
    }
    grandparent_ids: list[str] = []
    for parent in parent_map.values():
        if parent.id not in image_text_parent_ids:
            continue
        gpid = str(getattr(parent, "parent_chunk_id", "") or "")
        if (
            gpid
            and (parent.chunk_type or "") == "text"
            and gpid not in parent_map
        ):
            grandparent_ids.append(gpid)
    if grandparent_ids:
        parent_map.update(_list_chunks(session, grandparent_ids))

    scoped = collect_image_info_by_chunk_ids_only(
        session, _collect_scoped_text_child_ids(results, parent_map)
    )

    for r in results:
        pid = str(r.get("parent_chunk_id") or "")
        if not pid:
            continue
        ctype = str(r.get("chunk_type") or "text")
        if ctype == "text":
            parent = parent_map.get(pid)
            if parent is None:
                continue
            if (parent.chunk_type or "") != "parent_text" or not (
                parent.content or ""
            ).strip():
                continue
            _assign_scoped_image_info(r, scoped, _hit_id(r))
            parent_content = prune_markdown_images_by_image_info(
                parent.content or "", str(r.get("image_info") or "")
            )
            r["content"] = join_chunk_content(
                parent_content, str(r.get("content") or ""), "\n\n"
            )
            r["content_rewritten"] = True
            subs = list(r.get("sub_chunk_ids") or [])
            rid = _hit_id(r)
            if rid and rid not in subs:
                subs.append(rid)
                r["sub_chunk_ids"] = subs
            continue

        if not is_image_child_chunk_type(ctype):
            continue

        text_parent = parent_map.get(pid)
        if text_parent is None:
            continue
        if (text_parent.chunk_type or "") != "text" or not (
            text_parent.content or ""
        ).strip():
            continue
        hit_image_info = str(r.get("image_info") or "")
        child_recognized = str(r.get("content") or "")
        content_source = text_parent
        gpid = str(getattr(text_parent, "parent_chunk_id", "") or "")
        if gpid:
            grand = parent_map.get(gpid)
            if (
                grand is not None
                and (grand.chunk_type or "") == "parent_text"
                and (grand.content or "").strip()
            ):
                content_source = grand
        r["chunk_index"] = getattr(text_parent, "chunk_index", r.get("chunk_index"))
        _assign_scoped_image_info(r, scoped, text_parent.id)
        if not r.get("image_info") and hit_image_info:
            r["image_info"] = filter_image_info_by_content_urls(
                text_parent.content or "", hit_image_info
            )
        text_content = prune_markdown_images_by_image_info(
            text_parent.content or "", str(r.get("image_info") or "")
        )
        parent_content = prune_markdown_images_by_image_info(
            content_source.content or "", str(r.get("image_info") or "")
        )
        r["content"] = join_chunk_content(parent_content, text_content, "\n\n")
        r["content"] = join_chunk_content(
            str(r.get("content") or ""), child_recognized, "\n\n"
        )
        r["image_info"] = clear_image_info_text_matching_body(
            str(r.get("image_info") or ""), child_recognized, ctype
        )
        r["content_rewritten"] = True
        subs = list(r.get("sub_chunk_ids") or [])
        rid = _hit_id(r)
        if rid and rid not in subs:
            subs.append(rid)
            r["sub_chunk_ids"] = subs
    return results


def chunk_trusted(chunk: dict[str, Any]) -> bool:
    """对照 chunkTrusted：未编辑、未改写、区间有效且长度与坐标一致。"""
    start = int(chunk.get("start_at") or 0)
    end = int(chunk.get("end_at") or 0)
    return (
        int(chunk.get("content_revision") or 0) == 0
        and not bool(chunk.get("content_rewritten"))
        and end > start
        and rune_len(str(chunk.get("content") or "")) == end - start
    )


def classify_merge(
    last_chunk: dict[str, Any],
    last_index: int,
    current: dict[str, Any],
) -> str:
    """对照 classifyMerge。"""
    last_start = int(last_chunk.get("start_at") or 0)
    last_end = int(last_chunk.get("end_at") or 0)
    cur_start = int(current.get("start_at") or 0)
    cur_end = int(current.get("end_at") or 0)
    if chunk_trusted(last_chunk) and chunk_trusted(current) and cur_start >= last_start:
        if cur_start > last_end:
            return _MERGE_SEPARATE
        if cur_end > last_end:
            return _MERGE_EXTEND
        if contains_chunk_content(
            str(last_chunk.get("content") or ""),
            str(current.get("content") or ""),
        ):
            return _MERGE_SUBSUME
        return _MERGE_JOIN_DISTINCT

    last_body = str(last_chunk.get("content") or "")
    cur_body = str(current.get("content") or "")
    text_contained = contains_chunk_content(last_body, cur_body) or contains_chunk_content(
        cur_body, last_body
    )
    sequential = int(current.get("chunk_index") or 0) == last_index + 1
    if not text_contained and not sequential:
        return _MERGE_SEPARATE
    return _MERGE_JOIN_TEXT


def _merge_image_info(target: dict[str, Any], source: dict[str, Any]) -> None:
    src = source.get("image_info")
    if not src:
        return
    import json

    try:
        source_infos = json.loads(src) if isinstance(src, str) else list(src or [])
    except (TypeError, ValueError, json.JSONDecodeError):
        return
    if not source_infos:
        return
    target_infos: list[Any] = []
    raw = target.get("image_info")
    if raw:
        try:
            target_infos = json.loads(raw) if isinstance(raw, str) else list(raw or [])
        except (TypeError, ValueError, json.JSONDecodeError):
            target["image_info"] = src if isinstance(src, str) else json.dumps(src)
            return
    target_infos.extend(source_infos)
    seen: set[str] = set()
    unique: list[Any] = []
    for info in target_infos:
        url = str((info or {}).get("url") or "")
        if url and url not in seen:
            seen.add(url)
            unique.append(info)
    target["image_info"] = json.dumps(unique, ensure_ascii=False)


def _inherit_image_evidence(target: dict[str, Any], source: dict[str, Any]) -> None:
    meta = source.get("metadata") or {}
    matched = source.get("matched_images") or []
    is_image = bool(matched) or str(source.get("chunk_type") or "") == "image_vector"
    is_image = is_image or str(meta.get("image_vector_match") or "") == "true"
    is_image = is_image or str(meta.get("kept_by") or "") == "image_vector"
    if not is_image:
        return
    kept = list(target.get("matched_images") or [])
    for image in matched:
        if image not in kept:
            kept.append(image)
    target["matched_images"] = kept
    tmeta = dict(target.get("metadata") or {})
    tmeta["image_vector_match"] = "true"
    target["metadata"] = tmeta


def _record_merged_child(target: dict[str, Any], source: dict[str, Any]) -> None:
    _inherit_image_evidence(target, source)
    sid = _hit_id(source)
    subs = list(target.get("sub_chunk_ids") or [])
    if sid and sid not in subs:
        subs.append(sid)
        target["sub_chunk_ids"] = subs
    _merge_image_info(target, source)


def merge_sequential_chunks(chunks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """对照 mergeSequentialChunks：可信坐标走位置合并，否则回退文本合并。"""
    if not chunks:
        return []
    ordered = sorted(
        chunks,
        key=lambda h: (int(h.get("chunk_index") or 0), _hit_id(h)),
    )
    groups: list[dict[str, Any]] = [dict(ordered[0])]
    last_indexes = [int(ordered[0].get("chunk_index") or 0)]
    for current in ordered[1:]:
        cur = dict(current)
        last = groups[-1]
        last_index = last_indexes[-1]
        situation = classify_merge(last, last_index, cur)
        if situation == _MERGE_SEPARATE:
            groups.append(cur)
            last_indexes.append(int(cur.get("chunk_index") or 0))
            continue
        if situation == _MERGE_EXTEND:
            overlap = int(last.get("end_at") or 0) - int(cur.get("start_at") or 0)
            last["content"] = append_trusted_content(
                str(last.get("content") or ""),
                str(cur.get("content") or ""),
                overlap,
            )
            last["end_at"] = cur.get("end_at")
            _record_merged_child(last, cur)
        elif situation == _MERGE_SUBSUME:
            _record_merged_child(last, cur)
        elif situation == _MERGE_JOIN_DISTINCT:
            last["content"] = join_chunk_content(
                str(last.get("content") or ""),
                str(cur.get("content") or ""),
                "\n\n",
            )
            _record_merged_child(last, cur)
        else:  # mergeJoinText
            last["content"] = join_chunk_content(
                str(last.get("content") or ""),
                str(cur.get("content") or ""),
                "\n\n",
            )
            _record_merged_child(last, cur)

        cur_index = int(cur.get("chunk_index") or 0)
        if cur_index > last_index:
            last_indexes[-1] = cur_index
        if float(cur.get("score") or 0) > float(last.get("score") or 0):
            last["score"] = cur.get("score")

    groups.sort(key=lambda h: float(h.get("score") or 0.0), reverse=True)
    return groups


def group_and_merge_current_content(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """对照 groupAndMergeCurrentContent。"""
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for chunk in results:
        kid = str(chunk.get("knowledge_id") or "")
        ctype = str(chunk.get("chunk_type") or "text")
        grouped[(kid, ctype)].append(chunk)
    merged: list[dict[str, Any]] = []
    for (_kid, _ctype), chunks in grouped.items():
        merged.extend(merge_sequential_chunks(chunks))
    merged.sort(
        key=lambda h: (-float(h.get("score") or 0.0), _hit_id(h)),
    )
    return merged


def populate_faq_answers(session: Any, results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """对照 populateFAQAnswers。"""
    faq_ids = [
        _hit_id(r)
        for r in results
        if str(r.get("chunk_type") or "") == "faq" and _hit_id(r)
    ]
    if not faq_ids:
        return results
    chunk_map = _list_chunks(session, faq_ids)
    for r in results:
        if str(r.get("chunk_type") or "") != "faq":
            continue
        cid = _hit_id(r)
        ch = chunk_map.get(cid)
        if ch is None:
            continue
        meta = dict(getattr(ch, "metadata", None) or {})
        question = str(meta.get("standard_question") or meta.get("question") or "").strip()
        answer = str(meta.get("standard_answer") or meta.get("answer") or "").strip()
        if not question and not answer:
            continue
        parts = []
        if question:
            parts.append(f"Q: {question}")
        if answer:
            parts.append(f"A: {answer}")
        r["content"] = "\n".join(parts)
        r["content_rewritten"] = True
    return results


def expand_short_context_with_neighbors(
    session: Any, results: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """对照 expandShortContextWithNeighbors。"""
    if session is None or not results:
        return results
    targets = [
        r
        for r in results
        if str(r.get("chunk_type") or "text") == "text"
        and _hit_id(r)
        and rune_len(str(r.get("content") or "")) < _EXPAND_MIN
    ]
    if not targets:
        return results

    base_ids = [_hit_id(r) for r in targets]
    chunk_map = _list_chunks(session, base_ids)
    neighbor_ids: set[str] = set()
    for ch in chunk_map.values():
        if getattr(ch, "pre_chunk_id", ""):
            neighbor_ids.add(ch.pre_chunk_id)
        if getattr(ch, "next_chunk_id", ""):
            neighbor_ids.add(ch.next_chunk_id)
    neighbor_ids -= set(chunk_map.keys())
    if neighbor_ids:
        chunk_map.update(_list_chunks(session, list(neighbor_ids)))

    for res in targets:
        base = chunk_map.get(_hit_id(res))
        if base is None or (base.chunk_type or "text") != "text":
            continue
        prev_c = ""
        next_c = ""
        prev_id = base.pre_chunk_id or ""
        next_id = base.next_chunk_id or ""
        if prev_id and prev_id in chunk_map:
            prev_ch = chunk_map[prev_id]
            if (prev_ch.knowledge_id or "") == (base.knowledge_id or ""):
                prev_c = prev_ch.content or ""
        if next_id and next_id in chunk_map:
            next_ch = chunk_map[next_id]
            if (next_ch.knowledge_id or "") == (base.knowledge_id or ""):
                next_c = next_ch.content or ""
        merged = join_chunk_content(prev_c, base.content or "", "\n\n")
        merged = join_chunk_content(merged, next_c, "\n\n")
        if rune_len(merged) > _EXPAND_MAX:
            # 官方 mergeOrderedContent 会裁剪；这里按 rune 窗口简单裁
            runes = list(merged)
            keep = _EXPAND_MAX
            # 尽量保留中间 base
            base_len = rune_len(base.content or "")
            if base_len >= keep:
                merged = (base.content or "")[:keep]
            else:
                side = (keep - base_len) // 2
                merged = "".join(runes[:keep]) if len(runes) > keep else merged
                _ = side
        if merged and merged != res.get("content"):
            res["content"] = merged
            res["content_rewritten"] = True
    return results


def get_search_result_from_history(chat: ChatManage) -> list[dict[str, Any]]:
    """对照 getSearchResultFromHistory：最近一轮带 knowledge_references 的历史。"""
    hist = chat.history or []
    if not hist:
        return []
    for item in reversed(hist):
        refs = item.get("knowledge_references") or []
        if not refs:
            continue
        out: list[dict[str, Any]] = []
        for ref in refs:
            r = dict(ref)
            r["match_type"] = _MATCH_TYPE_HISTORY
            out.append(r)
        return out
    return []


def filter_history_results(
    chat: ChatManage, current: list[dict[str, Any]] | None
) -> list[dict[str, Any]]:
    """对照 filterHistoryResults。"""
    from ragbase.searchutil.textutil import token_overlap_ratio, tokenize_simple

    raw = get_search_result_from_history(chat)
    if not raw:
        return []

    existing: set[str] = set()
    for r in current or []:
        rid = _hit_id(r)
        if rid:
            existing.add(rid)

    query = str(chat.rewrite_query or chat.query or "")
    if not query.strip():
        query = str(chat.query or "")
    query_tokens = tokenize_simple(query)

    filtered: list[dict[str, Any]] = []
    for r in raw:
        rid = _hit_id(r)
        if rid and rid in existing:
            continue
        sim = token_overlap_ratio(query_tokens, tokenize_simple(str(r.get("content") or "")))
        if sim < _HISTORY_MIN_SIMILARITY:
            continue
        row = dict(r)
        row["match_type"] = _MATCH_TYPE_HISTORY
        row["score"] = float(row.get("score") or 0.0) * _HISTORY_SCORE_DISCOUNT
        meta = dict(row.get("metadata") or {})
        meta["history_similarity"] = f"{sim:.4f}".rstrip("0").rstrip(".")
        row["metadata"] = meta
        filtered.append(row)
        if len(filtered) >= _MAX_HISTORY_RESULTS:
            break
    return filtered


def inject_history_results(
    chat: ChatManage, current: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """对照 injectHistoryResults。"""
    history_hits = filter_history_results(chat, current)
    if not history_hits:
        return current
    combined = list(current) + history_hits
    return remove_duplicate_results(combined)


def remove_partial_overlaps(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """对照 removePartialOverlaps。"""
    from ragbase.searchutil.textutil import (
        is_content_contained,
        normalize_content,
        shorter_only_fraction,
        token_overlap_ratio,
        tokenize_simple,
    )

    if len(results) <= 1:
        return results

    class _Entry:
        __slots__ = ("norm", "result", "tokens")

        def __init__(self, result: dict[str, Any]) -> None:
            self.norm = normalize_content(str(result.get("content") or ""))
            self.result = result
            self.tokens: set[str] | None = None

        def tokens_of(self) -> set[str]:
            if self.tokens is None:
                self.tokens = tokenize_simple(str(self.result.get("content") or ""))
            return self.tokens

    entries = [_Entry(r) for r in results]
    removed: set[int] = set()

    for i in range(len(entries)):
        if i in removed:
            continue
        for j in range(i + 1, len(entries)):
            if j in removed:
                continue
            a, b = entries[i], entries[j]
            short_idx, long_idx = i, j
            if len(a.norm) > len(b.norm):
                short_idx, long_idx = j, i

            contained = is_content_contained(entries[short_idx].norm, entries[long_idx].norm)
            if not contained:
                short_tokens = entries[short_idx].tokens_of()
                long_tokens = entries[long_idx].tokens_of()
                small, large = min(len(short_tokens), len(long_tokens)), max(
                    len(short_tokens), len(long_tokens)
                )
                if (
                    small * _MAX_OVERLAP_SIZE_RATIO < large
                    or token_overlap_ratio(short_tokens, long_tokens) < _OVERLAP_THRESHOLD
                ):
                    continue
                if shorter_only_fraction(short_tokens, long_tokens) > _MAX_SHORTER_ONLY_FRACTION:
                    continue

            victim = short_idx
            if float(entries[short_idx].result.get("score") or 0) > float(
                entries[long_idx].result.get("score") or 0
            ):
                victim = long_idx

            removed.add(victim)
            kept_idx = j if victim == i else i
            _inherit_image_evidence(entries[kept_idx].result, entries[victim].result)

    out: list[dict[str, Any]] = []
    for idx, ent in enumerate(entries):
        if idx not in removed:
            out.append(ent.result)
    return out


def _contains_sub_chunk_ids(ids: list[str] | None, cid: str) -> bool:
    return bool(cid and cid in (ids or []))


def _chunk_image_info(chunk: Any) -> str:
    meta = getattr(chunk, "metadata", None) or {}
    if isinstance(meta, dict):
        raw = meta.get("image_info")
        if raw:
            return str(raw)
    return str(getattr(chunk, "image_info", "") or "")


def attach_citation_sources(session: Any, results: list[dict[str, Any]]) -> None:
    """对照 attachCitationSources（合并块展开为可引用子源）。"""
    from ragbase.searchutil.imageinfo import (
        filter_image_info_by_content_urls,
        is_image_child_chunk_type,
        prune_markdown_images_by_image_info,
    )

    if session is None:
        return

    ids: set[str] = set()
    for r in results:
        subs = r.get("sub_chunk_ids") or []
        if subs:
            r["content_rewritten"] = True
        if r.get("content_rewritten"):
            rid = _hit_id(r)
            if rid:
                ids.add(rid)
            for sid in subs:
                if sid:
                    ids.add(str(sid))
    if not ids:
        return

    by_id = dict(_list_chunks(session, list(ids)))

    parents: set[str] = set()
    for c in by_id.values():
        pid = str(getattr(c, "parent_chunk_id", "") or "")
        if pid:
            parents.add(pid)
    if parents:
        by_id.update(_list_chunks(session, list(parents)))
        more: set[str] = set()
        for c in list(by_id.values()):
            pid = str(getattr(c, "parent_chunk_id", "") or "")
            if pid and pid not in by_id:
                more.add(pid)
        if more:
            by_id.update(_list_chunks(session, list(more)))

    parent_keys = {
        str(getattr(c, "parent_chunk_id", "") or "")
        for c in by_id.values()
        if getattr(c, "parent_chunk_id", None)
    }
    parent_keys.discard("")
    if parent_keys:
        from ragbase.services.chunk import ChunkService

        for ch in ChunkService(session).ListChunksByParentIDsOnly(list(parent_keys)):
            by_id[ch.id] = ch

    text_parent_ids = [
        c.id for c in by_id.values() if (c.chunk_type or "") == "text"
    ]
    if text_parent_ids:
        from ragbase.services.chunk import ChunkService

        for ch in ChunkService(session).ListChunksByParentIDsOnly(text_parent_ids):
            ctype = ch.chunk_type or ""
            if is_image_child_chunk_type(ctype):
                by_id[ch.id] = ch

    for r in results:
        if not r.get("content_rewritten"):
            continue
        rid = _hit_id(r)
        anchor = by_id.get(rid)
        if anchor is not None and int(getattr(anchor, "content_revision", 0) or 0) != int(
            r.get("content_revision") or 0
        ):
            r["citation_sources"] = None
            continue

        allowed_parents: set[str] = set()
        sub_ids = [str(x) for x in (r.get("sub_chunk_ids") or []) if x]
        for cid in [rid, *sub_ids]:
            ch = by_id.get(cid or "")
            if ch is None:
                continue
            pid = str(getattr(ch, "parent_chunk_id", "") or "")
            if pid:
                allowed_parents.add(pid)
            parent = by_id.get(pid)
            if parent is not None and (parent.chunk_type or "") == "text":
                gpid = str(getattr(parent, "parent_chunk_id", "") or "")
                if gpid:
                    allowed_parents.add(gpid)

        kb_id = str(r.get("knowledge_base_id") or "")
        kid = str(r.get("knowledge_id") or "")
        merged_body = str(r.get("content") or "")
        img_info = str(r.get("image_info") or "")

        candidates: list[Any] = []
        for c in by_id.values():
            if not getattr(c, "is_enabled", True):
                continue
            if (c.knowledge_id or "") != kid or (c.knowledge_base_id or "") != kb_id:
                continue
            if not (c.content or "").strip():
                continue
            if (c.chunk_type or "") == "parent_text":
                continue

            related = (
                c.id == rid
                or _contains_sub_chunk_ids(sub_ids, c.id)
                or str(getattr(c, "parent_chunk_id", "") or "") in allowed_parents
            )
            parent = by_id.get(str(getattr(c, "parent_chunk_id", "") or ""))
            if parent is not None and is_image_child_chunk_type(c.chunk_type or ""):
                gpid = str(getattr(parent, "parent_chunk_id", "") or "")
                if gpid in allowed_parents:
                    related = True
            if not related:
                continue

            body = prune_markdown_images_by_image_info(c.content or "", img_info)
            image_hit = False
            if is_image_child_chunk_type(c.chunk_type or ""):
                ch_img = _chunk_image_info(c)
                image_hit = bool(
                    filter_image_info_by_content_urls(merged_body, ch_img)
                )
            if (
                c.id == rid
                or _contains_sub_chunk_ids(sub_ids, c.id)
                or image_hit
                or (body.strip() and body in merged_body)
            ):
                candidates.append(c)

        candidates.sort(
            key=lambda c: (int(getattr(c, "chunk_index", 0) or 0), c.id),
        )

        sources: list[dict[str, Any]] = []
        for c in candidates:
            src = dict(r)
            src["id"] = c.id
            src["content"] = c.content or ""
            src["chunk_index"] = getattr(c, "chunk_index", 0)
            src["chunk_type"] = c.chunk_type or "text"
            src["parent_chunk_id"] = getattr(c, "parent_chunk_id", "") or ""
            src["source_locators"] = list(getattr(c, "source_locators", None) or [])
            src["image_info"] = _chunk_image_info(c)
            src["start_at"] = getattr(c, "start_at", 0)
            src["end_at"] = getattr(c, "end_at", 0)
            src["content_revision"] = getattr(c, "content_revision", 0)
            src["context_header"] = getattr(c, "context_header", "") or ""
            src["chunk_metadata"] = dict(getattr(c, "metadata", None) or {})
            src["matched_content"] = ""
            src["content_rewritten"] = False
            src["sub_chunk_ids"] = []
            src["citation_sources"] = []
            sources.append(src)
        r["citation_sources"] = sources


class PluginMerge:
    def activation_events(self) -> list[str]:
        return [EventType.CHUNK_MERGE]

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
        if not chat.needs_retrieval():
            return next_fn()

        rows = select_input_results(chat)
        rows = remove_duplicate_results(rows)
        rows = inject_history_results(chat, rows)
        if not rows:
            chat.merge_result = []
            return next_fn()

        rows = resolve_parent_chunks(session, rows)
        rows = group_and_merge_current_content(rows)
        rows = populate_faq_answers(session, rows)
        rows = expand_short_context_with_neighbors(session, rows)
        rows = group_and_merge_current_content(rows)
        rows = remove_partial_overlaps(rows)
        attach_citation_sources(session, rows)
        rows = remove_duplicate_results(rows)

        chat.merge_result = rows
        return next_fn()
