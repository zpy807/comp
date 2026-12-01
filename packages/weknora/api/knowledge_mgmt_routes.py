"""知识库管理扩展路由：标签、活动流、画廊、复制移动、文件夹、批量操作。"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Body, Header, HTTPException, Query, Response
from fastapi.responses import StreamingResponse

from common.adapters import LocalFileStore
from weknora.services.faq import FAQService
from weknora.services.kb_activity import KBActivityService
from weknora.services.knowledge import KnowledgeService
from weknora.services.knowledge_base import KnowledgeBaseService
from weknora.services.tag import TagService
from weknora.types.models import KnowledgeListFilter

def _ok(data: Any, **extra: Any) -> dict:
    body = {"success": True, "data": data}
    body.update(extra)
    return body


def mount_knowledge_mgmt(app, session_factory, data_dir: Path) -> None:
    router = APIRouter(prefix="/api/v1", tags=["weknora-kb-mgmt"])
    files_root = data_dir / "weknora_files"

    def _svc(session):
        store = LocalFileStore(files_root)
        return (
            KnowledgeBaseService(session),
            KnowledgeService(session, store),
            TagService(session),
            KBActivityService(session),
        )

    def _actor(authorization: str | None, x_api_key: str | None) -> str:
        if x_api_key:
            return f"apikey:{x_api_key[:8]}"
        if authorization and authorization.lower().startswith("bearer "):
            return authorization.split(" ", 1)[1].strip() or "admin"
        return "admin"

    # ---- 知识库配置更新 / 清空 / 画像 / 活动 / 复制 ----

    @router.put("/knowledge-bases/{kb_id}")
    def update_kb_full(
        kb_id: str,
        body: dict = Body(default_factory=dict),
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            kb, *_ = _svc(session)
            try:
                body = dict(body or {})
                body["actor"] = _actor(authorization, x_api_key)
                row = kb.UpdateKnowledgeBase(kb_id, body)
                session.commit()
                return _ok(row.to_dict())
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from exc

    @router.delete("/knowledge-bases/{kb_id}/knowledge")
    def clear_kb(
        kb_id: str,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            kb, *_ = _svc(session)
            try:
                out = kb.ClearKnowledgeBase(
                    kb_id, actor=_actor(authorization, x_api_key)
                )
                session.commit()
                return _ok(out)
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from exc

    @router.post("/knowledge-bases/{kb_id}/profile/generate")
    def generate_profile(kb_id: str):
        with session_factory() as session:
            kb, *_ = _svc(session)
            try:
                row = kb.GenerateProfile(kb_id)
                session.commit()
                return _ok(row.to_dict())
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from exc

    @router.get("/knowledge-bases/{kb_id}/activity")
    def kb_activity(
        kb_id: str,
        after_id: int | None = None,
        limit: int = 50,
        action: str | None = None,
        outcome: str | None = None,
        actor: str | None = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        # 文档：活动流仅 JWT，API Key 不可访问
        if x_api_key:
            raise HTTPException(403, "activity is not available for API keys")
        with session_factory() as session:
            *_, activity = _svc(session)
            kb, *_ = _svc(session)
            try:
                kb.GetKnowledgeBase(kb_id)
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from exc
            return {
                "success": True,
                **activity.List(
                    kb_id,
                    after_id=after_id,
                    limit=limit,
                    action=action,
                    outcome=outcome,
                    actor=actor,
                ),
            }

    @router.post("/knowledge-bases/copy")
    def copy_kb(
        body: dict = Body(default_factory=dict),
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        source_id = body.get("source_id") or body.get("id") or ""
        if not source_id:
            raise HTTPException(400, "source_id required")
        with session_factory() as session:
            kb, *_ = _svc(session)
            try:
                out = kb.CopyKnowledgeBase(
                    source_id,
                    actor=_actor(authorization, x_api_key),
                    reuse_vectors=bool(body.get("reuse_vectors", True)),
                )
                session.commit()
                return _ok(out)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc

    @router.get("/knowledge-bases/copy/progress/{task_id}")
    def copy_progress(task_id: str):
        with session_factory() as session:
            kb, *_ = _svc(session)
            try:
                return _ok(kb.GetCloneProgress(task_id))
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from exc

    @router.post("/knowledge-bases/{kb_id}/duplicate")
    def duplicate_kb(
        kb_id: str,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            kb, *_ = _svc(session)
            try:
                row = kb.DuplicateKnowledgeBase(
                    kb_id, actor=_actor(authorization, x_api_key)
                )
                session.commit()
                return _ok(row.to_dict())
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from exc

    @router.get("/knowledge-bases/{kb_id}/move-targets")
    def move_targets(kb_id: str, mode: str = "reparse"):
        with session_factory() as session:
            kb, *_ = _svc(session)
            try:
                return _ok(
                    [x.to_dict() for x in kb.ListMoveTargets(kb_id, mode=mode)]
                )
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from exc

    @router.post("/knowledge-bases/{kb_id}/rebuild-index")
    def rebuild_index(kb_id: str):
        with session_factory() as session:
            kb, kn, *_ = _svc(session)
            try:
                kb.GetKnowledgeBase(kb_id)
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from exc
            rows, _ = kn.ListKnowledge(
                kb_id, flt=KnowledgeListFilter(page=1, page_size=10000)
            )
            for r in rows:
                kn.ReparseKnowledge(r.id)
            session.commit()
            return _ok({"id": kb_id, "rebuilt": len(rows)})

    @router.post("/system/knowledge/housekeeping")
    def housekeeping(body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            kb, *_ = _svc(session)
            out = kb.HousekeepStalled(
                stall_minutes=int(body.get("stall_minutes") or 20),
                mark_failed=bool(body.get("mark_failed", True)),
            )
            session.commit()
            return _ok(out)

    # ---- URL 导入 / 列表过滤 / 文件夹 PUT / 批量下载 ----

    @router.post("/knowledge-bases/{kb_id}/knowledge/url")
    def import_url(
        kb_id: str,
        body: dict = Body(default_factory=dict),
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        url = (body.get("url") or "").strip()
        if not url:
            raise HTTPException(400, "url required")
        with session_factory() as session:
            _, kn, *_ = _svc(session)
            try:
                row = kn.CreateKnowledgeFromURL(
                    kb_id,
                    url,
                    title=body.get("title"),
                    creator_id=_actor(authorization, x_api_key),
                )
                session.commit()
                return _ok(row.to_dict())
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from exc
            except Exception as exc:  # noqa: BLE001
                raise HTTPException(400, str(exc)) from exc

    @router.get("/knowledge-bases/{kb_id}/knowledge")
    def list_knowledge_filtered(
        kb_id: str,
        page: int = 1,
        page_size: int = 20,
        sort_by: str = "created_at",
        sort_order: str = "desc",
        keyword: str = "",
        file_type: str = "",
        parse_status: str = "",
        source: str = "",
        tag_ids: str = "",
        start_time: str = "",
        end_time: str = "",
        folder_path: str | None = Query(default=None),
        folder_recursive: bool = False,
    ):
        tags = [t for t in (tag_ids or "").split(",") if t.strip()]
        flt = KnowledgeListFilter(
            page=page,
            page_size=page_size,
            sort_by=sort_by,
            sort_order=sort_order,
            keyword=keyword,
            file_type=file_type,
            parse_status=parse_status,
            source=source,
            tag_ids=tags,
            start_time=start_time,
            end_time=end_time,
            folder_path=folder_path,
            folder_recursive=folder_recursive,
        )
        with session_factory() as session:
            _, kn, *_ = _svc(session)
            rows, total = kn.ListKnowledge(kb_id, flt=flt)
            return {
                "success": True,
                "data": [r.to_dict() for r in rows],
                "total": total,
            }

    @router.put("/knowledge-bases/{kb_id}/knowledge/folders")
    def rename_folder(kb_id: str, body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            _, kn, *_ = _svc(session)
            try:
                out = kn.RenameOrMoveFolder(
                    kb_id, body.get("from") or "", body.get("to") or ""
                )
                session.commit()
                return _ok(out)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc

    @router.post("/knowledge-bases/{kb_id}/knowledge/batch-download")
    def batch_download(kb_id: str, body: dict = Body(default_factory=dict)):
        ids = body.get("ids") or []
        with session_factory() as session:
            _, kn, *_ = _svc(session)
            try:
                data, filename = kn.BatchDownloadZip(kb_id, ids)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
        from weknora.services.preview_security import content_disposition

        return Response(
            content=data,
            media_type="application/zip",
            headers={
                "Content-Disposition": content_disposition("attachment", filename)
            },
        )

    # ---- 标签 ----

    @router.get("/knowledge-bases/{kb_id}/tags")
    def list_tags(kb_id: str):
        with session_factory() as session:
            *_, tags, _ = _svc(session)
            # unpack: kb, kn, tags, activity
            kb, kn, tag_svc, activity = _svc(session)
            try:
                rows = tag_svc.ListTags(kb_id)
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from exc
            return {"success": True, "data": [t.to_dict() for t in rows], "total": len(rows)}

    @router.post("/knowledge-bases/{kb_id}/tags")
    def create_tag(kb_id: str, body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            _, _, tag_svc, _ = _svc(session)
            try:
                row = tag_svc.CreateTag(
                    kb_id,
                    body.get("name") or "",
                    color=body.get("color") or "",
                    sort_order=body.get("sort_order"),
                )
                session.commit()
                return _ok(row.to_dict())
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc

    @router.put("/knowledge-bases/{kb_id}/tags/{tag_id}")
    def update_tag(kb_id: str, tag_id: str, body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            _, _, tag_svc, _ = _svc(session)
            try:
                row = tag_svc.UpdateTag(
                    kb_id,
                    tag_id,
                    name=body.get("name"),
                    color=body.get("color"),
                    sort_order=body.get("sort_order"),
                )
                session.commit()
                return _ok(row.to_dict())
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc

    @router.delete("/knowledge-bases/{kb_id}/tags/{tag_id}")
    def delete_tag(kb_id: str, tag_id: str, force: bool = False):
        with session_factory() as session:
            _, _, tag_svc, _ = _svc(session)
            try:
                tag_svc.DeleteTag(kb_id, tag_id, force=force)
                session.commit()
                return _ok({"id": tag_id})
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc

    @router.put("/knowledge/tags")
    def put_knowledge_tags(body: dict = Body(default_factory=dict)):
        # body: {knowledge_id: [tag_ids]} 或 {knowledge_ids/tags 单条}
        mapping = body
        if "knowledge_id" in body and "tag_ids" in body:
            mapping = {body["knowledge_id"]: body.get("tag_ids") or []}
        with session_factory() as session:
            _, _, tag_svc, _ = _svc(session)
            try:
                out = tag_svc.BatchReplaceKnowledgeTags(mapping)
                session.commit()
                return _ok({k: [t.to_dict() for t in v] for k, v in out.items()})
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc

    # ---- 画廊 ----

    @router.get("/knowledge-bases/{kb_id}/images")
    def gallery_images(
        kb_id: str,
        keyword: str = "",
        knowledge_ids: str = "",
        page: int = 1,
        page_size: int = 40,
    ):
        kids = [x for x in (knowledge_ids or "").split(",") if x.strip()]
        with session_factory() as session:
            _, kn, *_ = _svc(session)
            return kn.ListGalleryImages(
                kb_id,
                keyword=keyword,
                knowledge_ids=kids or None,
                page=page,
                page_size=page_size,
            )

    @router.get("/knowledge-bases/{kb_id}/gallery-config")
    def gallery_config(kb_id: str):
        with session_factory() as session:
            kb, *_ = _svc(session)
            try:
                row = kb.GetKnowledgeBase(kb_id)
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from exc
            return _ok(
                {
                    "knowledge_base_id": kb_id,
                    "image_processing_config": row.image_processing_config or {},
                    "image_vector_enabled": bool(
                        (row.image_processing_config or {}).get("image_vector_enabled")
                    ),
                }
            )

    @router.get("/knowledge-bases/{kb_id}/files")
    def kb_files(kb_id: str, file_path: str = ""):
        path = Path(file_path)
        if not path.is_file():
            raise HTTPException(404, "file not found")
        # 简单防穿越：路径需包含 kb_id
        if kb_id not in str(path).replace("\\", "/"):
            raise HTTPException(403, "path outside knowledge base")
        return StreamingResponse(path.open("rb"), media_type="application/octet-stream")

    # ---- 知识条目扩展 ----

    @router.get("/knowledge/batch")
    def knowledge_batch(ids: str = ""):
        id_list = [x for x in ids.split(",") if x.strip()]
        with session_factory() as session:
            _, kn, *_ = _svc(session)
            return _ok([r.to_dict() for r in kn.GetBatch(id_list)])

    @router.put("/knowledge/{knowledge_id}")
    def update_knowledge(
        knowledge_id: str,
        body: dict = Body(default_factory=dict),
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            _, kn, *_ = _svc(session)
            try:
                row = kn.UpdateKnowledge(
                    knowledge_id,
                    description=body["description"] if "description" in body else None,
                    custom_metadata=body.get("custom_metadata")
                    if "custom_metadata" in body
                    else None,
                    enable_status=body.get("enable_status"),
                    title=body.get("title"),
                    actor=_actor(authorization, x_api_key),
                )
                session.commit()
                return _ok(row.to_dict())
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc

    @router.put("/knowledge/manual/{knowledge_id}")
    def update_manual(knowledge_id: str, body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            _, kn, *_ = _svc(session)
            try:
                content = body.get("content")
                title = body.get("title")
                if content is not None:
                    # 覆盖文件并重解析
                    row = kn._get(knowledge_id)
                    Path(row.file_path).write_bytes(str(content).encode("utf-8"))
                    if title:
                        row.title = title
                    kn.ProcessKnowledge(knowledge_id)
                else:
                    kn.UpdateKnowledge(knowledge_id, title=title, description=body.get("description"))
                session.commit()
                return _ok(kn.GetKnowledge(knowledge_id).to_dict())
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from exc

    @router.post("/knowledge/{knowledge_id}/cancel-parse")
    def cancel_parse(knowledge_id: str):
        with session_factory() as session:
            _, kn, *_ = _svc(session)
            try:
                row = kn.CancelParse(knowledge_id)
                session.commit()
                return _ok(row.to_dict())
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from exc

    @router.get("/knowledge/{knowledge_id}/spans")
    def knowledge_spans(knowledge_id: str, attempt: int | None = None):
        with session_factory() as session:
            _, kn, *_ = _svc(session)
            try:
                return _ok(kn.ListSpans(knowledge_id, attempt=attempt))
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from exc

    @router.get("/knowledge/{knowledge_id}/stages")
    def knowledge_stages(knowledge_id: str, attempt: int | None = None):
        return knowledge_spans(knowledge_id, attempt=attempt)

    @router.post("/knowledge/{knowledge_id}/regenerate-summary")
    def regen_summary(knowledge_id: str):
        with session_factory() as session:
            _, kn, *_ = _svc(session)
            try:
                row = kn.RegenerateSummary(knowledge_id)
                session.commit()
                return _ok(row.to_dict())
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from exc

    @router.post("/knowledge/batch-delete")
    def batch_delete(
        body: dict = Body(default_factory=dict),
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        kb_id = body.get("kb_id") or ""
        ids = body.get("ids") or []
        with session_factory() as session:
            _, kn, *_ = _svc(session)
            out = kn.BatchDeleteKnowledge(
                kb_id, ids, actor=_actor(authorization, x_api_key)
            )
            session.commit()
            return _ok(out)

    @router.post("/knowledge/batch-reparse")
    def batch_reparse(body: dict = Body(default_factory=dict)):
        ids = body.get("ids") or body.get("knowledge_ids") or []
        with session_factory() as session:
            _, kn, *_ = _svc(session)
            rows = kn.BatchReparseKnowledge(ids)
            session.commit()
            return _ok([r.to_dict() for r in rows])

    @router.post("/knowledge/folder")
    def assign_folder(body: dict = Body(default_factory=dict)):
        ids = body.get("ids") or body.get("knowledge_ids") or []
        if body.get("knowledge_id"):
            ids = list(ids) + [body["knowledge_id"]]
        folder_path = body.get("folder_path") or body.get("path") or ""
        with session_factory() as session:
            _, kn, *_ = _svc(session)
            rows = kn.AssignFolder(ids, folder_path)
            session.commit()
            return _ok([r.to_dict() for r in rows])

    @router.post("/knowledge/move")
    def move_knowledge(
        body: dict = Body(default_factory=dict),
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        ids = body.get("ids") or body.get("knowledge_ids") or []
        target = body.get("target_kb_id") or body.get("target_id") or ""
        mode = body.get("mode") or "reparse"
        if not target or not ids:
            raise HTTPException(400, "ids and target_kb_id required")
        with session_factory() as session:
            _, kn, *_ = _svc(session)
            try:
                out = kn.MoveKnowledge(
                    ids,
                    target,
                    mode=mode,
                    actor=_actor(authorization, x_api_key),
                )
                session.commit()
                return _ok(out)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc

    @router.get("/knowledge/move/progress/{task_id}")
    def move_progress(task_id: str):
        with session_factory() as session:
            _, kn, *_ = _svc(session)
            try:
                return _ok(kn.GetMoveProgress(task_id))
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from exc

    # ---- FAQ 条目（FAQ 库）----

    @router.get("/knowledge-bases/{kb_id}/faq/entries")
    def list_faq(
        kb_id: str,
        keyword: str = "",
        page: int = 1,
        page_size: int = 50,
        tag_id: str = "",
    ):
        with session_factory() as session:
            faq = FAQService(session)
            try:
                rows, total = faq.ListEntries(
                    kb_id,
                    keyword=keyword,
                    page=page,
                    page_size=page_size,
                    tag_id=tag_id,
                )
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
            return {"success": True, "data": rows, "total": total}

    @router.post("/knowledge-bases/{kb_id}/faq/entries")
    def create_faq_batch(kb_id: str, body: dict = Body(default_factory=dict)):
        entries = body.get("entries") or body.get("items") or []
        if not entries and (body.get("question") or body.get("answer")):
            entries = [body]
        with session_factory() as session:
            faq = FAQService(session)
            try:
                out = [
                    faq.CreateEntry(
                        kb_id,
                        question=e.get("question") or "",
                        answer=e.get("answer") or "",
                        tag_id=e.get("tag_id") or "",
                        standard_answer=e.get("standard_answer") or "",
                        negative_questions=e.get("negative_questions"),
                    )
                    for e in entries
                ]
                session.commit()
                return _ok(out)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc

    @router.post("/knowledge-bases/{kb_id}/faq/entry")
    def create_faq_one(kb_id: str, body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            faq = FAQService(session)
            try:
                row = faq.CreateEntry(
                    kb_id,
                    question=body.get("question") or "",
                    answer=body.get("answer") or "",
                    tag_id=body.get("tag_id") or "",
                    standard_answer=body.get("standard_answer") or "",
                    negative_questions=body.get("negative_questions"),
                )
                session.commit()
                return _ok(row)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc

    @router.put("/knowledge-bases/{kb_id}/faq/entries/{entry_id}")
    def update_faq(kb_id: str, entry_id: str, body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            faq = FAQService(session)
            try:
                row = faq.UpdateEntry(kb_id, entry_id, body)
                session.commit()
                return _ok(row)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc

    @router.delete("/knowledge-bases/{kb_id}/faq/entries")
    def delete_faq(kb_id: str, body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            faq = FAQService(session)
            try:
                out = faq.DeleteEntries(kb_id, body.get("ids") or [])
                session.commit()
                return _ok(out)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc

    @router.put("/knowledge-bases/{kb_id}/faq/entries/tags")
    def faq_entries_tags(kb_id: str, body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            faq = FAQService(session)
            try:
                n = faq.SetEntriesTag(
                    kb_id, body.get("ids") or [], body.get("tag_id") or ""
                )
                session.commit()
                return _ok({"updated": n})
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc

    @router.post("/knowledge-bases/{kb_id}/faq/search")
    def faq_search(kb_id: str, body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            faq = FAQService(session)
            try:
                rows = faq.Search(
                    kb_id,
                    body.get("query_text") or body.get("query") or "",
                    match_count=int(body.get("match_count") or 5),
                )
                return _ok(rows)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc

    # ---- 分块预览（只读，不写库） ----

    @router.post("/chunker/preview")
    def chunker_preview(body: dict = Body(default_factory=dict)):
        """对齐 Go POST /api/v1/chunker/preview：试切样例文本。"""
        from weknora.chunker import (
            ApproxTokenCountFromRuneLen,
            DeriveParentChildConfigs,
            NormalizeLineEndings,
            NormalizeSplitterConfig,
            ProfileDocument,
            SplitParentChildWithDiagnostics,
            SplitWithDiagnostics,
            SplitterConfig,
            TokenBudgetLanguage,
        )
        from weknora.docparser.html_table_normalizer import normalize_html_tables

        preview_max_chars = 64 * 1024
        preview_max_chunks = 500

        text = body.get("text") or ""
        if not str(text).strip():
            raise HTTPException(
                400,
                detail={
                    "success": False,
                    "error": "text is empty — paste a sample to preview chunking",
                },
            )
        if len(text) > preview_max_chars:
            raise HTTPException(
                413,
                detail={
                    "success": False,
                    "error": "text exceeds preview limit",
                    "limit": preview_max_chars,
                },
            )

        cc = body.get("chunking_config") or {}
        text = NormalizeLineEndings(text)
        text = normalize_html_tables(text)
        cfg = NormalizeSplitterConfig(
            SplitterConfig(
                chunk_size=int(cc.get("chunk_size") or 0),
                chunk_overlap=int(cc.get("chunk_overlap") or 0)
                if cc.get("chunk_overlap") is not None
                else 0,
                separators=list(cc.get("separators") or []),
                strategy=str(cc.get("strategy") or ""),
                token_limit=int(cc.get("token_limit") or 0),
                languages=list(cc.get("languages") or []),
            )
        )

        if cc.get("enable_parent_child"):
            parent_cfg, child_cfg = DeriveParentChildConfigs(
                cfg,
                int(cc.get("parent_chunk_size") or 0),
                int(cc.get("child_chunk_size") or 0),
            )
            pc, diag = SplitParentChildWithDiagnostics(text, parent_cfg, child_cfg)
            chunks = list(pc.children)
        else:
            chunks, diag = SplitWithDiagnostics(text, cfg)

        profile = diag.profile
        if profile is None:
            profile = ProfileDocument(text)

        if cfg.token_limit > 0:
            lang = TokenBudgetLanguage(cfg)
        elif profile.detected_langs:
            lang = profile.detected_langs[0]
        else:
            lang = "mixed"

        rune_lens = [len(ch.content) for ch in chunks]
        total_count = len(chunks)
        stats = _compute_chunk_size_stats(rune_lens)
        if total_count > preview_max_chunks:
            stats["truncated_to"] = total_count
            chunks = chunks[:preview_max_chunks]
            rune_lens = rune_lens[:preview_max_chunks]

        results = []
        for i, ch in enumerate(chunks):
            results.append(
                {
                    "seq": ch.seq,
                    "start": ch.start,
                    "end": ch.end,
                    "size_chars": rune_lens[i],
                    "size_tokens_approx": ApproxTokenCountFromRuneLen(rune_lens[i], lang),
                    "context_header": ch.context_header or "",
                    "content": ch.content,
                }
            )

        return _ok(
            {
                "selected_tier": diag.selected_tier,
                "tier_chain": list(diag.tier_chain),
                "rejected": [r.to_dict() for r in diag.rejected],
                "profile": profile.to_dict() if profile is not None else None,
                "chunks": results,
                "stats": stats,
            }
        )

    def _compute_chunk_size_stats(rune_lens: list[int]) -> dict:
        import math

        stats = {
            "count": len(rune_lens),
            "avg_chars": 0,
            "min_chars": 0,
            "max_chars": 0,
            "stddev_chars": 0,
        }
        if not rune_lens:
            return stats
        total = sum(rune_lens)
        avg = total / len(rune_lens)
        variance = sum((x - avg) ** 2 for x in rune_lens) / len(rune_lens)
        stats["avg_chars"] = int(avg + 0.5)
        stats["min_chars"] = min(rune_lens)
        stats["max_chars"] = max(rune_lens)
        stats["stddev_chars"] = int(math.sqrt(max(variance, 0.0)) + 0.5)
        return stats

    app.include_router(router)
