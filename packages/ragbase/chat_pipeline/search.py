"""对照 chat_pipeline/search.go：按向量模型分组检索 + 可选联网 + 低召回后置 expansion。"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Callable

from ragbase.chat_pipeline.errors import ErrSearchNothing, PluginError
from ragbase.chat_pipeline.query_expansion import expand_queries
from ragbase.chat_pipeline.types import ChatManage, EventType
from ragbase.searchutil.web import convert_web_search_results
from ragbase.types.models import SearchParams
from ragbase.types.search_scope import (
    SEARCH_TARGET_KB,
    SEARCH_TARGET_KNOWLEDGE,
    SearchTarget,
    build_search_targets,
    has_knowledge_retrieval_scope,
)

WebSearchFn = Callable[[str, int], list[dict[str, Any]]]


def _hit_dict(row: Any, *, kb_id: str = "") -> dict[str, Any]:
    d = row.to_dict() if hasattr(row, "to_dict") else dict(row)
    if kb_id and not d.get("knowledge_base_id"):
        d["knowledge_base_id"] = kb_id
    return d


def _resolve_embedding_model_keys(session: Any, kb_ids: list[str]) -> dict[str, str]:
    """对照 ResolveEmbeddingModelKeys：同模型名+端点+维度共用一组。"""
    out: dict[str, str] = {}
    if session is None:
        for kid in kb_ids:
            out[kid] = ""
        return out
    from ragbase.store.db import RagbaseKnowledgeBase, RagbaseModel

    for kid in kb_ids:
        kb = session.get(RagbaseKnowledgeBase, kid)
        if kb is None:
            out[kid] = ""
            continue
        mid = str(getattr(kb, "embedding_model_id", "") or "").strip()
        if not mid:
            out[kid] = ""
            continue
        row = session.get(RagbaseModel, mid)
        if row is None:
            out[kid] = mid
            continue
        params = row.parameters or {}
        base = str(params.get("base_url") or "").strip()
        dim = int((params.get("embedding_parameters") or {}).get("dimension") or 0)
        name = str(getattr(row, "name", "") or mid)
        out[kid] = f"{name}|{base}|{dim}"
    return out


def _query_embedding(
    session: Any,
    kb_id: str,
    query_text: str,
    query_image: bytes | None,
) -> list[float]:
    """对照 queryVector：有图时尝试图像向量，否则文本向量。"""
    from ragbase.services.model_embed import embed_text_for_kb
    from ragbase.store.db import RagbaseKnowledgeBase

    kb = session.get(RagbaseKnowledgeBase, kb_id) if session is not None else None
    if query_image:
        # 官方：图查询不能静默退回文本；本仓若无图 embedding 能力则抛错
        try:
            from ragbase.services.model_embed import embed_image_for_kb  # type: ignore

            return list(embed_image_for_kb(session, kb, query_image))
        except ImportError as exc:
            raise RuntimeError(
                f"knowledge base {kb_id} cannot embed the query image"
            ) from exc
        except Exception as exc:
            raise RuntimeError(
                f"knowledge base {kb_id} cannot embed the query image: {exc}"
            ) from exc
    return list(embed_text_for_kb(session, kb, query_text))


def _target_reports_embed_failure(kb: Any) -> bool:
    """无关键词索引时，embedding 失败必须向上报错。"""
    if kb is None:
        return True
    indexing = getattr(kb, "indexing_strategy", None) or {}
    if isinstance(indexing, dict):
        # 有显式关闭关键词时视为无 keyword fallback
        if indexing.get("keyword_enabled") is False:
            return True
    return False


class PluginSearch:
    def __init__(self, web_search_fn: WebSearchFn | None = None) -> None:
        self._web_search_fn = web_search_fn

    def activation_events(self) -> list[str]:
        return [EventType.CHUNK_SEARCH]

    def _search_web(self, chat: ChatManage) -> list[dict[str, Any]]:
        # 对照 searchWebIfEnabled：无 provider_id 直接跳过
        if not chat.web_search_enabled:
            return []
        provider_id = (chat.web_search_provider_id or "").strip()
        if not provider_id and self._web_search_fn is None:
            return []
        search_fn = self._web_search_fn
        if search_fn is None:
            # 有 provider_id 时走环境/注册表检索
            from ragbase.agent.tools.web import duckduckgo_search, provider_search, _provider_url

            def _fn(q: str, n: int) -> list[dict[str, Any]]:
                if _provider_url():
                    return provider_search(q, max_results=n)
                return duckduckgo_search(q, max_results=n)

            search_fn = _fn
        max_results = int(chat.web_search_max_results or 0) or 10
        query = (chat.rewrite_query or chat.query or "").strip()
        if not query:
            return []
        try:
            raw = search_fn(query, max_results)
        except Exception:
            return []
        return convert_web_search_results(raw)

    def _hybrid(
        self,
        retrieve: Any,
        kb_id: str,
        params: SearchParams,
    ) -> list[dict[str, Any]]:
        rows = retrieve.HybridSearch(kb_id, params)
        return [_hit_dict(r, kb_id=kb_id) for r in rows]

    def _search_single_target(
        self,
        *,
        retrieve: Any,
        chat: ChatManage,
        target: SearchTarget,
        query_text: str,
        query_embedding: list[float] | None,
        disable_vector: bool,
    ) -> list[dict[str, Any]]:
        if target.type == SEARCH_TARGET_KNOWLEDGE and not target.knowledge_ids:
            return []
        vec_th, kw_th = target.recall_thresholds(
            chat.vector_threshold, chat.keyword_threshold
        )
        params = SearchParams(
            query_text=query_text,
            query_embedding=list(query_embedding) if query_embedding else None,
            vector_threshold=vec_th,
            keyword_threshold=kw_th,
            match_count=int(chat.embedding_top_k or 10) or 10,
            tag_ids=list(target.tag_ids or []),
            scope_tag_ids=list(target.scope_tag_ids or []),
            skip_context_enrichment=True,
            disable_vector_match=bool(disable_vector or chat.disable_vector_match),
            disable_keywords_match=bool(chat.disable_keywords_match),
        )
        if target.type == SEARCH_TARGET_KNOWLEDGE:
            params.knowledge_ids = list(target.knowledge_ids or [])
        return self._hybrid(retrieve, target.knowledge_base_id, params)

    def _search_by_targets(
        self,
        *,
        session: Any,
        retrieve: Any,
        chat: ChatManage,
    ) -> tuple[list[dict[str, Any]], Exception | None]:
        targets = list(chat.search_targets or [])
        if not targets:
            return [], None

        query_text = (chat.rewrite_query or "").strip()
        kb_ids = [t.knowledge_base_id for t in targets if t.knowledge_base_id]
        model_key_map = _resolve_embedding_model_keys(session, kb_ids)

        groups: dict[str, list[SearchTarget]] = {}
        for t in targets:
            key = model_key_map.get(t.knowledge_base_id, "")
            groups.setdefault(key, []).append(t)

        results: list[dict[str, Any]] = []
        first_err: list[Exception] = []
        lock_buf: list[dict[str, Any]] = []

        def record_error(err: Exception | None) -> None:
            if err is not None and not first_err:
                first_err.append(err)

        def append_hits(rows: list[dict[str, Any]]) -> None:
            lock_buf.extend(rows)

        from ragbase.store.db import RagbaseKnowledgeBase

        kb_map: dict[str, Any] = {}
        if session is not None:
            for kid in kb_ids:
                kb_map[kid] = session.get(RagbaseKnowledgeBase, kid)

        for model_key, group in groups.items():
            disable_vector = bool(chat.disable_vector_match)
            query_embedding: list[float] | None = None
            searchable = list(group)

            # 图查询且模型键未解析：逐目标图像 embedding
            if chat.query_image and not model_key and not disable_vector:
                for t in group:
                    try:
                        emb = _query_embedding(
                            session, t.knowledge_base_id, query_text, chat.query_image
                        )
                        append_hits(
                            self._search_single_target(
                                retrieve=retrieve,
                                chat=chat,
                                target=t,
                                query_text=query_text,
                                query_embedding=emb,
                                disable_vector=False,
                            )
                        )
                    except Exception as exc:  # noqa: BLE001
                        record_error(exc)
                continue

            if model_key and not disable_vector and session is not None:
                try:
                    emb = _query_embedding(
                        session,
                        group[0].knowledge_base_id,
                        query_text,
                        chat.query_image,
                    )
                    query_embedding = emb
                except Exception as exc:  # noqa: BLE001
                    if chat.query_image:
                        for t in group:
                            record_error(
                                RuntimeError(
                                    f"knowledge base {t.knowledge_base_id} cannot embed the query image: {exc}"
                                )
                            )
                        continue
                    kept: list[SearchTarget] = []
                    for t in group:
                        kb = kb_map.get(t.knowledge_base_id)
                        if _target_reports_embed_failure(kb):
                            record_error(
                                RuntimeError(
                                    f"knowledge base {t.knowledge_base_id} has no keyword fallback: {exc}"
                                )
                            )
                        else:
                            kept.append(t)
                    searchable = kept
                    disable_vector = True

            full_kb_ids: list[str] = []
            knowledge_targets: list[SearchTarget] = []
            for t in searchable:
                if t.type == SEARCH_TARGET_KB and not t.tag_ids:
                    full_kb_ids.append(t.knowledge_base_id)
                else:
                    knowledge_targets.append(t)

            # 同模型整库一次 HybridSearch
            if full_kb_ids:
                try:
                    params = SearchParams(
                        query_text=query_text,
                        query_embedding=list(query_embedding) if query_embedding else None,
                        knowledge_base_ids=list(full_kb_ids),
                        vector_threshold=float(chat.vector_threshold or 0.0),
                        keyword_threshold=float(chat.keyword_threshold or 0.0),
                        match_count=int(chat.embedding_top_k or 10) or 10,
                        skip_context_enrichment=True,
                        disable_vector_match=disable_vector,
                        disable_keywords_match=bool(chat.disable_keywords_match),
                    )
                    append_hits(self._hybrid(retrieve, full_kb_ids[0], params))
                except Exception as exc:  # noqa: BLE001
                    record_error(exc)

            for t in knowledge_targets:
                try:
                    append_hits(
                        self._search_single_target(
                            retrieve=retrieve,
                            chat=chat,
                            target=t,
                            query_text=query_text,
                            query_embedding=query_embedding,
                            disable_vector=disable_vector,
                        )
                    )
                except Exception as exc:  # noqa: BLE001
                    record_error(exc)

        results.extend(lock_buf)
        return results, (first_err[0] if first_err else None)

    def _run_query_expansion(
        self,
        *,
        retrieve: Any,
        chat: ChatManage,
    ) -> list[dict[str, Any]]:
        # 对照 runQueryExpansion：仅低召回且未关关键词时跑
        if chat.disable_keywords_match:
            return []
        expansions = expand_queries(chat.rewrite_query or "", chat.query or "")
        if not expansions or not chat.search_targets:
            return []
        exp_top_k = max(int(chat.embedding_top_k or 1) * 2, int(chat.rerank_top_k or 1) * 2)
        exp_kw_th = float(chat.keyword_threshold or 0.0) * 0.8
        out: list[dict[str, Any]] = []

        def one(q: str, t: SearchTarget) -> list[dict[str, Any]]:
            if not t.knowledge_base_id:
                return []
            vec_th, kw_th = t.recall_thresholds(chat.vector_threshold, exp_kw_th)
            params = SearchParams(
                query_text=q,
                vector_threshold=vec_th,
                keyword_threshold=kw_th,
                match_count=exp_top_k,
                tag_ids=list(t.tag_ids or []),
                scope_tag_ids=list(t.scope_tag_ids or []),
                disable_vector_match=True,
                skip_context_enrichment=True,
            )
            if t.type == SEARCH_TARGET_KNOWLEDGE:
                params.knowledge_ids = list(t.knowledge_ids or [])
            try:
                rows = self._hybrid(retrieve, t.knowledge_base_id, params)
            except Exception:
                return []
            for r in rows:
                r["knowledge_base_id"] = t.knowledge_base_id
            return rows

        jobs = [
            (q, t)
            for q in expansions
            for t in chat.search_targets
            if t and t.knowledge_base_id
        ]
        if not jobs:
            return []
        workers = min(16, len(jobs))
        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            futs = [pool.submit(one, q, t) for q, t in jobs]
            for fut in as_completed(futs):
                try:
                    out.extend(fut.result() or [])
                except Exception:
                    continue
        return out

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

        has_kb = has_knowledge_retrieval_scope(
            chat.search_targets,
            chat.knowledge_base_ids,
            chat.knowledge_ids,
        )
        if not has_kb and not chat.web_search_enabled:
            # 官方：无检索范围也无联网 → 不报错，继续后续阶段
            return next_fn()

        targets = list(chat.search_targets or [])
        if not targets and has_kb:
            targets = build_search_targets(
                knowledge_base_ids=chat.knowledge_base_ids,
                knowledge_ids=chat.knowledge_ids,
            )
            chat.search_targets = targets

        all_results: list[dict[str, Any]] = []
        kb_err: Exception | None = None

        def run_kb() -> tuple[list[dict[str, Any]], Exception | None]:
            if not targets:
                return [], None
            if retrieve is None:
                if not chat.web_search_enabled:
                    return [], RuntimeError("no retrieve service")
                return [], None
            return self._search_by_targets(
                session=session, retrieve=retrieve, chat=chat
            )

        def run_web() -> list[dict[str, Any]]:
            return self._search_web(chat)

        # 官方：KB 与联网并行
        with ThreadPoolExecutor(max_workers=2) as pool:
            f_kb = pool.submit(run_kb)
            f_web = pool.submit(run_web)
            kb_hits, kb_err = f_kb.result()
            web_hits = f_web.result()

        all_results.extend(kb_hits or [])
        all_results.extend(web_hits or [])

        if kb_err is not None and not all_results:
            return PluginError(str(kb_err), "search_failed", err=kb_err)

        chat.search_result = all_results

        # 官方：召回不足再做 keyword-only expansion
        if (
            chat.enable_query_expansion
            and retrieve is not None
            and len(chat.search_result) < max(1, int(chat.embedding_top_k or 1))
        ):
            exp = self._run_query_expansion(retrieve=retrieve, chat=chat)
            if exp:
                chat.search_result = list(chat.search_result) + exp

        if chat.search_result:
            return next_fn()
        return ErrSearchNothing
