"""WikiPageService：页面 / 目录 / 修订 / 链接 / 问题。"""

from __future__ import annotations

from typing import Any

from sqlalchemy import or_
from sqlalchemy.orm import Session

from common.models import _utcnow
from ragbase.services.kb_activity import KBActivityService
from ragbase.services.util import new_id
from ragbase.store.db import (
    RagbaseKnowledgeBase,
    RagbaseWikiFolder,
    RagbaseWikiIssue,
    RagbaseWikiPage,
    RagbaseWikiPageRevision,
    RagbaseWikiPendingOp,
)
from ragbase.wiki.links import extract_out_links, rewrite_slug_in_content
from ragbase.wiki.slug import (
    build_wiki_path,
    clean_wiki_category_path,
    is_valid_page_status,
    is_valid_page_type,
    normalize_edit_source,
    suggest_slug,
)

WIKI_MAX_REVISIONS_SOFT = 50
WIKI_MAX_REVISIONS_HARD = 200
WIKI_PRUNABLE_SOURCES = frozenset({"", "pipeline"})


class WikiConflictError(Exception):
    """乐观锁冲突。"""

    def __init__(self, current_version: int):
        self.current_version = current_version
        super().__init__(f"version conflict: current_version={current_version}")


class WikiService:
    """对齐 Ragbase WikiPageService；工具层仍用这个类名。"""

    def __init__(self, session: Session):
        self.session = session
        self.activity = KBActivityService(session)

    # ---------- 序列化 ----------

    def _page_dict(
        self,
        row: RagbaseWikiPage,
        *,
        include_in_link_titles: bool = False,
    ) -> dict[str, Any]:
        data = {
            "id": row.id,
            "tenant_id": int(getattr(row, "tenant_id", 1) or 1),
            "knowledge_base_id": row.knowledge_base_id,
            "slug": getattr(row, "slug", "") or "",
            "title": row.title,
            "page_type": getattr(row, "page_type", None) or "entity",
            "status": getattr(row, "status", None) or "published",
            "content": row.content or "",
            "summary": getattr(row, "summary", None) or "",
            "aliases": list(getattr(row, "aliases", None) or []),
            "folder_id": getattr(row, "folder_id", None) or "",
            "category_path": list(getattr(row, "category_path", None) or []),
            "wiki_path": getattr(row, "wiki_path", None) or "",
            "depth": int(getattr(row, "depth", 0) or 0),
            "sort_order": int(getattr(row, "sort_order", 0) or 0),
            "source_refs": list(getattr(row, "source_refs", None) or []),
            "chunk_refs": list(getattr(row, "chunk_refs", None) or []),
            "in_links": list(getattr(row, "in_links", None) or []),
            "out_links": list(getattr(row, "out_links", None) or []),
            "page_metadata": dict(getattr(row, "page_metadata", None) or {}),
            "version": int(getattr(row, "version", 1) or 1),
            "last_edit_source": getattr(row, "last_edit_source", None) or "",
            "last_editor_id": getattr(row, "last_editor_id", None) or "",
            "created_at": row.created_at.isoformat() if row.created_at else "",
            "updated_at": row.updated_at.isoformat() if row.updated_at else "",
        }
        if include_in_link_titles:
            titles: dict[str, str] = {}
            for slug in data["in_links"]:
                peer = self._live_page(row.knowledge_base_id, slug=slug)
                if peer is not None:
                    titles[slug] = peer.title
            data["in_link_titles"] = titles
        return data

    def _issue_dict(self, row: RagbaseWikiIssue) -> dict[str, Any]:
        desc = (getattr(row, "description", None) or "").strip()
        if not desc:
            desc = (getattr(row, "summary", None) or "").strip()
            if getattr(row, "detail", None):
                desc = (desc + "\n" + str(row.detail)).strip() if desc else str(row.detail)
        status = (row.status or "pending").strip()
        if status == "open":
            status = "pending"
        return {
            "id": row.id,
            "tenant_id": int(getattr(row, "tenant_id", 1) or 1),
            "knowledge_base_id": row.knowledge_base_id,
            "slug": getattr(row, "slug", None) or "",
            "issue_type": getattr(row, "issue_type", None) or "",
            "description": desc,
            "suspected_knowledge_ids": list(
                getattr(row, "suspected_knowledge_ids", None) or []
            ),
            "status": status,
            "reported_by": getattr(row, "reported_by", None) or "",
            "page_id": getattr(row, "page_id", None) or "",
            # 旧字段兼容
            "summary": getattr(row, "summary", None) or desc[:512],
            "detail": getattr(row, "detail", None) or "",
            "created_at": row.created_at.isoformat() if row.created_at else "",
            "updated_at": row.updated_at.isoformat() if row.updated_at else "",
        }

    def _folder_dict(self, row: RagbaseWikiFolder) -> dict[str, Any]:
        return {
            "id": row.id,
            "tenant_id": int(row.tenant_id or 1),
            "knowledge_base_id": row.knowledge_base_id,
            "parent_id": row.parent_id or "",
            "name": row.name,
            "path": row.path or "",
            "depth": int(row.depth or 0),
            "sort_order": int(row.sort_order or 0),
            "created_at": row.created_at.isoformat() if row.created_at else "",
            "updated_at": row.updated_at.isoformat() if row.updated_at else "",
        }

    def _revision_dict(self, row: RagbaseWikiPageRevision, *, with_content: bool) -> dict[str, Any]:
        data = {
            "id": row.id,
            "tenant_id": int(row.tenant_id or 1),
            "knowledge_base_id": row.knowledge_base_id,
            "page_id": row.page_id,
            "slug": row.slug,
            "version": int(row.version or 1),
            "title": row.title,
            "page_type": row.page_type,
            "status": row.status,
            "summary": row.summary or "",
            "aliases": list(row.aliases or []),
            "edit_source": row.edit_source or "",
            "editor_id": row.editor_id or "",
            "edited_at": row.edited_at.isoformat() if row.edited_at else "",
            "created_at": row.created_at.isoformat() if row.created_at else "",
        }
        if with_content:
            data["content"] = row.content or ""
        return data

    # ---------- 查找 ----------

    def _live_pages_q(self, kb_id: str = ""):
        q = self.session.query(RagbaseWikiPage).filter(RagbaseWikiPage.deleted_at.is_(None))
        if kb_id:
            q = q.filter_by(knowledge_base_id=kb_id)
        return q

    def _live_page(
        self,
        kb_id: str = "",
        *,
        page_id: str = "",
        slug: str = "",
        title: str = "",
    ) -> RagbaseWikiPage | None:
        if page_id:
            row = self.session.get(RagbaseWikiPage, page_id)
            if row is None or row.deleted_at is not None:
                return None
            return row
        q = self._live_pages_q(kb_id)
        if slug:
            return q.filter_by(slug=slug).one_or_none()
        if title:
            return q.filter_by(title=title).one_or_none()
        return None

    def _get(
        self,
        *,
        page_id: str = "",
        title: str = "",
        slug: str = "",
        knowledge_base_id: str = "",
    ) -> RagbaseWikiPage | None:
        return self._live_page(
            knowledge_base_id, page_id=page_id, slug=slug, title=title
        )

    def _apply_folder_cache(self, page: RagbaseWikiPage) -> None:
        folder_id = getattr(page, "folder_id", None) or ""
        if not folder_id:
            page.category_path = []
            page.depth = 0
        else:
            folder = self.session.get(RagbaseWikiFolder, folder_id)
            if folder is None or folder.deleted_at is not None:
                page.folder_id = ""
                page.category_path = []
                page.depth = 0
            else:
                path = [p for p in (folder.path or "").split("/") if p]
                page.category_path = path
                page.depth = len(path)
        page.wiki_path = build_wiki_path(
            getattr(page, "page_type", None) or "entity",
            list(page.category_path or []),
            page.title or "",
        )

    def _snapshot_revision(self, page: RagbaseWikiPage) -> None:
        rev = RagbaseWikiPageRevision(
            id=new_id(),
            tenant_id=int(getattr(page, "tenant_id", 1) or 1),
            knowledge_base_id=page.knowledge_base_id,
            page_id=page.id,
            slug=getattr(page, "slug", "") or "",
            version=int(getattr(page, "version", 1) or 1),
            title=page.title or "",
            page_type=getattr(page, "page_type", None) or "entity",
            status=getattr(page, "status", None) or "published",
            content=page.content or "",
            summary=getattr(page, "summary", None) or "",
            aliases=list(getattr(page, "aliases", None) or []),
            edit_source=normalize_edit_source(
                getattr(page, "last_edit_source", None) or ""
            ),
            editor_id=getattr(page, "last_editor_id", None) or "",
            edited_at=page.updated_at or _utcnow(),
        )
        self.session.add(rev)
        self.session.flush()
        self._prune_revisions(page.id)

    def _prune_revisions(self, page_id: str) -> None:
        rows = (
            self.session.query(RagbaseWikiPageRevision)
            .filter_by(page_id=page_id)
            .order_by(RagbaseWikiPageRevision.version.desc())
            .all()
        )
        if not rows:
            return
        # 硬上限：超过 200 全砍
        if len(rows) > WIKI_MAX_REVISIONS_HARD:
            for old in rows[WIKI_MAX_REVISIONS_HARD:]:
                self.session.delete(old)
            rows = rows[:WIKI_MAX_REVISIONS_HARD]
        # 软上限：pipeline/空来源超过 50 砍掉更旧的
        prunable = [r for r in rows if (r.edit_source or "") in WIKI_PRUNABLE_SOURCES]
        if len(prunable) > WIKI_MAX_REVISIONS_SOFT:
            for old in prunable[WIKI_MAX_REVISIONS_SOFT:]:
                self.session.delete(old)
        self.session.flush()

    def _refresh_links_for_page(self, page: RagbaseWikiPage) -> None:
        """根据正文刷新 out_links，并回写目标页的 in_links。"""
        new_out = extract_out_links(page.content or "")
        old_out = list(getattr(page, "out_links", None) or [])
        page.out_links = new_out
        removed = set(old_out) - set(new_out)
        added = set(new_out) - set(old_out)
        self_slug = getattr(page, "slug", "") or ""
        for slug in removed:
            peer = self._live_page(page.knowledge_base_id, slug=slug)
            if peer is None:
                continue
            links = [s for s in (peer.in_links or []) if s != self_slug]
            peer.in_links = links
        for slug in added:
            if slug == self_slug:
                continue
            peer = self._live_page(page.knowledge_base_id, slug=slug)
            if peer is None:
                continue
            links = list(peer.in_links or [])
            if self_slug and self_slug not in links:
                links.append(self_slug)
                peer.in_links = links
        self.session.flush()

    def _cascade_rename_links(self, kb_id: str, old_slug: str, new_slug: str) -> None:
        pages = self._live_pages_q(kb_id).all()
        for page in pages:
            content = page.content or ""
            new_content = rewrite_slug_in_content(content, old_slug, new_slug)
            changed = new_content != content
            in_links = list(page.in_links or [])
            out_links = list(page.out_links or [])
            if old_slug in in_links:
                in_links = [new_slug if s == old_slug else s for s in in_links]
                page.in_links = in_links
                changed = True
            if old_slug in out_links:
                out_links = [new_slug if s == old_slug else s for s in out_links]
                page.out_links = out_links
                changed = True
            if new_content != content:
                page.content = new_content
                changed = True
            if changed:
                page.updated_at = _utcnow()
        self.session.flush()

    def _record_activity(self, page: RagbaseWikiPage, action: str) -> None:
        try:
            self.activity.Record(
                tenant_id=int(getattr(page, "tenant_id", 1) or 1),
                kb_id=page.knowledge_base_id,
                action="wiki.content_changed",
                actor=getattr(page, "last_editor_id", None) or "",
                target_type="wiki",
                target_id=page.knowledge_base_id,
                details={"count": 1, "actions": {action: 1}},
            )
        except Exception:  # noqa: BLE001
            pass

    # ---------- 页面 CRUD ----------

    def ListPages(
        self,
        kb_id: str,
        *,
        page_type: str = "",
        status: str = "",
        query: str = "",
        category_path: str = "",
        category_depth: int | None = None,
        folder_id: str | None = None,
        page: int = 1,
        page_size: int = 20,
        sort_by: str = "updated_at",
        sort_order: str = "desc",
    ) -> dict[str, Any]:
        q = self._live_pages_q(kb_id)
        types = [t.strip() for t in (page_type or "").split(",") if t.strip()]
        if types:
            q = q.filter(RagbaseWikiPage.page_type.in_(types))
        if status:
            q = q.filter_by(status=status)
        if folder_id is not None:
            q = q.filter_by(folder_id=folder_id)
        if category_path:
            q = q.filter(RagbaseWikiPage.wiki_path.like(f"%{category_path}%"))
        if category_depth is not None:
            q = q.filter_by(depth=int(category_depth))
        text = (query or "").strip()
        if text:
            like = f"%{text}%"
            q = q.filter(
                or_(
                    RagbaseWikiPage.title.like(like),
                    RagbaseWikiPage.slug.like(like),
                    RagbaseWikiPage.summary.like(like),
                    RagbaseWikiPage.content.like(like),
                )
            )
        total = q.count()
        page = max(1, int(page or 1))
        page_size = max(1, min(int(page_size or 20), 200))
        sort_col = {
            "updated_at": RagbaseWikiPage.updated_at,
            "created_at": RagbaseWikiPage.created_at,
            "title": RagbaseWikiPage.title,
            "slug": RagbaseWikiPage.slug,
            "wiki_path": RagbaseWikiPage.wiki_path,
            "sort_order": RagbaseWikiPage.sort_order,
        }.get(sort_by or "updated_at", RagbaseWikiPage.updated_at)
        if (sort_order or "desc").lower() == "asc":
            q = q.order_by(sort_col.asc())
        else:
            q = q.order_by(sort_col.desc())
        rows = q.offset((page - 1) * page_size).limit(page_size).all()
        total_pages = (total + page_size - 1) // page_size if page_size else 0
        return {
            "pages": [self._page_dict(r) for r in rows],
            "total": total,
            "page": page,
            "page_size": page_size,
            "total_pages": total_pages,
        }

    def GetPageBySlug(self, kb_id: str, slug: str) -> dict[str, Any] | None:
        row = self._live_page(kb_id, slug=slug)
        if row is None:
            return None
        return self._page_dict(row, include_in_link_titles=True)

    def CreatePage(
        self,
        kb_id: str,
        data: dict[str, Any],
        *,
        edit_source: str = "user",
        editor_id: str = "",
        tenant_id: int = 1,
        record_activity: bool = True,
    ) -> dict[str, Any]:
        title = str(data.get("title") or "").strip()
        page_type = str(data.get("page_type") or "entity").strip() or "entity"
        if not is_valid_page_type(page_type):
            raise ValueError(f"invalid page_type: {page_type}")
        status = str(data.get("status") or "published").strip() or "published"
        if not is_valid_page_status(status):
            raise ValueError(f"invalid status: {status}")
        slug = suggest_slug(
            title=title,
            page_type=page_type,
            slug=str(data.get("slug") or ""),
        )
        if not slug:
            raise ValueError("slug required")
        if self._live_page(kb_id, slug=slug) is not None:
            raise ValueError(f"slug already exists: {slug}")
        if not title:
            title = slug.rsplit("/", 1)[-1]
        row = RagbaseWikiPage(
            id=new_id(),
            tenant_id=int(tenant_id or 1),
            knowledge_base_id=kb_id,
            slug=slug,
            title=title,
            page_type=page_type,
            status=status,
            content=str(data.get("content") or ""),
            summary=str(data.get("summary") or ""),
            aliases=list(data.get("aliases") or []),
            folder_id=str(data.get("folder_id") or ""),
            source_refs=list(data.get("source_refs") or []),
            chunk_refs=list(data.get("chunk_refs") or []),
            in_links=[],
            out_links=[],
            page_metadata=dict(data.get("page_metadata") or {}),
            version=1,
            last_edit_source=normalize_edit_source(edit_source),
            last_editor_id=editor_id or "",
        )
        if data.get("category_path"):
            row.category_path = clean_wiki_category_path(
                [str(x) for x in data.get("category_path") or []]
            )
            row.depth = len(row.category_path or [])
        self._apply_folder_cache(row)
        self.session.add(row)
        self.session.flush()
        self._refresh_links_for_page(row)
        if record_activity:
            self._record_activity(row, "manual_create")
        return self._page_dict(row)

    def UpdatePage(
        self,
        kb_id: str,
        slug: str,
        data: dict[str, Any],
        *,
        edit_source: str = "user",
        editor_id: str = "",
        record_activity: bool = True,
    ) -> dict[str, Any]:
        row = self._live_page(kb_id, slug=slug)
        if row is None:
            raise KeyError("wiki page not found")
        expected = data.get("version")
        if expected is not None and int(expected) > 0:
            if int(row.version or 1) != int(expected):
                raise WikiConflictError(int(row.version or 1))

        content_fields = ("title", "content", "summary", "page_type", "status", "aliases")
        changing = False
        for field in content_fields:
            if field not in data or data[field] is None:
                continue
            if field == "page_type" and not is_valid_page_type(str(data[field])):
                raise ValueError(f"invalid page_type: {data[field]}")
            if field == "status" and not is_valid_page_status(str(data[field])):
                raise ValueError(f"invalid status: {data[field]}")
            new_val = data[field]
            old_val = getattr(row, field)
            if field == "aliases":
                old_val = list(old_val or [])
                new_val = list(new_val or [])
            if old_val != new_val:
                changing = True
                break

        if changing:
            self._snapshot_revision(row)
            if "title" in data and data["title"] is not None:
                row.title = str(data["title"])
            if "content" in data and data["content"] is not None:
                row.content = str(data["content"])
            if "summary" in data and data["summary"] is not None:
                row.summary = str(data["summary"])
            if "page_type" in data and data["page_type"] is not None:
                row.page_type = str(data["page_type"])
            if "status" in data and data["status"] is not None:
                row.status = str(data["status"])
            if "aliases" in data and data["aliases"] is not None:
                row.aliases = list(data["aliases"] or [])
            row.version = int(row.version or 1) + 1
            row.last_edit_source = normalize_edit_source(edit_source)
            row.last_editor_id = editor_id or ""
            self._apply_folder_cache(row)
            row.updated_at = _utcnow()
            self.session.flush()
            self._refresh_links_for_page(row)
            if record_activity:
                self._record_activity(row, "manual_update")
        return self._page_dict(row)

    def DeletePage(
        self,
        *,
        page_id: str = "",
        title: str = "",
        slug: str = "",
        knowledge_base_id: str = "",
        record_activity: bool = True,
    ) -> dict[str, Any]:
        row = self._get(
            page_id=page_id,
            title=title,
            slug=slug,
            knowledge_base_id=knowledge_base_id,
        )
        if row is None:
            raise KeyError("wiki page not found")
        payload = self._page_dict(row)
        self_slug = getattr(row, "slug", "") or ""
        # 清别人出链/入链里对本页的引用，并把正文里的 [[slug]] 还原成纯文本
        if self_slug:
            import re as _re

            link_re = _re.compile(
                r"\[\[" + _re.escape(self_slug) + r"(?:\|([^\]]+))?\]\]"
            )
            peers = self._live_pages_q(row.knowledge_base_id).all()
            for peer in peers:
                if peer.id == row.id:
                    continue
                peer.in_links = [s for s in (peer.in_links or []) if s != self_slug]
                peer.out_links = [s for s in (peer.out_links or []) if s != self_slug]
                if peer.content and self_slug in (peer.content or ""):

                    def _strip(m: _re.Match[str]) -> str:
                        return m.group(1) if m.group(1) is not None else self_slug

                    peer.content = link_re.sub(_strip, peer.content or "")
                    peer.updated_at = _utcnow()
        row.deleted_at = _utcnow()
        row.updated_at = _utcnow()
        self.session.query(RagbaseWikiIssue).filter_by(page_id=row.id).update(
            {"deleted_at": _utcnow()}, synchronize_session=False
        )
        if self_slug:
            self.session.query(RagbaseWikiIssue).filter_by(
                knowledge_base_id=row.knowledge_base_id, slug=self_slug
            ).update({"deleted_at": _utcnow()}, synchronize_session=False)
        self.session.flush()
        if record_activity:
            self._record_activity(row, "manual_delete")
        return payload

    def UpsertPageBySlug(
        self,
        *,
        knowledge_base_id: str,
        slug: str,
        title: str,
        content: str,
        summary: str = "",
        page_type: str = "entity",
        aliases: list[str] | None = None,
        source_refs: list[str] | None = None,
        edit_source: str = "pipeline",
        editor_id: str = "",
        tenant_id: int = 1,
    ) -> dict[str, Any]:
        existing = self._live_page(knowledge_base_id, slug=slug)
        if existing is None:
            return self.CreatePage(
                knowledge_base_id,
                {
                    "slug": slug,
                    "title": title,
                    "content": content,
                    "summary": summary,
                    "page_type": page_type,
                    "aliases": aliases or [],
                    "source_refs": source_refs or [],
                },
                edit_source=edit_source,
                editor_id=editor_id,
                tenant_id=tenant_id,
                record_activity=False,
            )
        return self.UpdatePage(
            knowledge_base_id,
            slug,
            {
                "title": title,
                "content": content,
                "summary": summary,
                "page_type": page_type,
                "aliases": aliases if aliases is not None else None,
            },
            edit_source=edit_source,
            editor_id=editor_id,
            record_activity=False,
        )

    # ---------- 工具兼容入口 ----------

    def Search(
        self, query: str, *, knowledge_base_id: str = "", limit: int = 20
    ) -> list[dict[str, Any]]:
        return self.SearchPages(knowledge_base_id, query, limit=limit)

    def SearchPages(self, kb_id: str, query: str, *, limit: int = 20) -> list[dict[str, Any]]:
        q = self._live_pages_q(kb_id)
        text = (query or "").strip()
        if text:
            like = f"%{text}%"
            # aliases 存在 JSON 里，用字符串模糊匹配
            q = q.filter(
                or_(
                    RagbaseWikiPage.title.like(like),
                    RagbaseWikiPage.slug.like(like),
                    RagbaseWikiPage.summary.like(like),
                    RagbaseWikiPage.content.like(like),
                )
            )
        rows = q.order_by(RagbaseWikiPage.updated_at.desc()).limit(
            max(1, min(int(limit or 20), 100))
        ).all()
        return [self._page_dict(r) for r in rows]

    def ReadPage(
        self,
        *,
        page_id: str = "",
        title: str = "",
        slug: str = "",
        knowledge_base_id: str = "",
    ) -> dict[str, Any]:
        row = self._get(
            page_id=page_id,
            title=title,
            slug=slug,
            knowledge_base_id=knowledge_base_id,
        )
        if row is None:
            raise KeyError("wiki page not found")
        return self._page_dict(row)

    def WritePage(
        self,
        *,
        title: str = "",
        content: str = "",
        knowledge_base_id: str = "",
        page_id: str = "",
        slug: str = "",
        page_type: str = "",
        summary: str = "",
        aliases: list[str] | None = None,
        edit_source: str = "agent",
        editor_id: str = "",
    ) -> dict[str, Any]:
        title = (title or "").strip()
        page_type = (page_type or "").strip() or "entity"
        if not is_valid_page_type(page_type):
            page_type = "entity"
        slug = suggest_slug(title=title, page_type=page_type, slug=slug)

        row = None
        if page_id:
            row = self._live_page(page_id=page_id)
        if row is None and slug and knowledge_base_id:
            row = self._live_page(knowledge_base_id, slug=slug)
        if row is None and title and knowledge_base_id:
            row = self._live_page(knowledge_base_id, title=title)

        if row is None:
            if not title and not slug:
                raise ValueError("title or slug required")
            return self.CreatePage(
                knowledge_base_id,
                {
                    "slug": slug,
                    "title": title or slug,
                    "content": content or "",
                    "summary": summary or "",
                    "page_type": page_type,
                    "aliases": aliases or [],
                },
                edit_source=edit_source,
                editor_id=editor_id,
                record_activity=False,
            )

        payload: dict[str, Any] = {
            "content": content if content is not None else row.content,
        }
        if title:
            payload["title"] = title
        if summary:
            payload["summary"] = summary
        if page_type:
            payload["page_type"] = page_type
        if aliases is not None:
            payload["aliases"] = aliases
        # 若 slug 变了：走 rename
        old_slug = getattr(row, "slug", "") or ""
        if slug and old_slug and slug != old_slug:
            self.RenamePage(
                page_id=row.id,
                knowledge_base_id=knowledge_base_id,
                new_slug=slug,
                new_title=title or None,
            )
            row = self._live_page(knowledge_base_id, slug=slug) or row
        return self.UpdatePage(
            row.knowledge_base_id,
            getattr(row, "slug", "") or slug,
            payload,
            edit_source=edit_source,
            editor_id=editor_id,
            record_activity=False,
        )

    def ReplaceText(
        self,
        *,
        page_id: str = "",
        title: str = "",
        slug: str = "",
        knowledge_base_id: str = "",
        old_text: str = "",
        new_text: str = "",
    ) -> dict[str, Any]:
        row = self._get(
            page_id=page_id,
            title=title,
            slug=slug,
            knowledge_base_id=knowledge_base_id,
        )
        if row is None:
            raise KeyError("wiki page not found")
        if not old_text:
            raise ValueError("old_text required")
        if old_text not in (row.content or ""):
            raise ValueError("old_text not found in page")
        new_content = (row.content or "").replace(old_text, new_text or "", 1)
        return self.UpdatePage(
            row.knowledge_base_id,
            row.slug,
            {"content": new_content},
            edit_source="agent",
            record_activity=False,
        )

    def RenamePage(
        self,
        *,
        page_id: str = "",
        title: str = "",
        slug: str = "",
        new_title: str | None = None,
        new_slug: str = "",
        knowledge_base_id: str = "",
    ) -> dict[str, Any]:
        row = self._get(
            page_id=page_id,
            title=title,
            slug=slug,
            knowledge_base_id=knowledge_base_id,
        )
        if row is None:
            raise KeyError("wiki page not found")
        old_slug = getattr(row, "slug", "") or ""
        target_slug = (new_slug or "").strip()
        if target_slug:
            target_slug = suggest_slug(
                title=new_title or row.title,
                page_type=row.page_type or "entity",
                slug=target_slug,
            )
            if target_slug != old_slug:
                clash = self._live_page(row.knowledge_base_id, slug=target_slug)
                if clash is not None and clash.id != row.id:
                    raise ValueError(f"slug already exists: {target_slug}")
                self._snapshot_revision(row)
                row.slug = target_slug
                if new_title:
                    row.title = str(new_title).strip()
                row.version = int(row.version or 1) + 1
                row.last_edit_source = "agent"
                self._apply_folder_cache(row)
                row.updated_at = _utcnow()
                self.session.flush()
                self._cascade_rename_links(row.knowledge_base_id, old_slug, target_slug)
                return self._page_dict(row)
        if new_title is not None:
            nt = str(new_title).strip()
            if not nt:
                raise ValueError("new_title required")
            return self.UpdatePage(
                row.knowledge_base_id,
                row.slug,
                {"title": nt},
                edit_source="agent",
                record_activity=False,
            )
        raise ValueError("new_slug or new_title required")

    # ---------- 目录 ----------

    def ListFolders(
        self, kb_id: str, parent_id: str = "", page_types: list[str] | None = None
    ) -> dict[str, Any]:
        parent_id = parent_id or ""
        folders = (
            self.session.query(RagbaseWikiFolder)
            .filter_by(knowledge_base_id=kb_id, parent_id=parent_id)
            .filter(RagbaseWikiFolder.deleted_at.is_(None))
            .order_by(RagbaseWikiFolder.sort_order.asc(), RagbaseWikiFolder.name.asc())
            .all()
        )
        types = [t for t in (page_types or []) if t]
        nodes = []
        for f in folders:
            page_q = self._live_pages_q(kb_id).filter_by(folder_id=f.id)
            if types:
                page_q = page_q.filter(RagbaseWikiPage.page_type.in_(types))
            page_count = page_q.count()
            # 子树里是否还有该类型页面（含后代）
            if types and page_count == 0:
                # 后代目录是否有匹配页面
                descendant_ids = self._descendant_folder_ids(kb_id, f.id)
                if descendant_ids:
                    dq = (
                        self._live_pages_q(kb_id)
                        .filter(RagbaseWikiPage.folder_id.in_(descendant_ids))
                        .filter(RagbaseWikiPage.page_type.in_(types))
                    )
                    page_count = dq.count()
                # 完全空的目录仍然返回（方便摆骨架）
                child_exists = (
                    self.session.query(RagbaseWikiFolder.id)
                    .filter_by(knowledge_base_id=kb_id, parent_id=f.id)
                    .filter(RagbaseWikiFolder.deleted_at.is_(None))
                    .first()
                    is not None
                )
                any_page = (
                    self._live_pages_q(kb_id)
                    .filter(
                        RagbaseWikiPage.folder_id.in_([f.id] + descendant_ids)
                        if descendant_ids
                        else RagbaseWikiPage.folder_id == f.id
                    )
                    .first()
                    is not None
                )
                if page_count == 0 and any_page:
                    # 有页面但类型不匹配 → 隐藏
                    continue
                _ = child_exists  # 空目录照样显示
            has_children = (
                self.session.query(RagbaseWikiFolder.id)
                .filter_by(knowledge_base_id=kb_id, parent_id=f.id)
                .filter(RagbaseWikiFolder.deleted_at.is_(None))
                .first()
                is not None
            )
            node = self._folder_dict(f)
            node["page_count"] = int(page_count)
            node["has_children"] = bool(has_children)
            nodes.append(node)
        return {"parent_id": parent_id, "folders": nodes}

    def _descendant_folder_ids(self, kb_id: str, folder_id: str) -> list[str]:
        ids: list[str] = []
        frontier = [folder_id]
        while frontier:
            kids = (
                self.session.query(RagbaseWikiFolder)
                .filter_by(knowledge_base_id=kb_id)
                .filter(RagbaseWikiFolder.parent_id.in_(frontier))
                .filter(RagbaseWikiFolder.deleted_at.is_(None))
                .all()
            )
            frontier = [k.id for k in kids]
            ids.extend(frontier)
        return ids

    def CreateFolder(
        self, kb_id: str, parent_id: str, name: str, *, tenant_id: int = 1
    ) -> dict[str, Any]:
        name = (name or "").strip()
        if not name:
            raise ValueError("folder name required")
        if "/" in name or "／" in name:
            raise ValueError("folder name must not contain /")
        parent_id = parent_id or ""
        parent_path = ""
        depth = 0
        if parent_id:
            parent = self.session.get(RagbaseWikiFolder, parent_id)
            if parent is None or parent.deleted_at is not None:
                raise KeyError("parent folder not found")
            parent_path = parent.path or parent.name
            depth = int(parent.depth or 0) + 1
        path = f"{parent_path}/{name}" if parent_path else name
        # 同级重名
        clash = (
            self.session.query(RagbaseWikiFolder)
            .filter_by(knowledge_base_id=kb_id, parent_id=parent_id, name=name)
            .filter(RagbaseWikiFolder.deleted_at.is_(None))
            .one_or_none()
        )
        if clash is not None:
            raise ValueError("folder already exists")
        row = RagbaseWikiFolder(
            id=new_id(),
            tenant_id=int(tenant_id or 1),
            knowledge_base_id=kb_id,
            parent_id=parent_id,
            name=name,
            path=path,
            depth=depth,
        )
        self.session.add(row)
        self.session.flush()
        return self._folder_dict(row)

    def UpdateFolder(
        self,
        kb_id: str,
        folder_id: str,
        *,
        name: str | None = None,
        parent_id: str | None = None,
        move_parent: bool = False,
    ) -> dict[str, Any]:
        row = self.session.get(RagbaseWikiFolder, folder_id)
        if row is None or row.deleted_at is not None or row.knowledge_base_id != kb_id:
            raise KeyError("folder not found")
        if name is not None and name.strip():
            new_name = name.strip()
            if "/" in new_name:
                raise ValueError("folder name must not contain /")
            row.name = new_name
        if move_parent:
            new_parent = (parent_id or "").strip()
            if new_parent == row.id:
                raise ValueError("cannot parent to self")
            if new_parent:
                parent = self.session.get(RagbaseWikiFolder, new_parent)
                if parent is None or parent.deleted_at is not None:
                    raise KeyError("parent folder not found")
                if row.id in self._descendant_folder_ids(kb_id, new_parent) or new_parent in self._descendant_folder_ids(
                    kb_id, row.id
                ):
                    raise ValueError("cannot move folder into its descendant")
            row.parent_id = new_parent
        self._recompute_folder_paths(kb_id, row)
        row.updated_at = _utcnow()
        self.session.flush()
        # 刷新该目录及子孙下页面的 category_path
        affected = [row.id] + self._descendant_folder_ids(kb_id, row.id)
        pages = self._live_pages_q(kb_id).filter(RagbaseWikiPage.folder_id.in_(affected)).all()
        for page in pages:
            self._apply_folder_cache(page)
            page.updated_at = _utcnow()
        self.session.flush()
        return self._folder_dict(row)

    def _recompute_folder_paths(self, kb_id: str, folder: RagbaseWikiFolder) -> None:
        if not folder.parent_id:
            folder.path = folder.name
            folder.depth = 0
        else:
            parent = self.session.get(RagbaseWikiFolder, folder.parent_id)
            if parent is None:
                folder.path = folder.name
                folder.depth = 0
            else:
                folder.path = f"{parent.path}/{folder.name}" if parent.path else folder.name
                folder.depth = int(parent.depth or 0) + 1
        for child in (
            self.session.query(RagbaseWikiFolder)
            .filter_by(knowledge_base_id=kb_id, parent_id=folder.id)
            .filter(RagbaseWikiFolder.deleted_at.is_(None))
            .all()
        ):
            self._recompute_folder_paths(kb_id, child)

    def DeleteFolder(self, kb_id: str, folder_id: str) -> None:
        row = self.session.get(RagbaseWikiFolder, folder_id)
        if row is None or row.deleted_at is not None or row.knowledge_base_id != kb_id:
            raise KeyError("folder not found")
        has_child = (
            self.session.query(RagbaseWikiFolder.id)
            .filter_by(knowledge_base_id=kb_id, parent_id=folder_id)
            .filter(RagbaseWikiFolder.deleted_at.is_(None))
            .first()
        )
        has_page = (
            self._live_pages_q(kb_id).filter_by(folder_id=folder_id).first()
        )
        if has_child or has_page:
            raise ValueError("folder is not empty")
        row.deleted_at = _utcnow()
        row.updated_at = _utcnow()
        self.session.flush()

    def MovePage(self, kb_id: str, slug: str, folder_id: str) -> dict[str, Any]:
        row = self._live_page(kb_id, slug=slug)
        if row is None:
            raise KeyError("wiki page not found")
        folder_id = folder_id or ""
        if folder_id:
            folder = self.session.get(RagbaseWikiFolder, folder_id)
            if folder is None or folder.deleted_at is not None:
                raise KeyError("folder not found")
        row.folder_id = folder_id
        self._apply_folder_cache(row)
        row.updated_at = _utcnow()
        self.session.flush()
        return self._page_dict(row)

    def PruneEmptyFolders(self, kb_id: str) -> int:
        """删掉既无页面也无子目录的空文件夹（自底向上）。"""
        removed = 0
        folders = (
            self.session.query(RagbaseWikiFolder)
            .filter_by(knowledge_base_id=kb_id)
            .filter(RagbaseWikiFolder.deleted_at.is_(None))
            .order_by(RagbaseWikiFolder.depth.desc())
            .all()
        )
        for f in folders:
            try:
                self.DeleteFolder(kb_id, f.id)
                removed += 1
            except ValueError:
                continue
            except KeyError:
                continue
        return removed

    # ---------- 修订 / 回滚 ----------

    def ListRevisions(
        self, kb_id: str, slug: str, *, limit: int = 50, offset: int = 0
    ) -> dict[str, Any]:
        page = self._live_page(kb_id, slug=slug)
        if page is None:
            raise KeyError("wiki page not found")
        q = (
            self.session.query(RagbaseWikiPageRevision)
            .filter_by(page_id=page.id)
            .order_by(RagbaseWikiPageRevision.version.desc())
        )
        total = q.count()
        limit = max(1, min(int(limit or 50), 200))
        offset = max(0, int(offset or 0))
        rows = q.offset(offset).limit(limit).all()
        return {
            "revisions": [self._revision_dict(r, with_content=False) for r in rows],
            "total": total,
            "current_version": int(page.version or 1),
        }

    def GetRevision(self, kb_id: str, slug: str, version: int) -> dict[str, Any]:
        page = self._live_page(kb_id, slug=slug)
        if page is None:
            raise KeyError("wiki page not found")
        row = (
            self.session.query(RagbaseWikiPageRevision)
            .filter_by(page_id=page.id, version=int(version))
            .one_or_none()
        )
        if row is None:
            raise KeyError("revision not found")
        return self._revision_dict(row, with_content=True)

    def RevertPage(
        self, kb_id: str, slug: str, version: int, *, editor_id: str = ""
    ) -> dict[str, Any]:
        page = self._live_page(kb_id, slug=slug)
        if page is None:
            raise KeyError("wiki page not found")
        if int(version) == int(page.version or 1):
            raise ValueError("cannot revert to current version")
        rev = (
            self.session.query(RagbaseWikiPageRevision)
            .filter_by(page_id=page.id, version=int(version))
            .one_or_none()
        )
        if rev is None:
            raise KeyError("revision not found")
        return self.UpdatePage(
            kb_id,
            slug,
            {
                "title": rev.title,
                "content": rev.content,
                "summary": rev.summary,
                "page_type": rev.page_type,
                "status": rev.status,
                "aliases": list(rev.aliases or []),
            },
            edit_source="revert",
            editor_id=editor_id,
            record_activity=True,
        )

    # ---------- Index / Graph / Stats / Links ----------

    def GetIndexView(
        self,
        kb_id: str,
        *,
        types: list[str] | None = None,
        limit: int = 50,
        cursor: str = "",
    ) -> dict[str, Any]:
        index_page = self._live_page(kb_id, slug="index")
        intro = (index_page.content if index_page else "") or ""
        version = int(index_page.version or 1) if index_page else 1
        wanted = types or ["summary", "entity", "concept", "synthesis", "comparison"]
        limit = max(1, min(int(limit or 50), 200))
        # cursor: type:offset 或纯数字（所有类型共用偏移）
        offsets: dict[str, int] = {}
        if cursor:
            for part in cursor.split(","):
                if ":" in part:
                    t, off = part.split(":", 1)
                    try:
                        offsets[t] = int(off)
                    except ValueError:
                        pass
                else:
                    try:
                        base = int(part)
                        for t in wanted:
                            offsets[t] = base
                    except ValueError:
                        pass
        groups = []
        for t in wanted:
            q = self._live_pages_q(kb_id).filter_by(page_type=t)
            total = q.count()
            off = offsets.get(t, 0)
            rows = (
                q.order_by(RagbaseWikiPage.wiki_path.asc(), RagbaseWikiPage.title.asc())
                .offset(off)
                .limit(limit)
                .all()
            )
            items = [
                {
                    "slug": r.slug,
                    "title": r.title,
                    "summary": r.summary or "",
                    "category_path": list(r.category_path or []),
                    "wiki_path": r.wiki_path or "",
                    "depth": int(r.depth or 0),
                    "sort_order": int(r.sort_order or 0),
                }
                for r in rows
            ]
            next_off = off + len(items)
            group = {
                "type": t,
                "total": total,
                "items": items,
            }
            if next_off < total:
                group["next_cursor"] = f"{t}:{next_off}"
            groups.append(group)
        return {"intro": intro, "version": version, "groups": groups}

    def GetGraph(
        self,
        kb_id: str,
        *,
        mode: str = "overview",
        center: str = "",
        depth: int = 1,
        types: list[str] | None = None,
        limit: int = 500,
    ) -> dict[str, Any]:
        q = self._live_pages_q(kb_id)
        if types:
            q = q.filter(RagbaseWikiPage.page_type.in_(types))
        pages = q.all()
        by_slug = {p.slug: p for p in pages if p.slug}
        limit = int(limit or 500)
        if limit <= 0:
            limit = len(pages)

        if mode == "ego" and center:
            depth = max(1, min(int(depth or 1), 3))
            keep = {center}
            frontier = {center}
            for _ in range(depth):
                nxt: set[str] = set()
                for s in frontier:
                    p = by_slug.get(s)
                    if p is None:
                        continue
                    for x in list(p.out_links or []) + list(p.in_links or []):
                        if x in by_slug and x not in keep:
                            nxt.add(x)
                keep |= nxt
                frontier = nxt
            selected = [by_slug[s] for s in keep if s in by_slug]
            familiar = {center}
        else:
            # overview：按链接数取 top-N
            scored = sorted(
                pages,
                key=lambda p: len(p.in_links or []) + len(p.out_links or []),
                reverse=True,
            )
            selected = scored[:limit]
            familiar = set()

        selected_slugs = {p.slug for p in selected}
        nodes = []
        edges = []
        seen_edge: set[tuple[str, str]] = set()
        for p in selected:
            link_count = len(p.in_links or []) + len(p.out_links or [])
            node = {
                "slug": p.slug,
                "title": p.title,
                "page_type": p.page_type or "entity",
                "link_count": link_count,
            }
            if mode == "ego":
                node["familiar"] = p.slug in familiar
            nodes.append(node)
            for tgt in p.out_links or []:
                if tgt not in selected_slugs:
                    continue
                key = (p.slug, tgt)
                if key in seen_edge:
                    continue
                seen_edge.add(key)
                edges.append({"source": p.slug, "target": tgt})
        truncated = len(pages) > len(selected)
        meta: dict[str, Any] = {
            "mode": mode or "overview",
            "total": len(pages),
            "returned": len(nodes),
            "truncated": truncated,
        }
        if mode == "ego":
            meta["center"] = center
            meta["depth"] = depth
            meta["familiar_count"] = len(familiar)
        return {"nodes": nodes, "edges": edges, "meta": meta}

    def GetStats(self, kb_id: str) -> dict[str, Any]:
        pages = self._live_pages_q(kb_id).all()
        pages_by_type: dict[str, int] = {}
        total_links = 0
        orphans = 0
        for p in pages:
            pt = p.page_type or "entity"
            pages_by_type[pt] = pages_by_type.get(pt, 0) + 1
            total_links += len(p.out_links or [])
            if not (p.in_links or []) and not (p.out_links or []):
                orphans += 1
        recent = sorted(pages, key=lambda x: x.updated_at or _utcnow(), reverse=True)[:10]
        pending_tasks = (
            self.session.query(RagbaseWikiPendingOp)
            .filter_by(knowledge_base_id=kb_id)
            .filter(RagbaseWikiPendingOp.status.in_(["pending", "processing"]))
            .count()
        )
        pending_issues = (
            self.session.query(RagbaseWikiIssue)
            .filter_by(knowledge_base_id=kb_id)
            .filter(RagbaseWikiIssue.deleted_at.is_(None))
            .filter(RagbaseWikiIssue.status.in_(["pending", "open"]))
            .count()
        )
        return {
            "total_pages": len(pages),
            "pages_by_type": pages_by_type,
            "total_links": total_links,
            "orphan_count": orphans,
            "recent_updates": [self._page_dict(p) for p in recent],
            "pending_tasks": pending_tasks,
            "pending_issues": pending_issues,
            "is_active": pending_tasks > 0,
        }

    def RebuildLinks(self, kb_id: str) -> dict[str, Any]:
        pages = self._live_pages_q(kb_id).all()
        # 先清空 in_links，再按正文重建
        for p in pages:
            p.out_links = extract_out_links(p.content or "")
            p.in_links = []
        by_slug = {p.slug: p for p in pages if p.slug}
        for p in pages:
            for tgt in p.out_links or []:
                peer = by_slug.get(tgt)
                if peer is None:
                    continue
                links = list(peer.in_links or [])
                if p.slug and p.slug not in links:
                    links.append(p.slug)
                    peer.in_links = links
        self.session.flush()
        return {"pages": len(pages)}

    # ---------- Issues ----------

    def FlagIssue(
        self,
        *,
        page_id: str = "",
        title: str = "",
        slug: str = "",
        knowledge_base_id: str = "",
        summary: str = "",
        detail: str = "",
        issue_type: str = "",
        description: str = "",
        reported_by: str = "agent",
        suspected_knowledge_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        page = self._get(
            page_id=page_id,
            title=title,
            slug=slug,
            knowledge_base_id=knowledge_base_id,
        )
        desc = (description or detail or summary or "").strip() or "issue"
        issue_slug = slug
        kb_id = knowledge_base_id
        pid = page_id
        if page is not None:
            issue_slug = getattr(page, "slug", "") or issue_slug
            kb_id = page.knowledge_base_id
            pid = page.id
        if not issue_slug and page is None:
            raise KeyError("wiki page not found")
        issue = RagbaseWikiIssue(
            id=new_id(),
            tenant_id=int(getattr(page, "tenant_id", 1) or 1) if page else 1,
            knowledge_base_id=kb_id or "",
            slug=issue_slug or "",
            issue_type=(issue_type or "general").strip() or "general",
            description=desc,
            suspected_knowledge_ids=list(suspected_knowledge_ids or []),
            status="pending",
            reported_by=reported_by or "agent",
            page_id=pid or "",
            summary=(summary or desc)[:512],
            detail=detail or "",
        )
        self.session.add(issue)
        self.session.flush()
        return self._issue_dict(issue)

    def ListIssues(
        self, kb_id: str, *, slug: str = "", status: str = ""
    ) -> list[dict[str, Any]]:
        q = (
            self.session.query(RagbaseWikiIssue)
            .filter_by(knowledge_base_id=kb_id)
            .filter(RagbaseWikiIssue.deleted_at.is_(None))
        )
        if slug:
            q = q.filter_by(slug=slug)
        if status:
            want = "pending" if status == "open" else status
            if want == "pending":
                q = q.filter(RagbaseWikiIssue.status.in_(["pending", "open"]))
            else:
                q = q.filter_by(status=want)
        rows = q.order_by(RagbaseWikiIssue.updated_at.desc()).all()
        return [self._issue_dict(r) for r in rows]

    def ReadIssue(self, issue_id: str) -> dict[str, Any]:
        row = self.session.get(RagbaseWikiIssue, issue_id)
        if row is None or row.deleted_at is not None:
            raise KeyError("wiki issue not found")
        return self._issue_dict(row)

    def UpdateIssue(
        self, issue_id: str, *, status: str = "", detail: str = "", description: str = ""
    ) -> dict[str, Any]:
        row = self.session.get(RagbaseWikiIssue, issue_id)
        if row is None or row.deleted_at is not None:
            raise KeyError("wiki issue not found")
        if status:
            st = status.strip()
            if st == "open":
                st = "pending"
            if st not in {"pending", "ignored", "resolved"}:
                raise ValueError(f"invalid issue status: {status}")
            row.status = st
        if description:
            row.description = description
        if detail:
            row.detail = detail
        row.updated_at = _utcnow()
        self.session.flush()
        return self._issue_dict(row)

    def UpdateIssueStatus(self, kb_id: str, issue_id: str, status: str) -> dict[str, Any]:
        row = self.session.get(RagbaseWikiIssue, issue_id)
        if row is None or row.deleted_at is not None or row.knowledge_base_id != kb_id:
            raise KeyError("wiki issue not found")
        return self.UpdateIssue(issue_id, status=status)

    def EnsureKb(self, kb_id: str) -> RagbaseKnowledgeBase:
        kb = self.session.get(RagbaseKnowledgeBase, kb_id)
        if kb is None or kb.deleted_at is not None:
            raise KeyError("knowledge base not found")
        return kb
