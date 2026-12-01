"""Wiki HTTP：对齐前端 apps/weknora-web/src/api/wiki/index.ts。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query

from weknora.services.knowledge_base import KnowledgeBaseService
from weknora.services.wiki import WikiConflictError, WikiService


def _ok(data: Any) -> dict:
    return {"success": True, "data": data}


def mount_wiki_routes(app, session_factory) -> None:
    router = APIRouter(prefix="/api/v1", tags=["weknora-wiki"])

    def _kb_or_404(session, kb_id: str):
        try:
            return KnowledgeBaseService(session).GetKnowledgeBase(kb_id)
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc

    def _tenant_id(kb) -> int:
        return int(getattr(kb, "tenant_id", 1) or 1)

    # —— Pages ——

    @router.get("/knowledgebase/{kb_id}/wiki/pages")
    def list_pages(
        kb_id: str,
        page_type: str = "",
        status: str = "",
        query: str = "",
        category_path: str = "",
        category_depth: int | None = None,
        folder_id: str | None = Query(default=None),
        page: int = 1,
        page_size: int = 20,
        sort_by: str = "updated_at",
        sort_order: str = "desc",
    ):
        with session_factory() as session:
            _kb_or_404(session, kb_id)
            data = WikiService(session).ListPages(
                kb_id,
                page_type=page_type,
                status=status,
                query=query,
                category_path=category_path,
                category_depth=category_depth,
                folder_id=folder_id,
                page=page,
                page_size=page_size,
                sort_by=sort_by,
                sort_order=sort_order,
            )
            return _ok(data)

    @router.post("/knowledgebase/{kb_id}/wiki/pages")
    def create_page(kb_id: str, body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            kb = _kb_or_404(session, kb_id)
            try:
                page = WikiService(session).CreatePage(
                    kb_id,
                    body or {},
                    edit_source="user",
                    tenant_id=_tenant_id(kb),
                )
                session.commit()
                return _ok(page)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc

    @router.get("/knowledgebase/{kb_id}/wiki/pages/{slug:path}")
    def get_page(kb_id: str, slug: str):
        with session_factory() as session:
            _kb_or_404(session, kb_id)
            page = WikiService(session).GetPageBySlug(kb_id, slug.strip("/"))
            if page is None:
                raise HTTPException(404, "Wiki page not found")
            return _ok(page)

    @router.put("/knowledgebase/{kb_id}/wiki/pages/{slug:path}")
    def update_page(kb_id: str, slug: str, body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            _kb_or_404(session, kb_id)
            try:
                page = WikiService(session).UpdatePage(
                    kb_id, slug.strip("/"), body or {}, edit_source="user"
                )
                session.commit()
                return _ok(page)
            except WikiConflictError as exc:
                raise HTTPException(
                    409,
                    {
                        "error": "version conflict",
                        "current_version": exc.current_version,
                    },
                ) from exc
            except KeyError as exc:
                raise HTTPException(404, str(exc)) from exc
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc

    @router.delete("/knowledgebase/{kb_id}/wiki/pages/{slug:path}")
    def delete_page(kb_id: str, slug: str):
        with session_factory() as session:
            _kb_or_404(session, kb_id)
            try:
                page = WikiService(session).DeletePage(
                    slug=slug.strip("/"), knowledge_base_id=kb_id
                )
                session.commit()
                return _ok(page)
            except KeyError as exc:
                raise HTTPException(404, str(exc)) from exc

    # —— Folders / move ——

    @router.get("/knowledgebase/{kb_id}/wiki/folders")
    def list_folders(kb_id: str, parent_id: str = "", page_types: str = ""):
        with session_factory() as session:
            _kb_or_404(session, kb_id)
            types = [p.strip() for p in page_types.split(",") if p.strip()]
            return _ok(
                WikiService(session).ListFolders(kb_id, parent_id=parent_id, page_types=types)
            )

    @router.post("/knowledgebase/{kb_id}/wiki/folders")
    def create_folder(kb_id: str, body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            kb = _kb_or_404(session, kb_id)
            try:
                folder = WikiService(session).CreateFolder(
                    kb_id,
                    str(body.get("parent_id") or ""),
                    str(body.get("name") or ""),
                    tenant_id=_tenant_id(kb),
                )
                session.commit()
                return _ok(folder)
            except KeyError as exc:
                raise HTTPException(404, str(exc)) from exc
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc

    @router.put("/knowledgebase/{kb_id}/wiki/folders/{folder_id}")
    def update_folder(kb_id: str, folder_id: str, body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            _kb_or_404(session, kb_id)
            try:
                folder = WikiService(session).UpdateFolder(
                    kb_id,
                    folder_id,
                    name=body.get("name"),
                    parent_id=body.get("parent_id"),
                    move_parent=bool(body.get("move_parent")),
                )
                session.commit()
                return _ok(folder)
            except KeyError as exc:
                raise HTTPException(404, str(exc)) from exc
            except ValueError as exc:
                raise HTTPException(409 if "already" in str(exc) else 400, str(exc)) from exc

    @router.delete("/knowledgebase/{kb_id}/wiki/folders/{folder_id}")
    def delete_folder(kb_id: str, folder_id: str):
        with session_factory() as session:
            _kb_or_404(session, kb_id)
            try:
                WikiService(session).DeleteFolder(kb_id, folder_id)
                session.commit()
                return _ok({"id": folder_id})
            except KeyError as exc:
                raise HTTPException(404, str(exc)) from exc
            except ValueError as exc:
                raise HTTPException(409, str(exc)) from exc

    @router.put("/knowledgebase/{kb_id}/wiki/move-page")
    def move_page(kb_id: str, body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            _kb_or_404(session, kb_id)
            slug = str(body.get("slug") or "").strip()
            if not slug:
                raise HTTPException(400, "slug required")
            try:
                page = WikiService(session).MovePage(
                    kb_id, slug, str(body.get("folder_id") or "")
                )
                session.commit()
                return _ok(page)
            except KeyError as exc:
                raise HTTPException(404, str(exc)) from exc

    # —— Revisions / revert ——

    @router.get("/knowledgebase/{kb_id}/wiki/revisions/{slug:path}")
    def revisions(
        kb_id: str,
        slug: str,
        version: int | None = None,
        limit: int = 50,
        offset: int = 0,
    ):
        with session_factory() as session:
            _kb_or_404(session, kb_id)
            svc = WikiService(session)
            clean = slug.strip("/")
            try:
                if version is not None:
                    return _ok(svc.GetRevision(kb_id, clean, int(version)))
                return _ok(svc.ListRevisions(kb_id, clean, limit=limit, offset=offset))
            except KeyError as exc:
                raise HTTPException(404, str(exc)) from exc

    @router.post("/knowledgebase/{kb_id}/wiki/revert")
    def revert_page(kb_id: str, body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            _kb_or_404(session, kb_id)
            slug = str(body.get("slug") or "").strip()
            version = int(body.get("version") or 0)
            if not slug or version < 1:
                raise HTTPException(400, "slug and version required")
            try:
                page = WikiService(session).RevertPage(kb_id, slug, version)
                session.commit()
                return _ok(page)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
            except KeyError as exc:
                raise HTTPException(404, str(exc)) from exc

    # —— Index / graph / stats / search ——

    @router.get("/knowledgebase/{kb_id}/wiki/index")
    def wiki_index(
        kb_id: str,
        types: str = "",
        limit: int = 50,
        cursor: str = "",
    ):
        with session_factory() as session:
            _kb_or_404(session, kb_id)
            type_list = [t.strip() for t in types.split(",") if t.strip()] or None
            return _ok(
                WikiService(session).GetIndexView(
                    kb_id, types=type_list, limit=limit, cursor=cursor
                )
            )

    @router.get("/knowledgebase/{kb_id}/wiki/graph")
    def wiki_graph(
        kb_id: str,
        mode: str = "overview",
        center: str = "",
        depth: int = 1,
        types: str = "",
        limit: int = 500,
    ):
        with session_factory() as session:
            _kb_or_404(session, kb_id)
            type_list = [t.strip() for t in types.split(",") if t.strip()] or None
            return _ok(
                WikiService(session).GetGraph(
                    kb_id,
                    mode=mode or "overview",
                    center=center,
                    depth=depth,
                    types=type_list,
                    limit=limit,
                )
            )

    @router.get("/knowledgebase/{kb_id}/wiki/stats")
    def wiki_stats(kb_id: str):
        with session_factory() as session:
            _kb_or_404(session, kb_id)
            return _ok(WikiService(session).GetStats(kb_id))

    @router.get("/knowledgebase/{kb_id}/wiki/search")
    def wiki_search(kb_id: str, q: str = "", limit: int = 20):
        with session_factory() as session:
            _kb_or_404(session, kb_id)
            return _ok(WikiService(session).SearchPages(kb_id, q, limit=limit))

    @router.post("/knowledgebase/{kb_id}/wiki/rebuild-links")
    def rebuild_links(kb_id: str, body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            _kb_or_404(session, kb_id)
            data = WikiService(session).RebuildLinks(kb_id)
            session.commit()
            return _ok(data)

    @router.get("/knowledgebase/{kb_id}/wiki/lint")
    def wiki_lint(kb_id: str):
        with session_factory() as session:
            _kb_or_404(session, kb_id)
            from weknora.wiki.lint import run_lint

            return _ok(run_lint(session, kb_id))

    @router.post("/knowledgebase/{kb_id}/wiki/auto-fix")
    def wiki_auto_fix(kb_id: str, body: dict = Body(default_factory=dict)):
        _ = body
        with session_factory() as session:
            _kb_or_404(session, kb_id)
            from weknora.wiki.lint import auto_fix

            data = auto_fix(session, kb_id)
            session.commit()
            return _ok(data)

    # —— Issues ——

    @router.get("/knowledgebase/{kb_id}/wiki/issues")
    def list_issues(kb_id: str, slug: str = "", status: str = ""):
        with session_factory() as session:
            _kb_or_404(session, kb_id)
            return _ok(WikiService(session).ListIssues(kb_id, slug=slug, status=status))

    @router.put("/knowledgebase/{kb_id}/wiki/issues/{issue_id}/status")
    def update_issue_status(
        kb_id: str, issue_id: str, body: dict = Body(default_factory=dict)
    ):
        with session_factory() as session:
            _kb_or_404(session, kb_id)
            try:
                issue = WikiService(session).UpdateIssueStatus(
                    kb_id, issue_id, str(body.get("status") or "")
                )
                session.commit()
                return _ok(issue)
            except KeyError as exc:
                raise HTTPException(404, str(exc)) from exc
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc

    # —— 可选：管理员触发 wiki 入库 ——

    @router.post("/system/admin/runtime/documents/wiki-start")
    def wiki_start(body: dict = Body(default_factory=dict)):
        kb_id = str(body.get("kb_id") or body.get("knowledge_base_id") or "").strip()
        knowledge_id = str(body.get("knowledge_id") or "").strip()
        if not kb_id:
            raise HTTPException(400, "kb_id required")
        with session_factory() as session:
            _kb_or_404(session, kb_id)
            from weknora.wiki.ingest import enqueue_wiki_ingest
            from weknora.services.knowledge import KnowledgeService

            chat_fn = getattr(KnowledgeService, "_wiki_chat_fn", None)
            if knowledge_id:
                result = enqueue_wiki_ingest(
                    session,
                    knowledge_base_id=kb_id,
                    knowledge_id=knowledge_id,
                    process_now=True,
                    chat_fn=chat_fn,
                )
            else:
                # 没有指定文档：只标记 recover
                from weknora.wiki.ingest import recover_pending_wiki_tasks

                result = recover_pending_wiki_tasks(
                    session_factory, chat_fn=chat_fn, limit=20
                )
            session.commit()
            return _ok(result)

    app.include_router(router)

    # 启动时尽量恢复未完成的 wiki 任务
    try:
        from weknora.services.knowledge import KnowledgeService
        from weknora.wiki.ingest import recover_pending_wiki_tasks

        recover_pending_wiki_tasks(
            session_factory, chat_fn=getattr(KnowledgeService, "_wiki_chat_fn", None)
        )
    except Exception:  # noqa: BLE001
        pass
