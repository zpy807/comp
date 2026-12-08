"""HybridSearch：解析 store 组 → 检索 → 归一化 → 融合 → 截断。"""

from __future__ import annotations

from collections import defaultdict

from sqlalchemy.orm import Session

from ragbase.retrieve.factory import CreateRetrieveEngineForKB, TenantStoreOwnership
from ragbase.retrieve.fusion import classify_retrieval_results, fuse_or_deduplicate
from ragbase.retrieve.normalizer import has_mixed_engine_types, normalize_retrieve_results
from ragbase.retrieve.registry import get_default_registry
from ragbase.retrieve.tenant_config import get_retrieval_config
from ragbase.retrieve.types import RetrieveParams, RetrieverType
from ragbase.store.db import RagbaseChunk, RagbaseKnowledge, RagbaseKnowledgeBase
from ragbase.types.models import MatchType, SearchParams, SearchResult


def _kb_vector_enabled(kb: RagbaseKnowledgeBase) -> bool:
    strategy = kb.indexing_strategy or {}
    return strategy.get("vector_enabled", True) is not False


def _kb_keyword_enabled(kb: RagbaseKnowledgeBase) -> bool:
    strategy = kb.indexing_strategy or {}
    return strategy.get("keyword_enabled", True) is not False


def _kb_is_faq(kb: RagbaseKnowledgeBase) -> bool:
    return (kb.type or "").lower() == "faq"


