"""对齐 Ragbase KnowledgeBaseService 核心方法名与配置字段。"""

from __future__ import annotations

import copy
from typing import Any

from sqlalchemy.orm import Session

from common.models import _utcnow
from ragbase.services.kb_activity import KBActivityService
from ragbase.services.quota import ensure_quota
from ragbase.services.util import new_id
from ragbase.store.db import (
    RagbaseAsyncTask,
    RagbaseChunk,
    RagbaseKnowledge,
    RagbaseKnowledgeBase,
    RagbaseKnowledgeTag,
    RagbaseKnowledgeTagRelation,
)
from ragbase.types.models import KnowledgeBase

_DEFAULT_INDEXING = {
    "vector_enabled": True,
    "keyword_enabled": True,
    "wiki_enabled": False,
    "graph_enabled": False,
}


def IsGraphEnabled(kb) -> bool:
    """对齐 KnowledgeBase.IsGraphEnabled。"""
    from ragbase.graph.kb_flags import is_graph_enabled

    return is_graph_enabled(kb)


def _validate_kb_model_ids(
    session: Session,
    *,
    embedding_model_id: str | None = None,
    summary_model_id: str | None = None,
    vlm_model_id: str | None = None,
) -> None:
    """模型存在时校验类型；种子未就绪时跳过，避免空库创建 KB 失败。"""
    from ragbase.store.db import RagbaseModel

    def _check(mid: str | None, want: str | tuple[str, ...], field: str) -> None:
        if not mid:
            return
        row = session.get(RagbaseModel, mid)
        if row is None or row.deleted_at is not None:
            # 库里还没有模型表数据时放行默认本地 id
            any_model = session.query(RagbaseModel.id).limit(1).first()
            if any_model is None and mid.startswith("local-"):
                return
            raise ValueError(f"{field} not found: {mid}")
        allowed = (want,) if isinstance(want, str) else want
        if row.type not in allowed:
            raise ValueError(f"{field} must be type {allowed}, got {row.type}")

    _check(embedding_model_id, "Embedding", "embedding_model_id")
    _check(summary_model_id, "KnowledgeQA", "summary_model_id")
    if vlm_model_id:
        _check(vlm_model_id, ("VLLM", "KnowledgeQA"), "vlm_model_id")


