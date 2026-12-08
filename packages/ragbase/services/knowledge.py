from __future__ import annotations

import base64
import concurrent.futures
import hashlib
import io
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import or_
from sqlalchemy.orm import Session

from common.adapters import FileStore, LocalFileStore
from common.models import _utcnow
from ragbase.docreader.app_env import APP_ENV
from ragbase.docreader import config as docreader_config
from ragbase.docreader.engine_rules import resolve_parser_engine
from ragbase.docreader.parser import Parser
from ragbase.services.kb_activity import KBActivityService
from ragbase.services.quota import add_usage, ensure_quota, release_usage
from ragbase.chunker import (
    DeriveParentChildConfigs,
    NormalizeLineEndings,
    Split,
    SplitParentChild,
    build_splitter_config_from_chunking,
)
from ragbase.services.tag import TagService
from ragbase.services.model_embed import embed_text_for_kb
from ragbase.services.util import new_id
from ragbase.store.db import (
    RagbaseAsyncTask,
    RagbaseChunk,
    RagbaseKnowledge,
    RagbaseKnowledgeBase,
    RagbaseKnowledgeSpan,
)
from ragbase.types.folder import (
    FOLDER_SCOPE_EXACT,
    FOLDER_SCOPE_SUBTREE,
    knowledge_folder_name,
    normalize_knowledge_folder_path,
    rewrite_folder_prefix,
    split_knowledge_relative_path,
)
from ragbase.types.models import Knowledge, KnowledgeListFilter, ParseStatus

# 与前端 knowledge-processing-timeline 的 STAGES 对齐
OFFICIAL_PROCESS_STAGES = (
    "docreader",
    "chunking",
    "embedding",
    "multimodal",
    "postprocess",
)
STAGE_NAME_ALIASES = {
    "parse": "docreader",
    "chunk_index": "chunking",
}


def _official_stage_name(stage: str) -> str:
    return STAGE_NAME_ALIASES.get(stage, stage)