class HybridSearchService:
    """对齐 Ragbase HybridSearch 调度与融合。"""

    def __init__(self, session: Session):
        self.session = session

    def HybridSearch(self, knowledge_base_id: str, params: SearchParams) -> list[SearchResult]:
        if not (params.query_text or "").strip() and not params.query_embedding:
            raise ValueError("query_text is required")

        kb_ids = list(params.knowledge_base_ids or [knowledge_base_id])
        if knowledge_base_id and knowledge_base_id not in kb_ids:
            kb_ids = [knowledge_base_id] + [x for x in kb_ids if x != knowledge_base_id]

        kbs: dict[str, RagbaseKnowledgeBase] = {}
        for kid in kb_ids:
            row = self.session.get(RagbaseKnowledgeBase, kid)
            if row is not None and row.deleted_at is None:
                kbs[kid] = row
        if not kbs:
            return []

        disable_kw = bool(params.disable_keywords_match)
        disable_vec = bool(params.disable_vector_match)
        image_vector_on: dict[str, bool] = {}
        for kid, kb in kbs.items():
            img = kb.image_processing_config or {}
            # 图片向量召回：需同时开启库级图片向量与向量索引
            image_vector_on[kid] = bool(img.get("image_vector_enabled")) and _kb_vector_enabled(
                kb
            )

        if disable_kw and disable_vec:
            return []

        if params.query_embedding:
            q_emb = list(params.query_embedding)
        else:
            # 有远程向量模型且带 base_url 时走 runtime，否则 bag_embedding
            from ragbase.services.model_embed import embed_text_for_kb

            primary_kb = next(iter(kbs.values()))
            q_emb = embed_text_for_kb(self.session, primary_kb, params.query_text)
        self._check_embedding_dimension(list(kbs.keys()), q_emb)

        limit = params.match_count or 5
        if limit > 30:
            limit = 30
        # 过召回池：略大于最终截断
        top_k = max(limit * 2, 50)
        if top_k > 500:
            top_k = 500

        tenant_id = next(iter(kbs.values())).tenant_id or 1
        retrieval_cfg = get_retrieval_config(int(tenant_id))

        # 按 (vector_store_id, tenant) 分组
        groups: dict[tuple[str, int], list[str]] = defaultdict(list)
        for kid, kb in kbs.items():
            vs = (kb.vector_store_id or "").strip()
            groups[(vs, int(kb.tenant_id or tenant_id))].append(kid)

        registry = get_default_registry()
        registry.set_session(self.session)
        # 按需重建：库里有 store、进程内尚未注册时现场构建（延迟导入避免循环依赖）
        from ragbase.retrieve.bootstrap import build_engine_for_type
        from ragbase.retrieve.vector_store_svc import VectorStoreRepoAdapter

        registry.ConfigureRehydrate(
            repo=VectorStoreRepoAdapter(self.session),
            factory=lambda store: build_engine_for_type(
                getattr(store, "engine_type", "postgres"), session=self.session
            ),
        )
        ownership = TenantStoreOwnership(session=self.session)

        all_results = []
        engine_types_seen: set[str] = set()
        for (store_id, tid), group_kb_ids in groups.items():
            composite = CreateRetrieveEngineForKB(
                registry,
                ownership,
                tid,
                store_id or None,
            )
            composite.set_session(self.session)
            for eng in composite.engines():
                engine_types_seen.add(eng.EngineType())

            group_kbs = [kbs[i] for i in group_kb_ids if i in kbs]
            retrieve_params = self._build_retrieval_params(
                composite,
                group_kbs,
                params,
                q_emb,
                top_k,
                image_vector_on,
                disable_kw=disable_kw,
                disable_vec=disable_vec,
            )
            if not retrieve_params:
                continue
            all_results.extend(composite.Retrieve(retrieve_params))

        if has_mixed_engine_types(all_results) or len(engine_types_seen) > 1:
            normalize_retrieve_results(all_results)

        vector_lists, keyword_lists = classify_retrieval_results(all_results)
        fused = fuse_or_deduplicate(vector_lists, keyword_lists, retrieval_cfg)
        fused = fused[:limit]

        results = [self._to_search_result(hit) for hit in fused]
        # GraphRAG：从问题抽实体 → SearchNode → 把未见过的证据分块并入候选
        results = self._merge_graph_hits(
            results,
            query=params.query_text or "",
            kbs=kbs,
            knowledge_ids=list(params.knowledge_ids or []),
            limit=limit,
        )
        return results

    def _merge_graph_hits(
        self,
        results: list[SearchResult],
        *,
        query: str,
        kbs: dict[str, RagbaseKnowledgeBase],
        knowledge_ids: list[str],
        limit: int,
    ) -> list[SearchResult]:
        from ragbase.graph.config import graph_store_available
        from ragbase.graph.graphrag import extract_entities_from_query, search_entities_into_hits
        from ragbase.services.knowledge_base import IsGraphEnabled

        if not query.strip() or not graph_store_available():
            return results
        entity_kb_ids = [kid for kid, kb in kbs.items() if IsGraphEnabled(kb)]
        if not entity_kb_ids:
            return results

        entities = extract_entities_from_query(query, chat_fn=None)
        if not entities:
            return results
        graph_out = search_entities_into_hits(
            knowledge_base_ids=entity_kb_ids,
            entities=entities,
            session=self.session,
            knowledge_ids=knowledge_ids or None,
        )
        seen = {r.id for r in results}
        extra: list[SearchResult] = []
        for hit in graph_out.get("hits") or []:
            cid = str(hit.get("id") or "")
            if not cid or cid in seen:
                continue
            seen.add(cid)
            kn = self.session.get(RagbaseKnowledge, hit.get("knowledge_id") or "")
            ch = self.session.get(RagbaseChunk, cid)
            if ch is None or not getattr(ch, "is_enabled", True):
                continue
            if kn is not None and getattr(kn, "deleted_at", None) is not None:
                continue
            extra.append(
                SearchResult(
                    id=cid,
                    content=str(hit.get("content") or (ch.content if ch else "")),
                    knowledge_id=str(hit.get("knowledge_id") or ""),
                    knowledge_base_id=str(hit.get("knowledge_base_id") or ""),
                    score=float(hit.get("score") or 1.0),
                    match_type=int(MatchType.HYBRID),
                    chunk_index=int(hit.get("chunk_index") or (ch.chunk_index if ch else 0)),
                    knowledge_title=kn.title if kn else "",
                    knowledge_filename=kn.file_name if kn else "",
                    knowledge_source=kn.source if kn else "",
                    knowledge_channel=kn.channel if kn else "web",
                    start_at=ch.start_at if ch else 0,
                    end_at=ch.end_at if ch else 0,
                    seq=ch.chunk_index if ch else 0,
                    chunk_type=ch.chunk_type if ch else "text",
                    parent_chunk_id=ch.parent_chunk_id if ch else "",
                    source_locators=(
                        getattr(ch, "source_locators", None)
                        or (ch.metadata_json or {}).get("source_locators")
                        or []
                        if ch
                        else []
                    ),
                )
            )
            if len(results) + len(extra) >= max(limit, 30):
                break
        if not extra:
            return results
        return results + extra

    def _build_retrieval_params(
        self,
        composite,
        group_kbs: list[RagbaseKnowledgeBase],
        params: SearchParams,
        q_emb: list[float],
        top_k: int,
        image_vector_on: dict[str, bool],
        *,
        disable_kw: bool,
        disable_vec: bool,
    ) -> list[RetrieveParams]:
        """对齐 Go buildRetrievalParams：按库类型拆 FAQ 向量 / 文档向量 / 文档关键词。"""
        faq_vector_ids: list[str] = []
        doc_vector_ids: list[str] = []
        doc_keyword_ids: list[str] = []
        for kb in group_kbs:
            if _kb_vector_enabled(kb):
                if _kb_is_faq(kb):
                    faq_vector_ids.append(kb.id)
                else:
                    doc_vector_ids.append(kb.id)
            if _kb_keyword_enabled(kb) and not _kb_is_faq(kb):
                doc_keyword_ids.append(kb.id)

        out: list[RetrieveParams] = []
        knowledge_ids = list(params.knowledge_ids or [])
        tag_ids = list(params.tag_ids or [])
        # 官方 SearchParams.ScopeTagIDs：文档标签范围；无 TagIDs 时用 scope
        if not tag_ids and getattr(params, "scope_tag_ids", None):
            tag_ids = list(params.scope_tag_ids or [])

        def _append_vector(kb_ids: list[str], knowledge_type: str) -> None:
            if not kb_ids:
                return
            out.append(
                RetrieveParams(
                    query=params.query_text or "",
                    embedding=q_emb,
                    knowledge_base_ids=kb_ids,
                    knowledge_ids=knowledge_ids,
                    tag_ids=tag_ids,
                    top_k=top_k,
                    threshold=params.vector_threshold,
                    retriever_type=RetrieverType.VECTOR,
                    knowledge_type=knowledge_type,
                    image_vector_enabled_by_kb={
                        k: image_vector_on.get(k, False) for k in kb_ids
                    },
                )
            )

        if (
            composite.SupportRetriever(RetrieverType.VECTOR)
            and not disable_vec
            and (faq_vector_ids or doc_vector_ids)
        ):
            _append_vector(doc_vector_ids, "")
            _append_vector(faq_vector_ids, "faq")

        if (
            composite.SupportRetriever(RetrieverType.KEYWORDS)
            and not disable_kw
            and doc_keyword_ids
        ):
            out.append(
                RetrieveParams(
                    query=params.query_text or "",
                    embedding=q_emb,
                    knowledge_base_ids=doc_keyword_ids,
                    knowledge_ids=knowledge_ids,
                    tag_ids=tag_ids,
                    top_k=top_k,
                    threshold=params.keyword_threshold,
                    retriever_type=RetrieverType.KEYWORDS,
                    image_vector_enabled_by_kb={
                        k: image_vector_on.get(k, False) for k in doc_keyword_ids
                    },
                )
            )
        return out

    def _check_embedding_dimension(self, kb_ids: list[str], q_emb: list[float]) -> None:
        if not q_emb:
            return
        q = (
            self.session.query(RagbaseChunk)
            .filter(RagbaseChunk.knowledge_base_id.in_(kb_ids))
            .filter(RagbaseChunk.deleted_at.is_(None))
            .filter(RagbaseChunk.chunk_type != "parent_text")
            .filter(RagbaseChunk.is_enabled.is_(True))
        )
        for ch in q.limit(20):
            emb = ch.embedding or []
            if not emb:
                continue
            if len(emb) != len(q_emb):
                raise ValueError(
                    "embedding vector dimension does not match stored chunks: "
                    f"expected_dimension={len(emb)} actual_dimension={len(q_emb)} "
                    f"knowledge_base_id={ch.knowledge_base_id}"
                )
            break

    def _to_search_result(self, hit) -> SearchResult:
        kn = self.session.get(RagbaseKnowledge, hit.knowledge_id)
        ch = self.session.get(RagbaseChunk, hit.chunk_id or hit.id)
        match_type = hit.match_type
        if match_type not in (
            int(MatchType.VECTOR),
            int(MatchType.KEYWORD),
            int(MatchType.HYBRID),
        ):
            match_type = int(MatchType.VECTOR)
        return SearchResult(
            id=hit.chunk_id or hit.id,
            content=hit.content or (ch.content if ch else ""),
            knowledge_id=hit.knowledge_id,
            knowledge_base_id=hit.knowledge_base_id,
            score=round(float(hit.score), 6),
            match_type=match_type,
            chunk_index=hit.chunk_index
            if hit.chunk_index
            else (ch.chunk_index if ch else 0),
            knowledge_title=kn.title if kn else "",
            knowledge_filename=kn.file_name if kn else "",
            knowledge_source=kn.source if kn else "",
            knowledge_channel=kn.channel if kn else "web",
            start_at=ch.start_at if ch else 0,
            end_at=ch.end_at if ch else 0,
            seq=ch.chunk_index if ch else hit.chunk_index,
            chunk_type=hit.chunk_type or (ch.chunk_type if ch else "text"),
            parent_chunk_id=ch.parent_chunk_id if ch else "",
            source_locators=(
                getattr(ch, "source_locators", None)
                or (ch.metadata_json or {}).get("source_locators")
                or []
                if ch
                else []
            ),
        )
