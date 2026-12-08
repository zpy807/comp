"""Wiki 质量检查与自动修复，对齐 wiki_lint.go。"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from ragbase.store.db import RagbaseKnowledge, RagbaseWikiPage
from ragbase.wiki.links import extract_out_links


def run_lint(session: Session, kb_id: str) -> dict[str, Any]:
    from ragbase.services.wiki import WikiService

    svc = WikiService(session)
    pages = (
        session.query(RagbaseWikiPage)
        .filter_by(knowledge_base_id=kb_id)
        .filter(RagbaseWikiPage.deleted_at.is_(None))
        .all()
    )
    slug_set = {
        (getattr(p, "slug", None) or "")
        for p in pages
        if (getattr(p, "slug", None) or "") and (getattr(p, "status", None) or "") != "archived"
    }
    issues: list[dict[str, Any]] = []
    health = 100

    for page in pages:
        slug = getattr(page, "slug", "") or ""
        title = page.title or slug
        page_type = getattr(page, "page_type", None) or "entity"
        if page_type == "index":
            continue
        in_links = list(getattr(page, "in_links", None) or [])
        if not in_links:
            issues.append(
                {
                    "type": "orphan_page",
                    "severity": "warning",
                    "page_slug": slug,
                    "description": f"Page '{title}' has no inbound links — it's disconnected from the wiki",
                    "auto_fixable": False,
                }
            )
            health = max(0, health - 2)

        for out in extract_out_links(page.content or ""):
            if out and out not in slug_set:
                issues.append(
                    {
                        "type": "broken_link",
                        "severity": "error",
                        "page_slug": slug,
                        "target_slug": out,
                        "description": f"Page '{title}' links to [[{out}]] which does not exist",
                        "auto_fixable": True,
                    }
                )
                health = max(0, health - 5)

        content = (page.content or "").strip()
        if len(content) < 50:
            issues.append(
                {
                    "type": "empty_content",
                    "severity": "warning",
                    "page_slug": slug,
                    "description": f"Page '{title}' has very little content ({len(content)} chars)",
                    "auto_fixable": True,
                }
            )
            health = max(0, health - 1)

        for ref in getattr(page, "source_refs", None) or []:
            kid = str(ref).split("|", 1)[0].strip()
            if not kid:
                continue
            kn = session.get(RagbaseKnowledge, kid)
            if kn is None or getattr(kn, "deleted_at", None) is not None:
                issues.append(
                    {
                        "type": "stale_ref",
                        "severity": "warning",
                        "page_slug": slug,
                        "target_slug": kid,
                        "description": f"Page '{title}' references missing/deleted knowledge {kid}",
                        "auto_fixable": True,
                    }
                )
                health = max(0, health - 2)

    stats = svc.GetStats(kb_id)
    orphan = sum(1 for i in issues if i["type"] == "orphan_page")
    broken = sum(1 for i in issues if i["type"] == "broken_link")
    summary = f"{len(issues)} issues ({broken} broken links, {orphan} orphans); health={health}"
    return {
        "knowledge_base_id": kb_id,
        "issues": issues,
        "health_score": health,
        "stats": stats,
        "summary": summary,
    }


def auto_fix(session: Session, kb_id: str) -> dict[str, Any]:
    """修可自动处理项：清死链、清失效 source_refs；orphan/empty 只报告。"""
    import re

    from ragbase.services.wiki import WikiService

    report = run_lint(session, kb_id)
    fixed = 0
    svc = WikiService(session)
    for issue in report.get("issues") or []:
        if not issue.get("auto_fixable"):
            continue
        slug = str(issue.get("page_slug") or "")
        if not slug:
            continue
        page = svc.GetPageBySlug(kb_id, slug)
        if page is None:
            continue
        content = page.get("content") or ""
        source_refs = list(page.get("source_refs") or [])
        data: dict[str, Any] = {"version": int(page.get("version") or 1)}
        changed = False
        if issue.get("type") == "broken_link":
            target = str(issue.get("target_slug") or "")
            if target and f"[[{target}" in content:
                content2 = re.sub(
                    rf"\[\[{re.escape(target)}(?:\|[^\]]+)?\]\]",
                    target.split("/")[-1],
                    content,
                )
                if content2 != content:
                    data["content"] = content2
                    changed = True
        elif issue.get("type") == "stale_ref":
            kid = str(issue.get("target_slug") or "")
            new_refs = [r for r in source_refs if not str(r).startswith(kid)]
            if new_refs != source_refs:
                # UpdatePage 不直接收 source_refs，这里改行后走 RebuildLinks
                row = (
                    session.query(RagbaseWikiPage)
                    .filter_by(knowledge_base_id=kb_id, slug=slug)
                    .filter(RagbaseWikiPage.deleted_at.is_(None))
                    .one_or_none()
                )
                if row is not None:
                    row.source_refs = new_refs
                    session.flush()
                    fixed += 1
                continue
        if changed:
            svc.UpdatePage(
                kb_id,
                slug,
                data,
                edit_source="pipeline",
                record_activity=False,
            )
            fixed += 1
    svc.RebuildLinks(kb_id)
    after = run_lint(session, kb_id)
    return {"fixed": fixed, "before": report, "after": after}