class KnowledgeService:
    """对齐 Ragbase Knowledge 服务：上传、解析、列表、重解析、文件夹、移动。"""

    def __init__(self, session: Session, file_store: FileStore | None = None):
        self.session = session
        self.file_store = file_store or LocalFileStore(Path("data/ragbase_files"))
        self.parser = Parser()
        self.tags = TagService(session)
        self.activity = KBActivityService(session)

    def CreateKnowledgeFromFile(
        self,
        knowledge_base_id: str,
        file_name: str,
        content: bytes,
        *,
        folder_path: str = "",
        channel: str = "web",
        title: str | None = None,
        parser_engine: str = "",
        creator_id: str = "",
        tag_ids: list[str] | None = None,
        process_config: dict | None = None,
    ) -> Knowledge:
        kb = self.session.get(RagbaseKnowledgeBase, knowledge_base_id)
        if kb is None or kb.deleted_at is not None:
            raise ValueError("knowledge base not found")
        ensure_quota(self.session, kb.tenant_id, len(content))
        # 上游 CONFIG.grpc_max_file_size_mb 实际存的是字节；运行时读模块属性以便测试可替换
        max_bytes = docreader_config.CONFIG.grpc_max_file_size_mb
        if max_bytes > 0 and len(content) > max_bytes:
            raise ValueError(
                f"file exceeds max size {max_bytes // (1024 * 1024)}MB"
            )
        # 上传相对路径可拆成文件夹 + 文件名
        derived_folder, base_name = split_knowledge_relative_path(file_name)
        file_name = base_name or file_name
        folder_path = normalize_knowledge_folder_path(folder_path or derived_folder)
        ext = Path(file_name).suffix.lstrip(".").lower() or "txt"
        kid = new_id()
        storage = self.file_store.save(f"{knowledge_base_id}/{kid}_{file_name}", content)
        file_hash = hashlib.sha256(content).hexdigest()
        row = RagbaseKnowledge(
            id=kid,
            knowledge_base_id=knowledge_base_id,
            tenant_id=kb.tenant_id,
            type="file",
            title=title or Path(file_name).stem,
            file_name=file_name,
            file_type=ext,
            file_size=len(content),
            file_hash=file_hash,
            storage_size=len(content),
            file_path=storage,
            folder_path=folder_path or "",
            channel=channel,
            parse_status=ParseStatus.PENDING,
            summary_status="none",
            enable_status="enabled",
            source=channel or "web",
            metadata_json={
                **({"creator_id": creator_id} if creator_id else {}),
                **(
                    {"KnowledgeProcessOverrides": process_config}
                    if process_config
                    else {}
                ),
                **({"parser_engine": parser_engine} if parser_engine else {}),
            },
        )
        self.session.add(row)
        self.session.flush()
        add_usage(kb.tenant_id, len(content))
        if tag_ids:
            self.tags.ReplaceKnowledgeTags(kid, list(tag_ids))
        self.activity.Record(
            tenant_id=kb.tenant_id,
            kb_id=knowledge_base_id,
            action="knowledge.created",
            actor=creator_id,
            target_type="knowledge",
            target_id=kid,
            details={"title": row.title, "file_name": file_name, "channel": channel},
        )
        return self._to_dto(row, with_tags=True)

    def CreateKnowledgeFromURL(
        self,
        knowledge_base_id: str,
        url: str,
        *,
        title: str | None = None,
        channel: str = "url",
        creator_id: str = "",
    ) -> Knowledge:
        """抓取 URL 正文后按 markdown 入库并解析。"""
        _ = creator_id
        doc = self.parser.parse_url(url, title=title or "")
        name = (title or doc.metadata.get("title") or "web").strip() or "web"
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in name)[:80]
        content = (doc.content or "").encode("utf-8")
        kn = self.CreateKnowledgeFromFile(
            knowledge_base_id,
            f"{safe}.md",
            content,
            channel=channel,
            title=name,
        )
        # 把抓取到的图片一并写入元数据，ProcessKnowledge 会再解析正文
        if doc.images:
            row = self._get(kn.id)
            meta = dict(row.metadata_json or {})
            meta["url"] = url
            meta["fetched_images"] = list(doc.images.keys())
            row.metadata_json = meta
            self.session.flush()
            # 落盘图片到知识目录
            self._persist_images(row, doc.images)
        return self.ProcessKnowledge(kn.id)

    def CreateManualKnowledge(
        self, knowledge_base_id: str, title: str, content: str, *, creator_id: str = ""
    ) -> Knowledge:
        data = content.encode("utf-8")
        kn = self.CreateKnowledgeFromFile(
            knowledge_base_id,
            f"{title or 'manual'}.md",
            data,
            channel="manual",
            title=title,
            creator_id=creator_id,
        )
        self.ProcessKnowledge(kn.id, parser_engine="")
        return self.GetKnowledge(kn.id)

    def CreateKnowledgeFromPassage(
        self,
        knowledge_base_id: str,
        passages: list[str],
        *,
        channel: str = "",
        creator_id: str = "",
    ) -> Knowledge:
        """把段落列表写成一个 txt 文件入库（异步语义：只落库+解析调用，不等额外索引轮询）。"""
        # 空段落保留占位，和 Go 侧按 pid 对齐的稀疏数组一致
        parts = [p if p is not None else "" for p in passages]
        body = "\n\n".join(parts)
        data = body.encode("utf-8")
        kn = self.CreateKnowledgeFromFile(
            knowledge_base_id,
            "evaluation_passages.txt",
            data,
            channel=channel or "passage",
            title="evaluation_passages",
            creator_id=creator_id,
        )
        self.ProcessKnowledge(kn.id, parser_engine="")
        return self.GetKnowledge(kn.id)

    def CreateKnowledgeFromPassageSync(
        self,
        knowledge_base_id: str,
        passages: list[str],
        *,
        channel: str = "",
        creator_id: str = "",
    ) -> Knowledge:
        """同步灌入段落：创建后等到 parse_status=completed，失败则抛错。"""
        kn = self.CreateKnowledgeFromPassage(
            knowledge_base_id,
            passages,
            channel=channel,
            creator_id=creator_id,
        )
        kn = self.GetKnowledge(kn.id)
        if kn.parse_status == ParseStatus.FAILED:
            raise RuntimeError(kn.error_message or "passage processing failed")
        if kn.parse_status != ParseStatus.COMPLETED:
            raise RuntimeError(
                f"passage processing not ready: status={kn.parse_status}"
            )
        return kn

    def GetKnowledge(self, knowledge_id: str) -> Knowledge:
        return self._to_dto(self._get(knowledge_id), with_tags=True)

    def ListKnowledge(
        self,
        knowledge_base_id: str,
        *,
        folder_path: str | None = None,
        folder_recursive: bool = False,
        flt: KnowledgeListFilter | None = None,
    ) -> tuple[list[Knowledge], int]:
        flt = flt or KnowledgeListFilter(folder_path=folder_path, folder_recursive=folder_recursive)
        if folder_path is not None and flt.folder_path is None:
            flt.folder_path = folder_path
            flt.folder_recursive = folder_recursive
        q = (
            self.session.query(RagbaseKnowledge)
            .filter_by(knowledge_base_id=knowledge_base_id)
            .filter(RagbaseKnowledge.deleted_at.is_(None))
            .filter(RagbaseKnowledge.parse_status != ParseStatus.DELETING)
        )
        # folder_path 是否传入决定列表模式
        if flt.folder_path is not None:
            path = normalize_knowledge_folder_path(flt.folder_path)
            if flt.folder_recursive:
                if path:
                    q = q.filter(
                        or_(
                            RagbaseKnowledge.folder_path == path,
                            RagbaseKnowledge.folder_path.like(path + "/%"),
                        )
                    )
                # 根目录 + recursive = 全库，不加过滤
            else:
                q = q.filter_by(folder_path=path)
        if flt.keyword:
            like = f"%{flt.keyword}%"
            q = q.filter(
                or_(RagbaseKnowledge.title.like(like), RagbaseKnowledge.file_name.like(like))
            )
        if flt.file_type:
            q = q.filter_by(file_type=flt.file_type)
        if flt.parse_status:
            q = q.filter_by(parse_status=flt.parse_status)
        if flt.source:
            q = q.filter(
                or_(RagbaseKnowledge.source == flt.source, RagbaseKnowledge.channel == flt.source)
            )
        if flt.tag_ids:
            kids = self.tags.KnowledgeIDsByTagIDs(flt.tag_ids)
            if not kids:
                return [], 0
            q = q.filter(RagbaseKnowledge.id.in_(kids))
        if flt.start_time:
            q = q.filter(RagbaseKnowledge.updated_at >= _parse_time(flt.start_time))
        if flt.end_time:
            q = q.filter(RagbaseKnowledge.updated_at <= _parse_time(flt.end_time))

        sort_col = {
            "updated_at": RagbaseKnowledge.updated_at,
            "created_at": RagbaseKnowledge.created_at,
            "file_name": RagbaseKnowledge.file_name,
        }.get(flt.sort_by or "created_at", RagbaseKnowledge.created_at)
        if (flt.sort_order or "desc").lower() == "asc":
            q = q.order_by(sort_col.asc())
        else:
            q = q.order_by(sort_col.desc())

        total = q.count()
        page = max(1, int(flt.page or 1))
        size = max(1, min(int(flt.page_size or 20), 200))
        rows = q.offset((page - 1) * size).limit(size).all()
        tag_map = self.tags.TagsForKnowledges([r.id for r in rows])
        return [self._to_dto(r, tags=tag_map.get(r.id, [])) for r in rows], total

    def ListKnowledgeFolders(self, knowledge_base_id: str) -> list[dict]:
        rows = (
            self.session.query(RagbaseKnowledge.folder_path)
            .filter_by(knowledge_base_id=knowledge_base_id)
            .filter(RagbaseKnowledge.deleted_at.is_(None))
            .distinct()
            .all()
        )
        folders = sorted({normalize_knowledge_folder_path(r[0] or "") for r in rows})
        # 补齐祖先路径，方便左侧树渲染
        expanded: set[str] = set()
        for p in folders:
            if not p:
                continue
            parts = p.split("/")
            for i in range(len(parts)):
                expanded.add("/".join(parts[: i + 1]))
        out = [{"path": "", "name": "/"}]
        for p in sorted(expanded):
            out.append({"path": p, "name": knowledge_folder_name(p) or p})
        return out

    def RenameOrMoveFolder(
        self, knowledge_base_id: str, frm: str, to: str
    ) -> dict[str, Any]:
        frm = normalize_knowledge_folder_path(frm)
        to = normalize_knowledge_folder_path(to)
        if frm == to:
            return {"from": frm, "to": to, "updated": 0}
        # 禁止移到自己的子目录
        if frm and to.startswith(frm + "/"):
            raise ValueError("cannot move folder into its descendant")
        q = (
            self.session.query(RagbaseKnowledge)
            .filter_by(knowledge_base_id=knowledge_base_id)
            .filter(RagbaseKnowledge.deleted_at.is_(None))
        )
        if frm:
            q = q.filter(
                or_(
                    RagbaseKnowledge.folder_path == frm,
                    RagbaseKnowledge.folder_path.like(frm + "/%"),
                )
            )
        rows = q.all()
        updated = 0
        for row in rows:
            new_path = rewrite_folder_prefix(row.folder_path or "", frm, to)
            if new_path != (row.folder_path or ""):
                row.folder_path = new_path
                row.updated_at = _utcnow()
                updated += 1
        self.session.flush()
        return {"from": frm, "to": to, "updated": updated}

    def AssignFolder(
        self, knowledge_ids: list[str], folder_path: str
    ) -> list[Knowledge]:
        path = normalize_knowledge_folder_path(folder_path)
        out = []
        for kid in knowledge_ids:
            row = self._get(kid)
            row.folder_path = path
            row.updated_at = _utcnow()
            out.append(self._to_dto(row))
        self.session.flush()
        return out

    def UpdateKnowledge(
        self,
        knowledge_id: str,
        *,
        description: str | None = None,
        custom_metadata: dict | None = None,
        enable_status: str | None = None,
        title: str | None = None,
        actor: str = "",
    ) -> Knowledge:
        row = self._get(knowledge_id)
        if description is not None:
            row.description = description
            row.summary_status = "completed"
        if custom_metadata is not None:
            row.custom_metadata = _validate_custom_metadata(custom_metadata)
            row.summary_status = "pending"
        if enable_status is not None:
            row.enable_status = enable_status
        if title is not None:
            row.title = title
        row.updated_at = _utcnow()
        self.session.flush()
        self.activity.Record(
            tenant_id=row.tenant_id,
            kb_id=row.knowledge_base_id,
            action="knowledge.updated",
            actor=actor,
            target_type="knowledge",
            target_id=row.id,
        )
        return self._to_dto(row, with_tags=True)

    def DeleteKnowledge(self, knowledge_id: str, *, actor: str = "") -> None:
        row = self._get(knowledge_id)
        nbytes = int(getattr(row, "storage_size", 0) or row.file_size or 0)
        # 先清检索引擎，再软删业务行
        try:
            from ragbase.retrieve.indexing import delete_index_for_knowledge

            kb = self.session.get(RagbaseKnowledgeBase, row.knowledge_base_id)
            delete_index_for_knowledge(self.session, knowledge_id, kb=kb)
        except Exception:  # noqa: BLE001
            pass
        try:
            from ragbase.graph.repository import get_graph_repository
            from ragbase.graph.types import NameSpace

            get_graph_repository().DelGraph(
                [
                    NameSpace(
                        knowledge_base=row.knowledge_base_id,
                        knowledge=knowledge_id,
                    )
                ]
            )
        except Exception:  # noqa: BLE001
            pass
        try:
            from ragbase.wiki.ingest import clear_wiki_for_knowledge

            clear_wiki_for_knowledge(self.session, row.knowledge_base_id, knowledge_id)
        except Exception:  # noqa: BLE001
            pass
        row.deleted_at = _utcnow()
        row.parse_status = ParseStatus.DELETING
        self.session.query(RagbaseChunk).filter_by(knowledge_id=knowledge_id).update(
            {"deleted_at": _utcnow()}
        )
        self.session.query(RagbaseKnowledgeSpan).filter_by(knowledge_id=knowledge_id).delete(
            synchronize_session=False
        )
        from ragbase.store.db import RagbaseKnowledgeTagRelation

        self.session.query(RagbaseKnowledgeTagRelation).filter_by(
            knowledge_id=knowledge_id
        ).delete(synchronize_session=False)
        self.session.flush()
        release_usage(row.tenant_id, nbytes)
        self.activity.Record(
            tenant_id=row.tenant_id,
            kb_id=row.knowledge_base_id,
            action="knowledge.deleted",
            actor=actor,
            target_type="knowledge",
            target_id=knowledge_id,
            details={"title": row.title},
        )

    def BatchDeleteKnowledge(
        self, kb_id: str, ids: list[str], *, actor: str = ""
    ) -> dict[str, Any]:
        deleted = 0
        for kid in ids:
            row = (
                self.session.query(RagbaseKnowledge)
                .filter_by(id=kid, knowledge_base_id=kb_id)
                .filter(RagbaseKnowledge.deleted_at.is_(None))
                .one_or_none()
            )
            if row is None:
                continue
            self.DeleteKnowledge(kid, actor=actor)
            deleted += 1
        return {"deleted": deleted}

    def ProcessKnowledge(
        self,
        knowledge_id: str,
        *,
        parser_engine: str = "",
        engine_overrides: dict | None = None,
    ) -> Knowledge:
        row = self._get(knowledge_id)
        if row.parse_status == ParseStatus.CANCELLED:
            return self._to_dto(row)
        row.parse_status = ParseStatus.PROCESSING
        row.error_message = ""
        attempt_id = new_id()
        self.session.flush()
        current_stage = "docreader"
        self._start_span(row, attempt_id, current_stage)
        try:
            raw = Path(row.file_path).read_bytes()
            kb = self.session.get(RagbaseKnowledgeBase, row.knowledge_base_id)
            cfg = dict((kb.chunking_config if kb and kb.chunking_config else {}) or {})
            # 图片管线配置在知识库顶层；兼容嵌在 chunking_config 里的写法
            img_cfg = getattr(kb, "image_processing_config", None) if kb else None
            if img_cfg:
                cfg["image_processing_config"] = img_cfg
            elif "image_processing_config" not in cfg:
                cfg["image_processing_config"] = {}
            # 单次上传覆盖：KnowledgeProcessOverrides > KB 配置
            proc = (row.metadata_json or {}).get("KnowledgeProcessOverrides") or {}
            if isinstance(proc, dict) and proc:
                for key in (
                    "chunk_size",
                    "chunk_overlap",
                    "separators",
                    "strategy",
                    "token_limit",
                    "languages",
                    "enable_parent_child",
                    "parent_chunk_size",
                    "child_chunk_size",
                    "parser_engine_rules",
                    "image_pipeline",
                    "image_pipeline_params",
                    "image_attrs_enabled",
                    "image_actions",
                ):
                    if key in proc and proc[key] is not None:
                        if key.startswith("image_"):
                            img = dict(cfg.get("image_processing_config") or {})
                            img[key] = proc[key]
                            cfg["image_processing_config"] = img
                        else:
                            cfg[key] = proc[key]
                if proc.get("parser_engine"):
                    parser_engine = parser_engine or str(proc["parser_engine"])
            from ragbase.docparser.tenant_config import get_parser_engine_config

            pec = get_parser_engine_config()
            if pec:
                cfg["parser_engine_config"] = {**pec, **(cfg.get("parser_engine_config") or {})}
            engine, rule_overrides = resolve_parser_engine(
                row.file_type, cfg, request_engine=parser_engine
            )
            overrides = {**rule_overrides, **(engine_overrides or {})}
            from ragbase.docparser.router import parse_with_engines

            # 解析调用超时取「单次 docreader 超时」与「整篇处理超时」的较小值
            parse_timeout = min(
                APP_ENV.docreader_call_timeout_sec,
                APP_ENV.document_process_timeout_sec,
            )
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                fut = pool.submit(
                    parse_with_engines,
                    self.parser,
                    file_name=row.file_name,
                    file_type=row.file_type,
                    content=raw,
                    parser_engine=engine,
                    engine_overrides=overrides,
                    kb_config=cfg,
                )
                doc = fut.result(timeout=parse_timeout)
            self._end_span(row, attempt_id, current_stage, "success")

            # 多模态：图片落盘与 OCR/Caption（时间线阶段名与前端一致）
            current_stage = "multimodal"
            self._start_span(row, attempt_id, current_stage)
            from ragbase.sourceloc import attach_structure_blocks

            if not (doc.source_blocks or []):
                doc.source_blocks = attach_structure_blocks(
                    row.file_type, raw, doc.content or "", doc.source_blocks
                )

            from ragbase.docparser.image_resolver import (
                HasUnresolvedInlineImagePayload,
                ImageResolver,
            )

            def _save_img(data: bytes, filename: str) -> str:
                path = self.file_store.save(
                    f"{row.knowledge_base_id}/{row.id}/images/{filename}",
                    data,
                )
                return path

            def _delete_img(url: str) -> None:
                p = Path(url)
                if p.is_file():
                    p.unlink()

            resolver = ImageResolver(save_bytes=_save_img, delete_bytes=_delete_img)
            md, stored = resolver.resolve_and_store(
                doc.content or "",
                image_b64=doc.images or {},
            )
            md, remote_stored = resolver.resolve_remote_images(md)
            if HasUnresolvedInlineImagePayload(md):
                raise RuntimeError("unresolved inline image payload remains after resolve")
            doc.content = md
            images = dict(doc.images or {})
            for img in stored + remote_stored:
                if img.data is not None:
                    images[img.serving_url] = base64.b64encode(img.data).decode("ascii")
            doc.images = images

            saved_images = self._persist_images(row, doc.images or {})
            from ragbase.docparser.image_pipeline import run_image_pipeline

            parsed_markdown = doc.content or ""
            doc = run_image_pipeline(doc, kb_config=cfg, saved_images=saved_images)
            if doc.source_blocks and (doc.content or "") != parsed_markdown:
                from ragbase.sourceloc import remap_blocks

                doc.source_blocks = remap_blocks(
                    list(doc.source_blocks), parsed_markdown, doc.content or ""
                )
            self._end_span(row, attempt_id, current_stage, "success")

            current_stage = "chunking"
            self._start_span(row, attempt_id, current_stage)
            old = list(
                self.session.query(RagbaseChunk)
                .filter_by(knowledge_id=row.id)
                .filter(RagbaseChunk.deleted_at.is_(None))
                .all()
            )
            for c in old:
                c.deleted_at = _utcnow()

            text = NormalizeLineEndings(doc.content or "")
            from ragbase.docparser.html_table_normalizer import normalize_html_tables

            text = normalize_html_tables(text)
            splitter_cfg = build_splitter_config_from_chunking(cfg)
            enable_pc = bool(cfg.get("enable_parent_child"))
            from ragbase.sourceloc import new_index

            source_index = new_index(text, list(doc.source_blocks or []))
            embed_chunk_ids: list[str] = []

            if enable_pc:
                parent_cfg, child_cfg = DeriveParentChildConfigs(
                    splitter_cfg,
                    int(cfg.get("parent_chunk_size") or 0),
                    int(cfg.get("child_chunk_size") or 0),
                )
                pc = SplitParentChild(text, parent_cfg, child_cfg)
                parent_rows: list[RagbaseChunk] = []
                prev_parent_id = ""
                for i, parent in enumerate(pc.parents):
                    pid = new_id()
                    locs = (
                        source_index.locators(parent.start, parent.end)
                        if source_index
                        else []
                    )
                    prow = RagbaseChunk(
                        id=pid,
                        tenant_id=row.tenant_id,
                        knowledge_id=row.id,
                        knowledge_base_id=row.knowledge_base_id,
                        content=parent.content,
                        context_header=parent.context_header or "",
                        source_content=parent.content,
                        chunk_index=parent.seq if parent.seq else i,
                        start_at=parent.start,
                        end_at=parent.end,
                        pre_chunk_id=prev_parent_id,
                        chunk_type="parent_text",
                        embedding=[],
                        index_status="ready",
                        source_locators=locs,
                        metadata_json={"source_locators": locs},
                    )
                    self.session.add(prow)
                    if prev_parent_id:
                        prevp = self.session.get(RagbaseChunk, prev_parent_id)
                        if prevp:
                            prevp.next_chunk_id = pid
                    prev_parent_id = pid
                    parent_rows.append(prow)

                for child in pc.children:
                    cid = new_id()
                    parent_id = ""
                    if child.parent_index >= 0 and child.parent_index < len(parent_rows):
                        parent_id = parent_rows[child.parent_index].id
                    locs = (
                        source_index.locators(child.start, child.end)
                        if source_index
                        else []
                    )
                    ch = RagbaseChunk(
                        id=cid,
                        tenant_id=row.tenant_id,
                        knowledge_id=row.id,
                        knowledge_base_id=row.knowledge_base_id,
                        content=child.content,
                        context_header=child.context_header or "",
                        source_content=child.content,
                        chunk_index=child.seq,
                        start_at=child.start,
                        end_at=child.end,
                        chunk_type="text",
                        parent_chunk_id=parent_id,
                        embedding=[],
                        index_status="pending",
                        source_locators=locs,
                        metadata_json={"source_locators": locs},
                    )
                    self.session.add(ch)
                    embed_chunk_ids.append(cid)
            else:
                pieces = Split(text, splitter_cfg)
                prev_id = ""
                for i, piece in enumerate(pieces):
                    cid = new_id()
                    locs = (
                        source_index.locators(piece.start, piece.end)
                        if source_index
                        else []
                    )
                    ch = RagbaseChunk(
                        id=cid,
                        tenant_id=row.tenant_id,
                        knowledge_id=row.id,
                        knowledge_base_id=row.knowledge_base_id,
                        content=piece.content,
                        context_header=piece.context_header or "",
                        source_content=piece.content,
                        chunk_index=piece.seq if piece.seq is not None else i,
                        start_at=piece.start,
                        end_at=piece.end,
                        pre_chunk_id=prev_id,
                        chunk_type="text",
                        embedding=[],
                        index_status="pending",
                        source_locators=locs,
                        metadata_json={"source_locators": locs},
                    )
                    self.session.add(ch)
                    embed_chunk_ids.append(cid)
                    if prev_id:
                        prev = self.session.get(RagbaseChunk, prev_id)
                        if prev:
                            prev.next_chunk_id = cid
                    prev_id = cid
            self.session.flush()
            self._end_span(row, attempt_id, current_stage, "success")

            current_stage = "embedding"
            self._start_span(row, attempt_id, current_stage)
            for cid in embed_chunk_ids:
                ch = self.session.get(RagbaseChunk, cid)
                if ch is None:
                    continue
                body = (ch.content or "").strip()
                header = (ch.context_header or "").strip()
                embed_text = f"{header}\n\n{body}" if header else body
                ch.embedding = embed_text_for_kb(self.session, kb, embed_text)
                ch.index_status = "ready"
            row.parse_status = ParseStatus.FINALIZING
            self.session.flush()
            try:
                from ragbase.retrieve.indexing import sync_index_for_knowledge

                sync_index_for_knowledge(self.session, row.id, kb=kb)
            except Exception:  # noqa: BLE001
                pass
            self._end_span(row, attempt_id, current_stage, "success")

            row.parse_status = ParseStatus.COMPLETED
            row.processed_at = _utcnow()
            row.updated_at = _utcnow()
            row.summary_status = row.summary_status or "pending"
            meta = dict(row.metadata_json or {})
            meta["image_count"] = len(doc.images or {})
            meta["parse_engine"] = engine or "builtin"
            meta["parse_metadata"] = doc.metadata or {}
            meta.pop("stall_state", None)
            if saved_images:
                meta["image_files"] = saved_images
            row.metadata_json = meta

            current_stage = "postprocess"
            self._start_span(row, attempt_id, current_stage)
            try:
                self._maybe_extract_graph(row, kb)
            except Exception as graph_exc:  # noqa: BLE001
                meta = dict(row.metadata_json or {})
                meta["graph_extract_error"] = str(graph_exc)
                row.metadata_json = meta
            try:
                self._maybe_wiki_ingest(row, kb)
            except Exception as wiki_exc:  # noqa: BLE001
                meta = dict(row.metadata_json or {})
                meta["wiki_ingest_error"] = str(wiki_exc)
                row.metadata_json = meta
            try:
                self._maybe_auto_tag(row, kb)
            except Exception:  # noqa: BLE001
                pass
            self._end_span(row, attempt_id, current_stage, "success")
        except concurrent.futures.TimeoutError:
            row.parse_status = ParseStatus.FAILED
            row.error_message = "docreader call timeout"
            row.updated_at = _utcnow()
            self._end_span(row, attempt_id, current_stage, "failed", "docreader call timeout")
        except Exception as exc:  # noqa: BLE001
            row.parse_status = ParseStatus.FAILED
            row.error_message = str(exc)
            row.updated_at = _utcnow()
            self._end_span(row, attempt_id, current_stage, "failed", str(exc))
        self.session.flush()
        return self._to_dto(row)

    def _persist_images(self, row: RagbaseKnowledge, images: dict[str, str]) -> dict[str, str]:
        """把 base64 图片写到本地存储，返回 name→path。"""
        saved: dict[str, str] = {}
        for name, b64 in (images or {}).items():
            if not b64:
                continue
            try:
                raw = base64.b64decode(b64)
            except Exception:
                continue
            safe = name.replace("..", "_").replace("\\", "/")
            path = self.file_store.save(
                f"{row.knowledge_base_id}/{row.id}/images/{Path(safe).name}",
                raw,
            )
            saved[name] = path
        return saved

    def ReparseKnowledge(self, knowledge_id: str, *, parser_engine: str = "") -> Knowledge:
        row = self._get(knowledge_id)
        row.parse_status = ParseStatus.PENDING
        row.error_message = ""
        self.session.flush()
        return self.ProcessKnowledge(knowledge_id, parser_engine=parser_engine)

    def BatchReparseKnowledge(self, knowledge_ids: list[str]) -> list[Knowledge]:
        return [self.ReparseKnowledge(kid) for kid in knowledge_ids]

    def CancelParse(self, knowledge_id: str) -> Knowledge:
        row = self._get(knowledge_id)
        if row.parse_status in (
            ParseStatus.PENDING,
            ParseStatus.PROCESSING,
            ParseStatus.FINALIZING,
        ):
            row.parse_status = ParseStatus.CANCELLED
            row.updated_at = _utcnow()
            self.session.flush()
        return self._to_dto(row)

    def ListSpans(self, knowledge_id: str, attempt: int | None = None) -> dict[str, Any]:
        """返回前端时间线期望的树形 trace（同时保留扁平 spans 兼容字段）。"""
        row = self._get(knowledge_id)
        rows = (
            self.session.query(RagbaseKnowledgeSpan)
            .filter_by(knowledge_id=knowledge_id)
            .order_by(RagbaseKnowledgeSpan.started_at)
            .all()
        )
        attempt_ids: list[str] = []
        for r in rows:
            if r.attempt_id and r.attempt_id not in attempt_ids:
                attempt_ids.append(r.attempt_id)
        latest_attempt = len(attempt_ids)
        selected = latest_attempt
        if attempt is not None and int(attempt) > 0:
            selected = min(int(attempt), latest_attempt) if latest_attempt else int(attempt)
        selected_id = attempt_ids[selected - 1] if selected and attempt_ids else ""
        selected_rows = [r for r in rows if (not selected_id) or r.attempt_id == selected_id]

        def _node_status(raw: str) -> str:
            s = (raw or "").lower()
            if s in {"success", "completed", "done"}:
                return "done"
            if s in {"failed", "error"}:
                return "failed"
            if s in {"running", "processing"}:
                return "running"
            if s in {"cancelled", "canceled"}:
                return "cancelled"
            if s in {"skipped"}:
                return "skipped"
            return s or "pending"

        children = []
        for r in selected_rows:
            meta = dict(r.meta or {})
            children.append(
                {
                    "span_id": r.id,
                    "parent_span_id": meta.get("parent_span_id") or "",
                    "name": _official_stage_name(r.stage),
                    "kind": meta.get("kind") or "stage",
                    "status": _node_status(r.status),
                    "started_at": r.started_at.isoformat() if r.started_at else None,
                    "finished_at": r.ended_at.isoformat() if r.ended_at else None,
                    "duration_ms": r.duration_ms,
                    "error_code": meta.get("error_code") or "",
                    "error_message": r.message or "",
                    "input": meta.get("input"),
                    "output": meta.get("output"),
                    "metadata": meta,
                    "children": list(meta.get("children") or []),
                }
            )
        # 若 meta 里带了 parent_span_id，组装嵌套树；否则阶段并列挂在根下
        by_id = {c["span_id"]: c for c in children}
        roots = []
        for c in children:
            parent = c.get("parent_span_id") or ""
            if parent and parent in by_id:
                by_id[parent].setdefault("children", []).append(c)
            else:
                roots.append(c)

        # 已完成文档：旧数据只有 parse/chunk_index 时，把缺的官方阶段补成 skipped，避免时间线显示「未执行」
        parse_lower = (row.parse_status or "").lower()
        if parse_lower == ParseStatus.COMPLETED and roots:
            present = {c["name"] for c in roots}
            for stage in OFFICIAL_PROCESS_STAGES:
                if stage in present:
                    continue
                roots.append(
                    {
                        "span_id": f"synth-{knowledge_id}-{selected or 0}-{stage}",
                        "parent_span_id": "",
                        "name": stage,
                        "kind": "stage",
                        "status": "skipped",
                        "started_at": None,
                        "finished_at": None,
                        "duration_ms": 0,
                        "error_code": "",
                        "error_message": "",
                        "input": None,
                        "output": None,
                        "metadata": {"synthetic": True},
                        "children": [],
                    }
                )
            by_name = {c["name"]: c for c in roots}
            ordered = [by_name[s] for s in OFFICIAL_PROCESS_STAGES if s in by_name]
            extras = [c for c in roots if c["name"] not in OFFICIAL_PROCESS_STAGES]
            roots = ordered + extras

        if any(n["status"] == "failed" for n in children):
            root_status = "failed"
        elif any(n["status"] in {"running", "pending"} for n in children):
            root_status = "running"
        elif children or parse_lower == ParseStatus.COMPLETED:
            root_status = "done"
        else:
            root_status = "pending"

        last_error = None
        if parse_lower == ParseStatus.FAILED or any(
            n["status"] == "failed" for n in children
        ):
            failed = next((n for n in reversed(children) if n["status"] == "failed"), None)
            last_error = {
                "name": (failed or {}).get("name") or "docreader",
                "error_code": (failed or {}).get("error_code") or "parse_failed",
                "error_message": (failed or {}).get("error_message") or row.error_message or "",
                "finished_at": (failed or {}).get("finished_at"),
            }

        flat_spans = [
            {
                "id": r.id,
                "knowledge_id": r.knowledge_id,
                "attempt_id": r.attempt_id,
                "stage": _official_stage_name(r.stage),
                "status": r.status,
                "message": r.message,
                "started_at": r.started_at.isoformat() if r.started_at else None,
                "ended_at": r.ended_at.isoformat() if r.ended_at else None,
                "duration_ms": r.duration_ms,
                "meta": r.meta or {},
            }
            for r in selected_rows
        ]
        last_activity = None
        if selected_rows:
            last = max(selected_rows, key=lambda x: x.ended_at or x.started_at)
            last_activity = (last.ended_at or last.started_at).isoformat()

        return {
            "knowledge_id": knowledge_id,
            "attempt": selected or 0,
            "latest_attempt": latest_attempt,
            "current_attempt": selected or 0,
            "parse_status": row.parse_status or "",
            "current_stage": roots[-1]["name"] if roots else "",
            "trace": {
                "span_id": f"trace-{knowledge_id}-{selected or 0}",
                "parent_span_id": "",
                "name": "knowledge.process",
                "kind": "trace",
                "status": root_status,
                "started_at": next((c["started_at"] for c in roots if c.get("started_at")), None),
                "finished_at": next(
                    (c["finished_at"] for c in reversed(roots) if c.get("finished_at")),
                    None,
                ),
                "duration_ms": sum(int(c.get("duration_ms") or 0) for c in children),
                "children": roots,
            },
            "last_error": last_error,
            "last_activity_at": last_activity,
            "spans": flat_spans,
            "has_trace": bool(children),
        }

    def GetBatch(self, ids: list[str]) -> list[Knowledge]:
        if not ids:
            return []
        rows = (
            self.session.query(RagbaseKnowledge)
            .filter(RagbaseKnowledge.id.in_(ids))
            .filter(RagbaseKnowledge.deleted_at.is_(None))
            .all()
        )
        tag_map = self.tags.TagsForKnowledges([r.id for r in rows])
        by_id = {r.id: r for r in rows}
        return [
            self._to_dto(by_id[i], tags=tag_map.get(i, []))
            for i in ids
            if i in by_id
        ]

    def GetKnowledgeBatch(self, tenant_id: int, ids: list[str]) -> list[RagbaseKnowledge]:
        """按租户取知识行（原始 ORM，供共享权限过滤）。"""
        if not ids:
            return []
        return (
            self.session.query(RagbaseKnowledge)
            .filter(RagbaseKnowledge.id.in_(list(ids)))
            .filter(RagbaseKnowledge.tenant_id == int(tenant_id))
            .filter(RagbaseKnowledge.deleted_at.is_(None))
            .all()
        )

    def GetKnowledgeByIDOnly(self, knowledge_id: str) -> RagbaseKnowledge | None:
        return (
            self.session.query(RagbaseKnowledge)
            .filter(RagbaseKnowledge.id == knowledge_id)
            .filter(RagbaseKnowledge.deleted_at.is_(None))
            .one_or_none()
        )

    def GetKnowledgeBatchWithSharedAccess(
        self,
        tenant_id: int,
        ids: list[str],
        *,
        shares: Any | None = None,
    ) -> list[RagbaseKnowledge]:
        """
        对照 GetKnowledgeBatchWithSharedAccess：
        本租户命中 + 共享库有 Viewer 权限的外租户文件。
        """
        from ragbase.access import kb_read_permissions
        from ragbase.types.org_roles import ORG_ROLE_VIEWER

        if not ids:
            return []
        if shares is None:
            from ragbase.services.kb_share import KBShareService

            shares = KBShareService(self.session)
        permissions = kb_read_permissions(shares)
        rows = self.GetKnowledgeBatch(tenant_id, ids)
        own_list: list[RagbaseKnowledge] = []
        found: set[str] = set()

        def append_allowed(k: RagbaseKnowledge | None) -> None:
            if k is None or k.id in found:
                return
            allowed, err = permissions.Check(k.knowledge_base_id, int(k.tenant_id), ORG_ROLE_VIEWER)
            if err is None and allowed:
                own_list.append(k)
                found.add(k.id)

        for k in rows:
            append_allowed(k)
            if k is not None:
                found.add(k.id)
        for kid in ids:
            if kid in found:
                continue
            k = self.GetKnowledgeByIDOnly(kid)
            if k is not None:
                append_allowed(k)
            found.add(kid)
        return own_list

    def ListKnowledgeIDsByTagIDs(
        self,
        tenant_id: int,
        kb_id: str,
        tag_ids: list[str],
    ) -> list[str]:
        """对照 ListKnowledgeIDsByTagIDs：按租户+KB+标签（OR）取文档 id。"""
        from ragbase.store.db import RagbaseKnowledgeTag, RagbaseKnowledgeTagRelation

        raw = [str(x).strip() for x in (tag_ids or []) if str(x or "").strip()]
        if not raw or not kb_id:
            return []
        resolved: list[str] = []
        seen: set[str] = set()
        for tid in raw:
            row = (
                self.session.query(RagbaseKnowledgeTag)
                .filter_by(id=tid, knowledge_base_id=kb_id)
                .one_or_none()
            )
            if row is None and tid.isdigit():
                row = (
                    self.session.query(RagbaseKnowledgeTag)
                    .filter_by(seq_id=int(tid), knowledge_base_id=kb_id)
                    .one_or_none()
                )
            if row is None:
                continue
            if row.id in seen:
                continue
            seen.add(row.id)
            resolved.append(row.id)
        if not resolved:
            return []
        rows = (
            self.session.query(RagbaseKnowledge.id)
            .join(
                RagbaseKnowledgeTagRelation,
                RagbaseKnowledgeTagRelation.knowledge_id == RagbaseKnowledge.id,
            )
            .filter(RagbaseKnowledge.tenant_id == int(tenant_id))
            .filter(RagbaseKnowledge.knowledge_base_id == kb_id)
            .filter(RagbaseKnowledge.deleted_at.is_(None))
            .filter(RagbaseKnowledgeTagRelation.tag_id.in_(resolved))
            .distinct()
            .all()
        )
        return [str(r[0]) for r in rows if r and r[0]]

    def MoveKnowledge(
        self,
        knowledge_ids: list[str],
        target_kb_id: str,
        *,
        mode: str = "reparse",
        actor: str = "",
    ) -> dict[str, Any]:
        from ragbase.services.knowledge_base import KnowledgeBaseService

        kb_svc = KnowledgeBaseService(self.session)
        target = kb_svc._get(target_kb_id)
        task = RagbaseAsyncTask(
            id=new_id(),
            task_type="knowledge.move",
            status="running",
            progress=0,
            payload={
                "knowledge_ids": knowledge_ids,
                "target_kb_id": target_kb_id,
                "mode": mode,
            },
        )
        self.session.add(task)
        self.session.flush()
        moved = []
        for kid in knowledge_ids:
            row = self._get(kid)
            src_kb = kb_svc._get(row.knowledge_base_id)
            if mode == "reuse_vectors" and not kb_svc.SharesStoreWith(src_kb, target):
                raise ValueError(
                    "reuse_vectors requires source and target to share the same vector store"
                )
            row.knowledge_base_id = target_kb_id
            row.updated_at = _utcnow()
            self.session.query(RagbaseChunk).filter_by(knowledge_id=kid).update(
                {"knowledge_base_id": target_kb_id}, synchronize_session=False
            )
            moved.append(kid)
            if mode == "reparse":
                self.ProcessKnowledge(kid)
        task.status = "completed"
        task.progress = 100
        task.result = {"moved": moved}
        task.finished_at = _utcnow()
        self.session.flush()
        return {"task_id": task.id, "status": "completed", "moved": moved}

    def GetMoveProgress(self, task_id: str) -> dict[str, Any]:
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

    def ListGalleryImages(
        self,
        knowledge_base_id: str,
        *,
        keyword: str = "",
        knowledge_ids: list[str] | None = None,
        page: int = 1,
        page_size: int = 40,
    ) -> dict[str, Any]:
        q = (
            self.session.query(RagbaseKnowledge)
            .filter_by(knowledge_base_id=knowledge_base_id)
            .filter(RagbaseKnowledge.deleted_at.is_(None))
        )
        if knowledge_ids:
            q = q.filter(RagbaseKnowledge.id.in_(knowledge_ids))
        items: list[dict[str, Any]] = []
        for kn in q.all():
            meta = kn.metadata_json or {}
            files = meta.get("image_files") or {}
            for name, path in files.items():
                caption = ""
                ocr = ""
                # 从关联分块里捞 caption/ocr
                for ch in (
                    self.session.query(RagbaseChunk)
                    .filter_by(knowledge_id=kn.id)
                    .filter(RagbaseChunk.deleted_at.is_(None))
                    .filter(RagbaseChunk.chunk_type.in_(["image_caption", "image_ocr"]))
                    .all()
                ):
                    if ch.chunk_type == "image_caption":
                        caption = ch.content
                    elif ch.chunk_type == "image_ocr":
                        ocr = ch.content
                blob = f"{name} {caption} {ocr} {kn.title}"
                if keyword and keyword.lower() not in blob.lower():
                    continue
                items.append(
                    {
                        "id": f"{kn.id}:{name}",
                        "knowledge_id": kn.id,
                        "knowledge_title": kn.title,
                        "file_name": name,
                        "file_path": path,
                        "caption": caption,
                        "ocr": ocr,
                        "url": f"/api/v1/knowledge-bases/{knowledge_base_id}/files?file_path={path}",
                    }
                )
        total = len(items)
        page = max(1, page)
        page_size = max(1, min(page_size, 200))
        start = (page - 1) * page_size
        return {"data": items[start : start + page_size], "total": total, "success": True}

    def BatchDownloadZip(
        self, kb_id: str, ids: list[str]
    ) -> tuple[bytes, str]:
        if len(ids) > 200:
            raise ValueError("batch download limited to 200 files")
        buf = io.BytesIO()
        total = 0
        max_bytes = 512 * 1024 * 1024
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for kid in ids:
                row = (
                    self.session.query(RagbaseKnowledge)
                    .filter_by(id=kid, knowledge_base_id=kb_id)
                    .filter(RagbaseKnowledge.deleted_at.is_(None))
                    .one_or_none()
                )
                if row is None or not row.file_path:
                    continue
                path = Path(row.file_path)
                if not path.is_file():
                    continue
                data = path.read_bytes()
                total += len(data)
                if total > max_bytes:
                    raise ValueError("batch download exceeds 512 MiB")
                arc = "/".join(
                    p for p in [row.folder_path or "", row.file_name or path.name] if p
                )
                zf.writestr(arc, data)
        return buf.getvalue(), f"kb-{kb_id}-files.zip"

    def RegenerateSummary(self, knowledge_id: str) -> Knowledge:
        row = self._get(knowledge_id)
        # 本地无大模型：用标题+首个分块拼一段描述
        chunks = (
            self.session.query(RagbaseChunk)
            .filter_by(knowledge_id=knowledge_id)
            .filter(RagbaseChunk.deleted_at.is_(None))
            .order_by(RagbaseChunk.chunk_index)
            .limit(1)
            .all()
        )
        excerpt = (chunks[0].content[:200] if chunks else "") or row.title
        row.description = f"{row.title}：{excerpt}".strip("：")
        row.summary_status = "completed"
        row.updated_at = _utcnow()
        self.session.flush()
        return self._to_dto(row)

    # 测试可注入：KnowledgeService._graph_chat_fn = lambda messages: "..."
    _graph_chat_fn = None
    # 测试可注入：KnowledgeService._wiki_chat_fn = lambda messages: "..."
    _wiki_chat_fn = None

    def _maybe_extract_graph(self, row: RagbaseKnowledge, kb: RagbaseKnowledgeBase | None) -> None:
        from ragbase.graph.extract import NewChunkExtract, should_run_graph_extract
        from ragbase.services.knowledge_base import IsGraphEnabled

        if kb is None or not should_run_graph_extract(kb):
            return
        if not IsGraphEnabled(kb):
            return
        chunks = (
            self.session.query(RagbaseChunk)
            .filter_by(knowledge_id=row.id)
            .filter(RagbaseChunk.deleted_at.is_(None))
            .all()
        )
        chat_fn = KnowledgeService._graph_chat_fn
        summary = NewChunkExtract(
            knowledge_base_id=row.knowledge_base_id,
            knowledge_id=row.id,
            chunks=chunks,
            extract_config=getattr(kb, "extract_config", None) or {},
            chat_fn=chat_fn,
        )
        meta = dict(row.metadata_json or {})
        meta["graph_extract"] = summary
        row.metadata_json = meta

    def _maybe_wiki_ingest(self, row: RagbaseKnowledge, kb: RagbaseKnowledgeBase | None) -> None:
        from ragbase.wiki.ingest import enqueue_wiki_ingest, should_run_wiki

        if kb is None or not should_run_wiki(kb):
            return
        chat_fn = KnowledgeService._wiki_chat_fn
        summary = enqueue_wiki_ingest(
            self.session,
            knowledge_base_id=row.knowledge_base_id,
            knowledge_id=row.id,
            process_now=True,
            chat_fn=chat_fn,
        )
        meta = dict(row.metadata_json or {})
        meta["wiki_ingest"] = summary
        row.metadata_json = meta

    def _maybe_auto_tag(self, row: RagbaseKnowledge, kb: RagbaseKnowledgeBase | None) -> None:
        cfg = (getattr(kb, "auto_tag_config", None) or {}) if kb else {}
        if not cfg.get("enabled"):
            return
        existing = self.tags.TagsForKnowledge(row.id)
        if existing and cfg.get("skip_if_tagged", True):
            return
        candidates = self.tags.ListTags(row.knowledge_base_id)[:500]
        if not candidates:
            return
        max_tags = min(int(cfg.get("max_tags") or 3), 10)
        text = f"{row.title} {row.file_name} {row.description}".lower()
        picked = []
        for tag in candidates:
            if tag.name.lower() in text:
                picked.append(tag.id)
            if len(picked) >= max_tags:
                break
        if picked:
            current = [t.id for t in existing]
            self.tags.ReplaceKnowledgeTags(row.id, list(dict.fromkeys(current + picked)))

    def _start_span(
        self, row: RagbaseKnowledge, attempt_id: str, stage: str
    ) -> RagbaseKnowledgeSpan:
        span = RagbaseKnowledgeSpan(
            id=new_id(),
            knowledge_id=row.id,
            knowledge_base_id=row.knowledge_base_id,
            attempt_id=attempt_id,
            stage=stage,
            status="running",
            started_at=_utcnow(),
        )
        self.session.add(span)
        self.session.flush()
        return span

    def _end_span(
        self,
        row: RagbaseKnowledge,
        attempt_id: str,
        stage: str,
        status: str,
        message: str = "",
    ) -> None:
        span = (
            self.session.query(RagbaseKnowledgeSpan)
            .filter_by(knowledge_id=row.id, attempt_id=attempt_id, stage=stage)
            .order_by(RagbaseKnowledgeSpan.started_at.desc())
            .first()
        )
        if span is None:
            return
        span.status = status
        span.message = message or ""
        span.ended_at = _utcnow()
        if span.started_at and span.ended_at:
            span.duration_ms = int(
                (span.ended_at - span.started_at).total_seconds() * 1000
            )
        self.session.flush()

    def _get(self, knowledge_id: str) -> RagbaseKnowledge:
        row = (
            self.session.query(RagbaseKnowledge)
            .filter_by(id=knowledge_id)
            .filter(RagbaseKnowledge.deleted_at.is_(None))
            .one_or_none()
        )
        if row is None:
            raise ValueError("knowledge not found")
        return row

    def _to_dto(
        self,
        row: RagbaseKnowledge,
        *,
        tags: list | None = None,
        with_tags: bool = False,
    ) -> Knowledge:
        tag_list = tags
        if tag_list is None and with_tags:
            tag_list = self.tags.TagsForKnowledge(row.id)
        meta = row.metadata_json or {}
        stall = meta.get("stall_state") or ""
        return Knowledge(
            id=row.id,
            knowledge_base_id=row.knowledge_base_id,
            title=row.title,
            type=row.type,
            parse_status=row.parse_status,
            summary_status=getattr(row, "summary_status", None) or "none",
            enable_status=row.enable_status,
            file_name=row.file_name,
            file_type=row.file_type,
            file_size=row.file_size,
            file_hash=getattr(row, "file_hash", "") or "",
            file_path=row.file_path,
            storage_size=getattr(row, "storage_size", 0) or row.file_size or 0,
            folder_path=row.folder_path,
            source=row.source,
            channel=row.channel,
            description=row.description,
            error_message=row.error_message,
            tenant_id=row.tenant_id,
            metadata=meta,
            custom_metadata=row.custom_metadata or {},
            profile=getattr(row, "profile", None) or {},
            tags=tag_list or [],
            last_activity_at=row.updated_at,
            stall_state=stall,
            created_at=row.created_at,
            updated_at=row.updated_at,
            processed_at=row.processed_at,
        )


def _parse_time(value: str) -> datetime:
    text = (value or "").strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    return datetime.fromisoformat(text)


def _validate_custom_metadata(data: dict) -> dict:
    if not isinstance(data, dict):
        raise ValueError("custom_metadata must be an object")
    if len(data) > 20:
        raise ValueError("custom_metadata allows at most 20 keys")
    out = {}
    for k, v in data.items():
        key = str(k).strip()
        if not key or len(key) > 64:
            raise ValueError("custom_metadata key length must be 1-64")
        if v is None or isinstance(v, (bool, int, float)):
            out[key] = v
            continue
        if isinstance(v, str):
            if len(v) > 1000:
                raise ValueError("custom_metadata value too long")
            out[key] = v
            continue
        raise ValueError("custom_metadata value must be string/number/bool/null")
    return out
