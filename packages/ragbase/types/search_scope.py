"""对照 Ragbase internal/types/search.go SearchTarget / HasKnowledgeRetrievalScope。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ragbase.types.org_roles import ORG_ROLE_VIEWER

SEARCH_TARGET_KB = "knowledge_base"
SEARCH_TARGET_KNOWLEDGE = "knowledge"


@dataclass
class SearchTarget:
    type: str = SEARCH_TARGET_KB
    knowledge_base_id: str = ""
    tenant_id: int = 1
    knowledge_ids: list[str] = field(default_factory=list)
    tag_ids: list[str] = field(default_factory=list)
    scope_tag_ids: list[str] = field(default_factory=list)
    disable_recall_thresholds: bool = False

    def recall_thresholds(self, vector_threshold: float, keyword_threshold: float) -> tuple[float, float]:
        if self.disable_recall_thresholds:
            return 0.0, 0.0
        return vector_threshold, keyword_threshold


def has_knowledge_retrieval_scope(
    search_targets: list[SearchTarget] | None,
    knowledge_base_ids: list[str] | None,
    knowledge_ids: list[str] | None,
) -> bool:
    """对照 types.HasKnowledgeRetrievalScope。"""
    for x in knowledge_base_ids or []:
        if str(x).strip():
            return True
    for x in knowledge_ids or []:
        if str(x).strip():
            return True
    for t in search_targets or []:
        if not t or not str(t.knowledge_base_id or "").strip():
            continue
        if t.type == SEARCH_TARGET_KB or t.knowledge_ids or t.tag_ids or t.scope_tag_ids:
            return True
    return False


def _row_id(row: Any) -> str:
    if row is None:
        return ""
    if isinstance(row, dict):
        return str(row.get("id") or "")
    return str(getattr(row, "id", "") or "")


def _row_kb_id(row: Any) -> str:
    if row is None:
        return ""
    if isinstance(row, dict):
        return str(row.get("knowledge_base_id") or "")
    return str(getattr(row, "knowledge_base_id", "") or "")


def _row_tenant_id(row: Any, default: int = 0) -> int:
    if row is None:
        return default
    if isinstance(row, dict):
        return int(row.get("tenant_id") or default)
    return int(getattr(row, "tenant_id", default) or default)


def _unique_non_empty(values: list[str] | None) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for value in values or []:
        s = str(value or "").strip()
        if not s or s in seen:
            continue
        seen.add(s)
        out.append(s)
    return out


def merge_tag_scopes_by_kb(tag_scopes: list[dict[str, Any]] | None) -> dict[str, list[str]]:
    by_kb: dict[str, list[str]] = {}
    seen: dict[str, set[str]] = {}
    for scope in tag_scopes or []:
        kb = str((scope or {}).get("knowledge_base_id") or "").strip()
        if not kb:
            continue
        bucket = seen.setdefault(kb, set())
        for tag in (scope or {}).get("tag_ids") or []:
            t = str(tag or "").strip()
            if not t or t in bucket:
                continue
            bucket.add(t)
            by_kb.setdefault(kb, []).append(t)
    return by_kb


def _resolve_kb_tenant(
    kb_id: str,
    *,
    caller_tenant_id: int,
    kb_by_id: dict[str, Any],
    kb_tenant_map: dict[str, int],
    permissions: Any | None,
) -> int:
    """对照 buildSearchTargets.resolveKBTenant。"""
    if kb_tenant_map.get(kb_id):
        return int(kb_tenant_map[kb_id])
    kb = kb_by_id.get(kb_id)
    kb_tenant_map[kb_id] = int(caller_tenant_id or 0)
    if kb is not None:
        kb_tenant_map[kb_id] = 0
        owner = _row_tenant_id(kb, 0)
        if permissions is not None and owner:
            allowed, err = permissions.Check(kb_id, owner, ORG_ROLE_VIEWER)
            if err is None and allowed:
                kb_tenant_map[kb_id] = owner
        elif permissions is None and owner:
            # 无权限图时沿用旧行为：直接用 KB 属主租户
            kb_tenant_map[kb_id] = owner
    return int(kb_tenant_map.get(kb_id) or 0)


def build_search_targets(
    *,
    knowledge_base_ids: list[str] | None,
    knowledge_ids: list[str] | None = None,
    tag_scopes: list[dict[str, Any]] | None = None,
    tenant_id: int = 1,
    knowledge_rows: list[Any] | None = None,
    kb_rows: list[Any] | None = None,
    permissions: Any | None = None,
    caller_tenant_id: int | None = None,
    resolved_tag_knowledge_ids: dict[str, list[str]] | None = None,
) -> list[SearchTarget]:
    """
    对照 session_knowledge_qa.buildSearchTargets。
    传入 permissions 时按所有权 / 授权 / 组织共享解析跨租户 KB；
    无权 KB 不会进入检索目标。
    resolved_tag_knowledge_ids：文档库标签已解析出的 knowledge_ids（官方 ListKnowledgeIDsByTagIDs）。
    """
    targets: list[SearchTarget] = []
    caller_tid = int(caller_tenant_id if caller_tenant_id is not None else tenant_id or 0)
    kb_ids = _unique_non_empty([str(x) for x in (knowledge_base_ids or []) if x])
    kid_list = _unique_non_empty([str(x) for x in (knowledge_ids or []) if x])
    tag_by_kb = merge_tag_scopes_by_kb(tag_scopes)
    resolved_tags = {
        str(k): _unique_non_empty(list(v or []))
        for k, v in (resolved_tag_knowledge_ids or {}).items()
    }

    kb_by_id: dict[str, Any] = {}
    for row in kb_rows or []:
        rid = _row_id(row)
        if rid:
            kb_by_id[rid] = row

    kb_tenant_map: dict[str, int] = {}
    full_kb = set(kb_ids)

    if kb_ids:
        for kb in kb_ids:
            kb_tenant = _resolve_kb_tenant(
                kb,
                caller_tenant_id=caller_tid,
                kb_by_id=kb_by_id,
                kb_tenant_map=kb_tenant_map,
                permissions=permissions,
            )
            if kb_tenant == 0:
                continue
            if tag_by_kb.get(kb):
                continue
            targets.append(
                SearchTarget(
                    type=SEARCH_TARGET_KB,
                    knowledge_base_id=kb,
                    tenant_id=kb_tenant,
                )
            )

    kb_to_kids: dict[str, list[str]] = {}
    if knowledge_rows:
        for row in knowledge_rows:
            kid = _row_id(row)
            kbid = _row_kb_id(row)
            if not kid or not kbid:
                continue
            # 官方：从 knowledge 行补租户映射
            if not kb_tenant_map.get(kbid):
                kb_tenant_map[kbid] = _row_tenant_id(row, caller_tid)
            if kbid in full_kb and not tag_by_kb.get(kbid):
                continue
            kb_to_kids.setdefault(kbid, []).append(kid)
    elif kid_list:
        if len(kb_ids) == 1:
            if tag_by_kb.get(kb_ids[0]):
                kb_to_kids[kb_ids[0]] = list(kid_list)
        else:
            if kb_ids:
                for kid in kid_list:
                    kb_to_kids.setdefault(kb_ids[0], []).append(kid)

    for kb, kids in kb_to_kids.items():
        if tag_by_kb.get(kb) or not kids:
            continue
        if kb in full_kb and not tag_by_kb.get(kb):
            continue
        kb_tenant = kb_tenant_map.get(kb) or caller_tid or tenant_id
        if permissions is not None and kb in kb_by_id:
            kb_tenant = _resolve_kb_tenant(
                kb,
                caller_tenant_id=caller_tid,
                kb_by_id=kb_by_id,
                kb_tenant_map=kb_tenant_map,
                permissions=permissions,
            )
            if kb_tenant == 0:
                continue
        targets.append(
            SearchTarget(
                type=SEARCH_TARGET_KNOWLEDGE,
                knowledge_base_id=kb,
                tenant_id=int(kb_tenant or tenant_id),
                knowledge_ids=kids,
                disable_recall_thresholds=True,
            )
        )

    for kb, tags in tag_by_kb.items():
        kb_tenant = _resolve_kb_tenant(
            kb,
            caller_tenant_id=caller_tid,
            kb_by_id=kb_by_id,
            kb_tenant_map=kb_tenant_map,
            permissions=permissions,
        )
        if kb_tenant == 0:
            continue
        explicit_kids = _unique_non_empty(list(kb_to_kids.get(kb) or []))
        kb_row = kb_by_id.get(kb)
        kb_type = ""
        if kb_row is not None:
            if isinstance(kb_row, dict):
                kb_type = str(kb_row.get("type") or "").lower()
            else:
                kb_type = str(getattr(kb_row, "type", "") or "").lower()

        # 官方：FAQ 保留 KB/TagIDs；其它走 ListKnowledgeIDsByTagIDs 后的 knowledge 目标
        use_doc_resolution = kb_type != "faq"
        if use_doc_resolution:
            if resolved_tag_knowledge_ids is not None:
                tag_kids = list(resolved_tags.get(kb) or [])
                if not tag_kids:
                    continue
                targets.append(
                    SearchTarget(
                        type=SEARCH_TARGET_KNOWLEDGE,
                        knowledge_base_id=kb,
                        tenant_id=kb_tenant,
                        knowledge_ids=tag_kids,
                        scope_tag_ids=list(tags),
                        disable_recall_thresholds=True,
                    )
                )
                continue
            # 无 session/未解析：保留标签目标，避免仅标签 mention 被误判成纯聊天
            if explicit_kids:
                targets.append(
                    SearchTarget(
                        type=SEARCH_TARGET_KNOWLEDGE,
                        knowledge_base_id=kb,
                        tenant_id=kb_tenant,
                        knowledge_ids=explicit_kids,
                        scope_tag_ids=list(tags),
                        disable_recall_thresholds=True,
                    )
                )
            else:
                targets.append(
                    SearchTarget(
                        type=SEARCH_TARGET_KB,
                        knowledge_base_id=kb,
                        tenant_id=kb_tenant,
                        tag_ids=list(tags),
                        scope_tag_ids=list(tags),
                        disable_recall_thresholds=True,
                    )
                )
            continue

        target = SearchTarget(
            type=SEARCH_TARGET_KB if not explicit_kids else SEARCH_TARGET_KNOWLEDGE,
            knowledge_base_id=kb,
            tenant_id=kb_tenant,
            knowledge_ids=explicit_kids,
            tag_ids=list(tags),
            scope_tag_ids=list(tags),
            disable_recall_thresholds=True,
        )
        targets.append(target)
    return targets


def has_recall_threshold_override(search_targets: list[SearchTarget] | None) -> bool:
    """对照 SearchTargets.HasRecallThresholdOverride。"""
    for target in search_targets or []:
        if target and target.disable_recall_thresholds:
            return True
    return False


def get_kb_tenant_map(targets: list[SearchTarget] | None) -> dict[str, int]:
    """对照 SearchTargets.GetKBTenantMap。"""
    out: dict[str, int] = {}
    for t in targets or []:
        if t and t.knowledge_base_id:
            out[t.knowledge_base_id] = int(t.tenant_id or 0)
    return out