class KnowledgeBaseService:
    def __init__(
        self,
        session: Session,
        *,
        file_svc: Any = None,
        storage_resolver: Any = None,
    ):
        self.session = session
        self.activity = KBActivityService(session)
        # 对照官方 knowledgeBaseService.fileSvc / storageResolver
        self.file_svc = file_svc
        self.storage_resolver = storage_resolver

    def CreateKnowledgeBase(
        self,
        name: str,
        *,
        kb_type: str = "document",
        description: str = "",
        creator_id: str = "",
        tenant_id: int = 1,
        chunking_config: dict | None = None,
        image_processing_config: dict | None = None,
        indexing_strategy: dict | None = None,
        embedding_model_id: str = "local-embedding",
        summary_model_id: str = "local-summary",
        vector_store_id: str | None = None,
        faq_config: dict | None = None,
        wiki_config: dict | None = None,
        vlm_config: dict | None = None,
        asr_config: dict | None = None,
        auto_tag_config: dict | None = None,
        profile_config: dict | None = None,
        extract_config: dict | None = None,
        is_temporary: bool = False,
        actor: str = "",
    ) -> KnowledgeBase:
        kb_type = kb_type or "document"
        ensure_quota(self.session, tenant_id, 0)
        emb_id = embedding_model_id or "local-embedding"
        sum_id = summary_model_id or "local-summary"
        _validate_kb_model_ids(
            self.session, embedding_model_id=emb_id, summary_model_id=sum_id
        )
        from ragbase.graph.kb_flags import sync_legacy_graph_flags

        indexing = indexing_strategy or dict(_DEFAULT_INDEXING)
        extract = extract_config or {}
        indexing, extract = sync_legacy_graph_flags(indexing, extract)
        row = RagbaseKnowledgeBase(
            id=new_id(),
            name=name,
            type=kb_type,
            description=description,
            creator_id=creator_id,
            tenant_id=tenant_id,
            chunking_config=chunking_config
            or {
                "chunk_size": 512,
                "chunk_overlap": 80,
                "separators": ["\n\n", "\n", "。"],
                "parser_engine_rules": [],
            },
            image_processing_config=image_processing_config or {},
            indexing_strategy=indexing,
            extract_config=extract,
            embedding_model_id=emb_id,
            summary_model_id=sum_id,
            vector_store_id=vector_store_id,
            storage_backend_id="local-default",
            storage_provider_config={"provider": "local"},
            faq_config=faq_config
            or (
                {"index_mode": "question_answer", "question_index_mode": "combined"}
                if kb_type == "faq"
                else {}
            ),
            wiki_config=wiki_config or {},
            vlm_config=vlm_config or {},
            asr_config=asr_config or {},
            auto_tag_config=auto_tag_config or {},
            profile_config=profile_config or {},
            is_temporary=bool(is_temporary),
        )
        self.session.add(row)
        self.session.flush()
        self.activity.Record(
            tenant_id=tenant_id,
            kb_id=row.id,
            action="kb.created",
            actor=actor or creator_id,
            target_type="knowledge_base",
            target_id=row.id,
            details={"name": name, "type": kb_type},
        )
        return self._to_dto(row, enrich=True)

    def GetKnowledgeBase(self, kb_id: str) -> KnowledgeBase:
        return self._to_dto(self._get(kb_id), enrich=True)

    def GetKnowledgeBasesByIDsOnly(self, kb_ids: list[str]) -> list[RagbaseKnowledgeBase]:
        """对照 GetKnowledgeBasesByIDsOnly：不按租户过滤，供检索目标解析。"""
        ids = [str(x) for x in kb_ids if x]
        if not ids:
            return []
        return (
            self.session.query(RagbaseKnowledgeBase)
            .filter(RagbaseKnowledgeBase.id.in_(ids))
            .filter(RagbaseKnowledgeBase.deleted_at.is_(None))
            .all()
        )

    def ListKnowledgeBases(
        self,
        tenant_id: int | None = 1,
        *,
        creator: str | None = None,
        actor_id: str = "",
        include_temporary: bool = False,
    ) -> list[KnowledgeBase]:
        q = self.session.query(RagbaseKnowledgeBase).filter(
            RagbaseKnowledgeBase.deleted_at.is_(None)
        )
        if tenant_id is not None:
            q = q.filter_by(tenant_id=tenant_id)
        if not include_temporary:
            q = q.filter_by(is_temporary=False)
        if creator == "mine" and actor_id:
            q = q.filter_by(creator_id=actor_id)
        elif creator == "others" and actor_id:
            q = q.filter(RagbaseKnowledgeBase.creator_id != actor_id).filter(
                RagbaseKnowledgeBase.creator_id != ""
            )
        return [
            self._to_dto(r, enrich=True)
            for r in q.order_by(RagbaseKnowledgeBase.created_at.desc()).all()
        ]

    def UpdateKnowledgeBase(self, kb_id: str, patch: dict[str, Any] | None = None, **fields) -> KnowledgeBase:
        row = self._get(kb_id)
        data = {**(patch or {}), **fields}
        # VectorStoreID 创建后不可改
        data.pop("vector_store_id", None)
        data.pop("vector_store_id".upper(), None)

        scalable = {
            "name",
            "description",
            "chunking_config",
            "image_processing_config",
            "indexing_strategy",
            "vlm_config",
            "asr_config",
            "question_generation_config",
            "extract_config",
            "faq_config",
            "wiki_config",
            "auto_tag_config",
            "profile_config",
            "summary_model_id",
            "embedding_model_id",
            "vlm_model_id",
            "storage_backend_id",
            "storage_provider_config",
        }
        for key in scalable:
            if key in data and data[key] is not None:
                setattr(row, key, data[key])

        # IndexingStrategy.graph_enabled ↔ ExtractConfig.enabled 同步
        from ragbase.graph.kb_flags import (
            sync_graph_enabled_to_extract,
            sync_legacy_graph_flags,
        )

        indexing = dict(row.indexing_strategy or {})
        extract = dict(row.extract_config or {})
        if "indexing_strategy" in data and data["indexing_strategy"] is not None:
            extract = sync_graph_enabled_to_extract(indexing, extract)
        indexing, extract = sync_legacy_graph_flags(indexing, extract)
        row.indexing_strategy = indexing
        row.extract_config = extract

        _validate_kb_model_ids(
            self.session,
            embedding_model_id=getattr(row, "embedding_model_id", None),
            summary_model_id=getattr(row, "summary_model_id", None),
            vlm_model_id=getattr(row, "vlm_model_id", None) or None,
        )

        # 非 FAQ 清掉 FAQConfig；打开 wiki 索引时补空 WikiConfig
        if row.type != "faq":
            row.faq_config = {}
        indexing = row.indexing_strategy or {}
        if indexing.get("wiki_enabled") and not (row.wiki_config or {}):
            row.wiki_config = {}
        if row.type != "document":
            row.auto_tag_config = {}
            row.profile_config = {}

        row.updated_at = _utcnow()
        self.session.flush()
        self.activity.Record(
            tenant_id=row.tenant_id,
            kb_id=row.id,
            action="kb.updated",
            actor=str(data.get("actor") or ""),
            target_type="knowledge_base",
            target_id=row.id,
            details={"fields": [k for k in scalable if k in data]},
        )
        return self._to_dto(row, enrich=True)

    def DeleteKnowledgeBase(self, kb_id: str, *, actor: str = "") -> None:
        row = self._get(kb_id)
        # 先清检索引擎中该库索引
        try:
            from ragbase.retrieve.factory import CreateRetrieveEngineForKB, TenantStoreOwnership
            from ragbase.retrieve.registry import get_default_registry

            engine = CreateRetrieveEngineForKB(
                get_default_registry(),
                TenantStoreOwnership(session=self.session),
                int(row.tenant_id or 1),
                (row.vector_store_id or "").strip() or None,
            )
            engine.set_session(self.session)
            engine.DeleteByKnowledgeBaseID(kb_id)
        except Exception:  # noqa: BLE001
            pass
        # 级联软删知识与分块、清标签
        kids = [
            r.id
            for r in self.session.query(RagbaseKnowledge)
            .filter_by(knowledge_base_id=kb_id)
            .filter(RagbaseKnowledge.deleted_at.is_(None))
            .all()
        ]
        # 删除该库下所有知识的图谱命名空间
        try:
            from ragbase.graph.repository import get_graph_repository
            from ragbase.graph.types import NameSpace

            namespaces = [
                NameSpace(knowledge_base=kb_id, knowledge=kid) for kid in kids
            ]
            if namespaces:
                get_graph_repository().DelGraph(namespaces)
        except Exception:  # noqa: BLE001
            pass
        try:
            from ragbase.wiki.ingest import clear_wiki_for_knowledge_base

            clear_wiki_for_knowledge_base(self.session, kb_id)
        except Exception:  # noqa: BLE001
            pass
        now = _utcnow()
        if kids:
            self.session.query(RagbaseChunk).filter(RagbaseChunk.knowledge_id.in_(kids)).update(
                {"deleted_at": now}, synchronize_session=False
            )
            self.session.query(RagbaseKnowledge).filter(RagbaseKnowledge.id.in_(kids)).update(
                {"deleted_at": now, "parse_status": "deleting"},
                synchronize_session=False,
            )
            self.session.query(RagbaseKnowledgeTagRelation).filter(
                RagbaseKnowledgeTagRelation.knowledge_id.in_(kids)
            ).delete(synchronize_session=False)
        self.session.query(RagbaseKnowledgeTag).filter_by(knowledge_base_id=kb_id).delete(
            synchronize_session=False
        )
        row.deleted_at = now
        self.session.flush()
        self.activity.Record(
            tenant_id=row.tenant_id,
            kb_id=kb_id,
            action="kb.deleted",
            actor=actor,
            target_type="knowledge_base",
            target_id=kb_id,
        )

    def ClearKnowledgeBase(self, kb_id: str, *, actor: str = "") -> dict[str, Any]:
        row = self._get(kb_id)
        kids = [
            r.id
            for r in self.session.query(RagbaseKnowledge)
            .filter_by(knowledge_base_id=kb_id)
            .filter(RagbaseKnowledge.deleted_at.is_(None))
            .all()
        ]
        now = _utcnow()
        if kids:
            self.session.query(RagbaseChunk).filter(RagbaseChunk.knowledge_id.in_(kids)).update(
                {"deleted_at": now}, synchronize_session=False
            )
            self.session.query(RagbaseKnowledge).filter(RagbaseKnowledge.id.in_(kids)).update(
                {"deleted_at": now, "parse_status": "deleting"},
                synchronize_session=False,
            )
            self.session.query(RagbaseKnowledgeTagRelation).filter(
                RagbaseKnowledgeTagRelation.knowledge_id.in_(kids)
            ).delete(synchronize_session=False)
        self.session.flush()
        self.activity.Record(
            tenant_id=row.tenant_id,
            kb_id=kb_id,
            action="kb.cleared",
            actor=actor,
            target_type="knowledge_base",
            target_id=kb_id,
            details={"deleted_count": len(kids)},
        )
        return {"id": kb_id, "deleted_count": len(kids)}

    def DuplicateKnowledgeBase(self, kb_id: str, *, actor: str = "") -> KnowledgeBase:
        """仅复制配置，不复制内容。"""
        src = self._get(kb_id)
        dst = self.CreateKnowledgeBase(
            f"{src.name} (副本)",
            kb_type=src.type,
            description=src.description,
            creator_id=actor or src.creator_id,
            tenant_id=src.tenant_id,
            chunking_config=copy.deepcopy(src.chunking_config or {}),
            image_processing_config=copy.deepcopy(
                getattr(src, "image_processing_config", None) or {}
            ),
            indexing_strategy=copy.deepcopy(src.indexing_strategy or {}),
            embedding_model_id=src.embedding_model_id,
            summary_model_id=src.summary_model_id,
            vector_store_id=src.vector_store_id,
            faq_config=copy.deepcopy(src.faq_config or {}),
            wiki_config=copy.deepcopy(src.wiki_config or {}),
            vlm_config=copy.deepcopy(src.vlm_config or {}),
            asr_config=copy.deepcopy(src.asr_config or {}),
            auto_tag_config=copy.deepcopy(src.auto_tag_config or {}),
            profile_config=copy.deepcopy(src.profile_config or {}),
            actor=actor,
        )
        self.activity.Record(
            tenant_id=src.tenant_id,
            kb_id=dst.id,
            action="kb.duplicated",
            actor=actor,
            target_type="knowledge_base",
            target_id=dst.id,
            details={"source_id": kb_id},
        )
        return dst

    def CopyPreflight(
        self,
        source_id: str,
        *,
        target_tenant_id: int | None = None,
        reuse_vectors: bool = True,
        target_vector_store_id: str | None = None,
        target_storage_backend_id: str | None = None,
    ) -> RagbaseKnowledgeBase:
        src = self._get(source_id)
        if target_tenant_id is not None and target_tenant_id != src.tenant_id:
            raise ValueError("cross-tenant copy is not allowed")
        if reuse_vectors:
            tgt_vs = target_vector_store_id
            src_vs = src.vector_store_id
            def norm(v):
                return None if v in (None, "") else v
            if norm(tgt_vs) is not None and norm(src_vs) != norm(tgt_vs):
                raise ValueError("reuse_vectors requires the same vector store")
        if target_storage_backend_id:
            src_sb = src.storage_backend_id or "local-default"
            if src_sb != target_storage_backend_id:
                raise ValueError("cross storage backend copy is not supported")
        return src

    def CopyKnowledgeBase(
        self,
        source_id: str,
        *,
        actor: str = "",
        reuse_vectors: bool = True,
    ) -> dict[str, Any]:
        """整库复制（配置+内容）。进程内同步执行，进度可查。"""
        src = self.CopyPreflight(source_id, reuse_vectors=reuse_vectors)
        task = RagbaseAsyncTask(
            id=new_id(),
            task_type="kb.clone",
            status="running",
            progress=0,
            payload={
                "source_id": source_id,
                "reuse_vectors": reuse_vectors,
                "actor": actor,
            },
        )
        self.session.add(task)
        self.session.flush()
        self.activity.Record(
            tenant_id=src.tenant_id,
            kb_id=source_id,
            action="kb.clone_started",
            actor=actor,
            outcome="accepted",
            target_type="knowledge_base",
            target_id=source_id,
            details={"task_id": task.id},
        )
        try:
            dst = self.DuplicateKnowledgeBase(source_id, actor=actor)
            dst_row = self._get(dst.id)
            # 复制标签定义
            tag_map: dict[str, str] = {}
            for tag in (
                self.session.query(RagbaseKnowledgeTag)
                .filter_by(knowledge_base_id=source_id)
                .all()
            ):
                nid = new_id()
                self.session.add(
                    RagbaseKnowledgeTag(
                        id=nid,
                        seq_id=tag.seq_id,
                        tenant_id=tag.tenant_id,
                        knowledge_base_id=dst_row.id,
                        name=tag.name,
                        color=tag.color,
                        sort_order=tag.sort_order,
                    )
                )
                tag_map[tag.id] = nid
            self.session.flush()

            src_kns = (
                self.session.query(RagbaseKnowledge)
                .filter_by(knowledge_base_id=source_id)
                .filter(RagbaseKnowledge.deleted_at.is_(None))
                .all()
            )
            kn_map: dict[str, str] = {}
            for kn in src_kns:
                nid = new_id()
                kn_map[kn.id] = nid
                self.session.add(
                    RagbaseKnowledge(
                        id=nid,
                        tenant_id=kn.tenant_id,
                        knowledge_base_id=dst_row.id,
                        type=kn.type,
                        title=kn.title,
                        description=kn.description,
                        source=kn.source,
                        channel=kn.channel,
                        parse_status=kn.parse_status,
                        summary_status=getattr(kn, "summary_status", "none") or "none",
                        enable_status=kn.enable_status,
                        file_name=kn.file_name,
                        folder_path=kn.folder_path,
                        file_type=kn.file_type,
                        file_size=kn.file_size,
                        file_hash=getattr(kn, "file_hash", "") or "",
                        file_path=kn.file_path,
                        storage_size=getattr(kn, "storage_size", 0) or 0,
                        metadata_json=copy.deepcopy(kn.metadata_json or {}),
                        custom_metadata=copy.deepcopy(kn.custom_metadata or {}),
                        profile=copy.deepcopy(getattr(kn, "profile", None) or {}),
                        error_message=kn.error_message,
                        processed_at=kn.processed_at,
                    )
                )
            self.session.flush()

            # 标签关联
            if kn_map:
                for rel in (
                    self.session.query(RagbaseKnowledgeTagRelation)
                    .filter(RagbaseKnowledgeTagRelation.knowledge_id.in_(list(kn_map)))
                    .all()
                ):
                    if rel.tag_id in tag_map:
                        self.session.add(
                            RagbaseKnowledgeTagRelation(
                                knowledge_id=kn_map[rel.knowledge_id],
                                tag_id=tag_map[rel.tag_id],
                            )
                        )

            # 分块（reuse_vectors 时复制 embedding）
            if kn_map:
                for ch in (
                    self.session.query(RagbaseChunk)
                    .filter(RagbaseChunk.knowledge_id.in_(list(kn_map)))
                    .filter(RagbaseChunk.deleted_at.is_(None))
                    .all()
                ):
                    self.session.add(
                        RagbaseChunk(
                            id=new_id(),
                            tenant_id=ch.tenant_id,
                            knowledge_id=kn_map[ch.knowledge_id],
                            knowledge_base_id=dst_row.id,
                            content=ch.content,
                            context_header=getattr(ch, "context_header", "") or "",
                            source_content=ch.source_content,
                            content_revision=0,
                            index_status=ch.index_status,
                            chunk_index=ch.chunk_index,
                            is_enabled=ch.is_enabled,
                            start_at=ch.start_at,
                            end_at=ch.end_at,
                            chunk_type=ch.chunk_type,
                            parent_chunk_id=ch.parent_chunk_id or "",
                            metadata_json=copy.deepcopy(ch.metadata_json or {}),
                            source_locators=copy.deepcopy(ch.source_locators or []),
                            embedding=list(ch.embedding or []) if reuse_vectors else [],
                        )
                    )

            task.status = "completed"
            task.progress = 100
            task.result = {"knowledge_base_id": dst_row.id, "copied": len(kn_map)}
            task.finished_at = _utcnow()
            self.session.flush()
            self.activity.Record(
                tenant_id=src.tenant_id,
                kb_id=dst_row.id,
                action="kb.clone_completed",
                actor=actor,
                target_type="knowledge_base",
                target_id=dst_row.id,
                details={"task_id": task.id, "source_id": source_id},
            )
            return {"task_id": task.id, "knowledge_base_id": dst_row.id, "status": "completed"}
        except Exception as exc:  # noqa: BLE001
            task.status = "failed"
            task.error_message = str(exc)
            task.finished_at = _utcnow()
            self.session.flush()
            self.activity.Record(
                tenant_id=src.tenant_id,
                kb_id=source_id,
                action="kb.clone_failed",
                actor=actor,
                outcome="failed",
                target_type="knowledge_base",
                target_id=source_id,
                details={"task_id": task.id, "error": str(exc)},
            )
            raise

    def GetCloneProgress(self, task_id: str) -> dict[str, Any]:
        row = self.session.get(RagbaseAsyncTask, task_id)
        if row is None:
            raise ValueError("task not found")
        return {
            "task_id": row.id,
            "status": row.status,
            "progress": row.progress,
            "result": row.result or {},
            "error_message": row.error_message,
        }

    def ListMoveTargets(
        self, source_kb_id: str, *, mode: str = "reparse"
    ) -> list[KnowledgeBase]:
        src = self._get(source_kb_id)
        rows = (
            self.session.query(RagbaseKnowledgeBase)
            .filter(RagbaseKnowledgeBase.deleted_at.is_(None))
            .filter_by(tenant_id=src.tenant_id, is_temporary=False)
            .filter(RagbaseKnowledgeBase.id != source_kb_id)
            .all()
        )
        out = []
        for r in rows:
            if mode == "reuse_vectors" and not self.SharesStoreWith(src, r):
                continue
            if (r.storage_backend_id or "local-default") != (
                src.storage_backend_id or "local-default"
            ):
                continue
            out.append(self._to_dto(r, enrich=True))
        return out

    def SharesStoreWith(self, a: RagbaseKnowledgeBase, b: RagbaseKnowledgeBase) -> bool:
        def norm(v):
            return None if v in (None, "") else v

        return norm(a.vector_store_id) == norm(b.vector_store_id)

    def GenerateProfile(self, kb_id: str, *, actor: str = "") -> KnowledgeBase:
        row = self._get(kb_id)
        kns = (
            self.session.query(RagbaseKnowledge)
            .filter_by(knowledge_base_id=kb_id)
            .filter(RagbaseKnowledge.deleted_at.is_(None))
            .filter(RagbaseKnowledge.parse_status == "completed")
            .all()
        )
        if not kns:
            row.generated_profile = {"status": "empty", "gist": "", "topics": [], "questions": []}
        else:
            types: dict[str, int] = {}
            titles = []
            for kn in kns:
                types[kn.file_type or kn.type] = types.get(kn.file_type or kn.type, 0) + 1
                titles.append(kn.title or kn.file_name)
            gist = f"共 {len(kns)} 篇文档，类型分布：{', '.join(f'{k}:{v}' for k, v in types.items())}"
            row.generated_profile = {
                "status": "ready",
                "gist": gist,
                "topics": list(types.keys())[:10],
                "questions": [f"关于{t}有哪些要点？" for t in titles[:5]],
                "document_count": len(kns),
            }
        row.updated_at = _utcnow()
        self.session.flush()
        return self._to_dto(row, enrich=True)

    def HousekeepStalled(
        self, *, stall_minutes: int = 20, mark_failed: bool = True
    ) -> dict[str, Any]:
        """对齐后台巡检：长时间无进展的处理中文档标为 stalled / failed。"""
        from datetime import timedelta

        cutoff = _utcnow() - timedelta(minutes=stall_minutes)
        q = (
            self.session.query(RagbaseKnowledge)
            .filter(RagbaseKnowledge.deleted_at.is_(None))
            .filter(
                RagbaseKnowledge.parse_status.in_(
                    ["pending", "processing", "finalizing", "deleting"]
                )
            )
            .filter(RagbaseKnowledge.updated_at < cutoff)
        )
        rows = q.all()
        marked = 0
        for row in rows:
            meta = dict(row.metadata_json or {})
            meta["stall_state"] = "stalled"
            row.metadata_json = meta
            if mark_failed:
                row.parse_status = "failed"
                row.error_message = "TASK_STALLED"
            row.updated_at = _utcnow()
            marked += 1
        self.session.flush()
        return {"marked": marked}

    def _get(self, kb_id: str) -> RagbaseKnowledgeBase:
        row = (
            self.session.query(RagbaseKnowledgeBase)
            .filter_by(id=kb_id)
            .filter(RagbaseKnowledgeBase.deleted_at.is_(None))
            .one_or_none()
        )
        if row is None:
            raise ValueError("knowledge base not found")
        return row

    def _to_dto(self, row: RagbaseKnowledgeBase, *, enrich: bool = False) -> KnowledgeBase:
        from ragbase.graph.kb_flags import sync_legacy_graph_flags

        indexing = getattr(row, "indexing_strategy", None) or dict(_DEFAULT_INDEXING)
        extract = getattr(row, "extract_config", None) or {}
        indexing, extract = sync_legacy_graph_flags(indexing, extract)
        # 读路径把 legacy 同步写回，避免前端仍看到 graph_enabled=false
        if indexing != (row.indexing_strategy or {}):
            row.indexing_strategy = indexing
        dto = KnowledgeBase(
            id=row.id,
            name=row.name,
            type=row.type,
            description=row.description,
            tenant_id=row.tenant_id,
            creator_id=row.creator_id,
            chunking_config=row.chunking_config or {},
            image_processing_config=getattr(row, "image_processing_config", None) or {},
            indexing_strategy=indexing,
            vlm_config=getattr(row, "vlm_config", None) or {},
            asr_config=getattr(row, "asr_config", None) or {},
            question_generation_config=getattr(row, "question_generation_config", None)
            or {},
            extract_config=extract,
            faq_config=getattr(row, "faq_config", None) or {},
            wiki_config=getattr(row, "wiki_config", None) or {},
            auto_tag_config=getattr(row, "auto_tag_config", None) or {},
            profile_config=getattr(row, "profile_config", None) or {},
            generated_profile=getattr(row, "generated_profile", None) or {},
            summary_model_id=getattr(row, "summary_model_id", None) or "local-summary",
            embedding_model_id=getattr(row, "embedding_model_id", None)
            or "local-embedding",
            vlm_model_id=getattr(row, "vlm_model_id", None) or "",
            vector_store_id=getattr(row, "vector_store_id", None),
            storage_backend_id=getattr(row, "storage_backend_id", None)
            or "local-default",
            storage_provider_config=getattr(row, "storage_provider_config", None)
            or {"provider": "local"},
            is_temporary=row.is_temporary,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )
        if enrich:
            dto.knowledge_count = (
                self.session.query(RagbaseKnowledge)
                .filter_by(knowledge_base_id=row.id)
                .filter(RagbaseKnowledge.deleted_at.is_(None))
                .filter(RagbaseKnowledge.parse_status != "deleting")
                .count()
            )
            dto.chunk_count = (
                self.session.query(RagbaseChunk)
                .filter_by(knowledge_base_id=row.id)
                .filter(RagbaseChunk.deleted_at.is_(None))
                .count()
            )
            dto.processing_count = (
                self.session.query(RagbaseKnowledge)
                .filter_by(knowledge_base_id=row.id)
                .filter(RagbaseKnowledge.deleted_at.is_(None))
                .filter(
                    RagbaseKnowledge.parse_status.in_(
                        ["pending", "processing", "finalizing"]
                    )
                )
                .count()
            )
        return dto

    def ReadChunkImage(self, result: dict[str, Any] | None) -> bytes:
        """对照 KnowledgeBaseService.ReadChunkImage：读检索结果首图字节。"""
        import base64
        import json
        import os

        from ragbase.storageurl.local_file import LocalFileService, LocalStorageBaseDir
        from ragbase.storageurl.paths import is_stored_image_url

        if not result:
            raise ValueError("no search result")
        try:
            infos = json.loads(result.get("image_info") or "[]")
        except Exception as exc:
            raise ValueError(f"chunk {result.get('id')} carries no image") from exc
        if not isinstance(infos, list) or not infos:
            raise ValueError(f"chunk {result.get('id')} carries no image")
        first = infos[0] if isinstance(infos[0], dict) else {}
        image_url = str(first.get("url") or first.get("original_url") or "").strip()
        if not image_url:
            raise ValueError(f"chunk {result.get('id')} carries no image URL")

        max_bytes = 32 << 20
        if image_url.startswith("data:"):
            try:
                header, b64 = image_url.split(",", 1)
            except ValueError as exc:
                raise ValueError(f"invalid data uri for chunk {result.get('id')}") from exc
            if ";base64" not in header:
                raise ValueError(f"unsupported data uri for chunk {result.get('id')}")
            data = base64.b64decode(b64)
            if len(data) > max_bytes:
                raise ValueError(f"image larger than {max_bytes} bytes")
            return data

        # 对照 isStoredImageURL：resource:// / provider:// 走 FileService，不走 HTTP 下载
        if is_stored_image_url(image_url):
            file_svc = self._resolve_image_file_service(image_url)
            if file_svc is None:
                raise ValueError(f"no file service available for {image_url}")
            get_file = getattr(file_svc, "GetFile", None)
            if get_file is None:
                raise ValueError(f"no file service available for {image_url}")
            data = get_file(image_url)
            if len(data) > max_bytes:
                raise ValueError(f"image {image_url} is larger than {max_bytes} bytes")
            return data

        # 非存储引用的 http(s)：本仓暂不拉（避免绕开 SSRF）；官方走 DownloadBytes
        if "://" in image_url:
            raise ValueError(f"stored/remote image URL not resolved: {image_url}")

        # 裸相对/绝对路径：默认本地仓
        base = (os.getenv("LOCAL_STORAGE_BASE_DIR") or "").strip() or LocalStorageBaseDir()
        external = (os.getenv("APP_EXTERNAL_URL") or "").strip()
        data = LocalFileService(base, external).GetFile(image_url)
        if len(data) > max_bytes:
            raise ValueError(f"image {image_url} is larger than {max_bytes} bytes")
        return data

    def _resolve_image_file_service(self, image_url: str) -> Any:
        """对照 knowledgeImageReader.fileService（简化：无租户/资源目录时走默认仓）。"""
        import os

        from ragbase.storageurl.local_file import LocalFileService, LocalStorageBaseDir
        from ragbase.storageurl.paths import ParseProviderScheme, ParseStorageBackendPath

        if self.file_svc is not None and self.storage_resolver is None:
            return self.file_svc

        backend_id, _, _ = ParseStorageBackendPath(image_url)
        provider = ParseProviderScheme(image_url)
        if self.storage_resolver is not None and provider:
            base_dir = (os.getenv("LOCAL_STORAGE_BASE_DIR") or "").strip() or LocalStorageBaseDir()
            tenant = type("T", (), {"ID": 0})()
            try:
                svc, _ = self.storage_resolver.ResolveFileService(
                    tenant, backend_id, provider, base_dir
                )
                if svc is not None:
                    return svc
            except Exception:
                pass
            if self.file_svc is not None:
                return self.file_svc

        if self.file_svc is not None:
            return self.file_svc

        if provider == "local" or not provider:
            base = (os.getenv("LOCAL_STORAGE_BASE_DIR") or "").strip() or LocalStorageBaseDir()
            external = (os.getenv("APP_EXTERNAL_URL") or "").strip()
            return LocalFileService(base, external)
        return None
