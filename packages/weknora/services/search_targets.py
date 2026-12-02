"""对照 sessionService.buildSearchTargets 的入口装配。"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from weknora.access import kb_read_permissions
from weknora.services.kb_share import KBShareService
from weknora.services.knowledge import KnowledgeService
from weknora.services.knowledge_base import KnowledgeBaseService
from weknora.types.caller_context import caller_from_context
from weknora.types.search_scope import SearchTarget, build_search_targets, merge_tag_scopes_by_kb


def _kb_type(row: Any) -> str:
    if row is None:
        return ""
    if isinstance(row, dict):
        return str(row.get("type") or "").lower()
    return str(getattr(row, "type", "") or "").lower()


def _intersect(a: list[str], b: list[str]) -> list[str]:
    if not a or not b:
        return []
    allow = set(b)
    out: list[str] = []
    seen: set[str] = set()
    for x in a:
        if x in allow and x not in seen:
            seen.add(x)
            out.append(x)
    return out


def build_search_targets_for_session(
    session: Session,
    *,
    knowledge_base_ids: list[str] | None,
    knowledge_ids: list[str] | None = None,
    tag_scopes: list[dict[str, Any]] | None = None,
    retrieval_tenant_id: int | None = None,
    shares: Any | None = None,
) -> list[SearchTarget]:
    """
    对照 buildSearchTargets：拉 KB 元数据、共享可读文件，再按权限图生成检索目标。
    文档库标签范围会先 ListKnowledgeIDsByTagIDs 解析成文档 id（FAQ 仍走 TagIDs）。
    """
    caller = caller_from_context()
    tenant_id = int(
        retrieval_tenant_id
        if retrieval_tenant_id is not None
        else (caller.tenant_id or 1)
    )
    share_svc = shares if shares is not None else KBShareService(session)
    permissions = kb_read_permissions(share_svc)

    kb_ids = [str(x) for x in (knowledge_base_ids or []) if x]
    tag_kb_ids = [
        str((s or {}).get("knowledge_base_id") or "")
        for s in (tag_scopes or [])
        if (s or {}).get("knowledge_base_id")
    ]
    fetch_ids = list(dict.fromkeys([*kb_ids, *[x for x in tag_kb_ids if x]]))
    kb_rows = KnowledgeBaseService(session).GetKnowledgeBasesByIDsOnly(fetch_ids)
    kb_by_id: dict[str, Any] = {}
    for row in kb_rows or []:
        rid = str(getattr(row, "id", "") or "")
        if rid:
            kb_by_id[rid] = row

    knowledge_rows = None
    if knowledge_ids:
        knowledge_rows = KnowledgeService(session).GetKnowledgeBatchWithSharedAccess(
            tenant_id,
            [str(x) for x in knowledge_ids if x],
            shares=share_svc,
        )

    # 官方：非 FAQ 标签范围先解析成 knowledge_ids；解析空则跳过该目标
    tag_by_kb = merge_tag_scopes_by_kb(tag_scopes)
    explicit_by_kb: dict[str, list[str]] = {}
    if knowledge_rows:
        for row in knowledge_rows:
            kid = str(getattr(row, "id", "") or "")
            kbid = str(getattr(row, "knowledge_base_id", "") or "")
            if kid and kbid:
                explicit_by_kb.setdefault(kbid, []).append(kid)

    resolved_tag_knowledge: dict[str, list[str]] = {}
    kn_svc = KnowledgeService(session)
    for kb_id, tags in tag_by_kb.items():
        if _kb_type(kb_by_id.get(kb_id)) == "faq":
            continue
        kb_tenant = tenant_id
        kb_row = kb_by_id.get(kb_id)
        if kb_row is not None:
            kb_tenant = int(getattr(kb_row, "tenant_id", None) or tenant_id)
        try:
            kids = kn_svc.ListKnowledgeIDsByTagIDs(kb_tenant, kb_id, tags)
        except Exception as exc:
            raise RuntimeError(
                f"resolve knowledge IDs for tag scope kb_id={kb_id}: {exc}"
            ) from exc
        explicit = explicit_by_kb.get(kb_id) or []
        if explicit:
            kids = _intersect(kids, explicit)
        resolved_tag_knowledge[kb_id] = kids

    return build_search_targets(
        knowledge_base_ids=kb_ids,
        knowledge_ids=[str(x) for x in (knowledge_ids or []) if x],
        tag_scopes=tag_scopes,
        tenant_id=tenant_id,
        knowledge_rows=knowledge_rows,
        kb_rows=kb_rows,
        permissions=permissions,
        caller_tenant_id=caller.tenant_id or tenant_id,
        resolved_tag_knowledge_ids=resolved_tag_knowledge,
    )
