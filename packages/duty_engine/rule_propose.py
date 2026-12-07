"""从知识片段 / 手工输入生成规则建议（F-16）；不得自动启用。"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from common.models import (
    ReviewRule,
    RuleSuggestion,
    validate_review_rule_scope,
    validate_rule_definition,
)
from org.service import upsert_review_rule


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def gate_suggestion(
    *,
    check_type: str,
    proposed_scope_level: str,
    proposed_scope_dept_ids: list[int] | None,
    proposed_scope_all_in_level: bool,
    definition: dict,
    source_refs: list,
    proposed_owner_dept_id: int | None = None,
) -> tuple[str, str]:
    """返回 (status, reject_or_fail_reason)。pending 表示可进人审台。"""
    if not (proposed_scope_level or "").strip():
        return "failed_gate", "缺少建议适用层级"
    if not source_refs:
        return "failed_gate", "缺少知识出处，不能启用"
    if not proposed_owner_dept_id:
        depts = list(proposed_scope_dept_ids or [])
        if len(depts) == 1:
            proposed_owner_dept_id = int(depts[0])
    if not proposed_owner_dept_id:
        return "failed_gate", "缺少建议归属部门"
    detectors = (definition or {}).get("detectors") or {}
    if check_type == "coverage":
        matters = (definition or {}).get("coverage_matters") or detectors.get("coverage_matters") or []
        retire = (definition or {}).get("retire_coverage_matters") or []
        missing_struct = validate_rule_definition(definition, strict=False)
        if not matters and not retire and missing_struct:
            return "failed_gate", "覆盖类建议须含判定结构或 coverage_matters"
    try:
        validate_review_rule_scope(
            scope_level=proposed_scope_level,
            scope_dept_ids=proposed_scope_dept_ids,
            scope_all_in_level=proposed_scope_all_in_level,
            enabled=True,
            owner_dept_id=proposed_owner_dept_id,
            require_owner=True,
        )
    except ValueError as exc:
        return "failed_gate", str(exc)
    return "pending", ""


def is_redundant(
    session: Session,
    *,
    scene_id: int,
    check_type: str,
    definition: dict,
    proposed_scope_level: str,
) -> bool:
    detectors = (definition or {}).get("detectors") or {}
    matters = set(
        (definition or {}).get("coverage_matters") or detectors.get("coverage_matters") or []
    )
    if check_type != "coverage" or not matters:
        return False
    existing = (
        session.query(ReviewRule)
        .filter_by(scene_id=scene_id, check_type="coverage", enabled=True)
        .all()
    )
    for rule in existing:
        if (rule.scope_level or "") != proposed_scope_level:
            continue
        rd = rule.definition or {}
        rdet = rd.get("detectors") or {}
        have = set(rd.get("coverage_matters") or rdet.get("coverage_matters") or [])
        if matters and matters.issubset(have):
            return True
    return False


def create_suggestion(
    session: Session,
    *,
    scene_id: int,
    source: str,
    check_type: str,
    proposed_scope_level: str,
    proposed_scope_dept_ids: list[int] | None = None,
    proposed_scope_all_in_level: bool = False,
    definition: dict | None = None,
    source_refs: list | None = None,
    support_stats: dict | None = None,
    created_from_feedback_id: int | None = None,
    proposed_owner_dept_id: int | None = None,
    proposed_rule_key: str = "",
    created_from_knowledge_id: str = "",
) -> RuleSuggestion:
    definition = definition or {}
    source_refs = list(source_refs or [])
    depts = list(proposed_scope_dept_ids or [])
    if proposed_owner_dept_id is None and len(depts) == 1:
        proposed_owner_dept_id = int(depts[0])
    status, reason = gate_suggestion(
        check_type=check_type,
        proposed_scope_level=proposed_scope_level,
        proposed_scope_dept_ids=depts,
        proposed_scope_all_in_level=proposed_scope_all_in_level,
        definition=definition,
        source_refs=source_refs,
        proposed_owner_dept_id=proposed_owner_dept_id,
    )
    if status == "pending" and is_redundant(
        session,
        scene_id=scene_id,
        check_type=check_type,
        definition=definition,
        proposed_scope_level=proposed_scope_level,
    ):
        status, reason = "redundant", "与已启用覆盖规则重复"

    row = RuleSuggestion(
        scene_id=scene_id,
        source=source,
        proposed_rule_key=proposed_rule_key or "",
        check_type=check_type,
        proposed_owner_dept_id=proposed_owner_dept_id,
        proposed_scope_level=proposed_scope_level,
        proposed_scope_dept_ids=depts,
        proposed_scope_all_in_level=proposed_scope_all_in_level,
        definition=definition,
        source_refs=source_refs,
        support_stats=support_stats or {},
        status=status,
        reject_reason=reason if status != "pending" else "",
        created_from_feedback_id=created_from_feedback_id,
        created_from_knowledge_id=created_from_knowledge_id or "",
    )
    session.add(row)
    session.flush()
    return row


def propose_coverage_from_texts(
    session: Session,
    *,
    scene_id: int,
    matters: list[str],
    source_refs: list[dict[str, Any]],
    scope_level: str = "*",
    actor: str = "system",
    owner_dept_id: int | None = None,
) -> list[RuleSuggestion]:
    """最小挖规则：把事项列表做成 coverage 建议。"""
    cleaned = [m.strip() for m in matters if (m or "").strip()]
    if not cleaned:
        return []
    if owner_dept_id is None:
        from common.models import OrgNode, OrgScene

        root = (
            session.query(OrgNode)
            .filter_by(scene_id=scene_id, parent_id=None, enabled=True)
            .order_by(OrgNode.id)
            .first()
        )
        if root is None:
            scene = session.get(OrgScene, scene_id)
            root = OrgNode(
                scene_id=scene_id,
                parent_id=None,
                code=f"auto-root-{scene_id}",
                name=(scene.name if scene else "根"),
                level_type="root",
                enabled=True,
            )
            session.add(root)
            session.flush()
        owner_dept_id = root.id
    definition = {
        "intent": f"检查是否覆盖事项：{'、'.join(cleaned[:3])}",
        "applies_when": ["联审检查工作覆盖时"],
        "look_for": cleaned,
        "ask_claims": [{"id": "matters", "q": "材料中是否出现下列应覆盖事项？列出原文"}],
        "pass_example": "事项有明确主责部门",
        "fail_example": "事项无人主责",
        "exceptions": [],
        "decide": "若应覆盖事项无人主责则命中 omission/coverage",
        "severity": "minor",
        "evidence_need": "引用职责原文",
        "detectors": {"coverage_matters": cleaned},
        "coverage_matters": cleaned,
    }
    sug = create_suggestion(
        session,
        scene_id=scene_id,
        source="knowledge_base",
        check_type="coverage",
        proposed_scope_level=scope_level,
        proposed_scope_dept_ids=[owner_dept_id] if owner_dept_id else [],
        proposed_scope_all_in_level=False,
        definition=definition,
        source_refs=source_refs,
        support_stats={"proposer": actor, "matter_count": len(cleaned)},
        proposed_owner_dept_id=owner_dept_id,
    )
    return [sug]


def apply_retire_coverage_on_accept(session: Session, suggestion: RuleSuggestion) -> list[int]:
    """接受「收回覆盖事项」：从已启用 coverage 规则里去掉事项；删空则停用。"""
    retire = list((suggestion.definition or {}).get("retire_coverage_matters") or [])
    if not retire:
        return []
    retire_set = {str(x).strip() for x in retire if str(x).strip()}
    touched: list[int] = []
    rules = (
        session.query(ReviewRule)
        .filter_by(scene_id=suggestion.scene_id, check_type="coverage", enabled=True)
        .all()
    )
    for rule in rules:
        definition = dict(rule.definition or {})
        matters = [str(m).strip() for m in (definition.get("coverage_matters") or [])]
        new_matters = [m for m in matters if m not in retire_set]
        if new_matters == matters:
            continue
        definition["coverage_matters"] = new_matters
        rule.definition = definition
        if not new_matters:
            rule.enabled = False
        touched.append(rule.id)
    session.flush()
    return touched


def decide_suggestion(
    session: Session,
    suggestion_id: int,
    *,
    action: str,
    actor: str,
    note: str = "",
    patch: dict | None = None,
) -> RuleSuggestion:
    """
    action: accept | reject | edit_accept
    accept 才会写入 review_rules 新版本。
    """
    sug = session.get(RuleSuggestion, suggestion_id)
    if sug is None:
        raise ValueError("suggestion not found")
    if sug.status not in {"pending", "failed_gate", "redundant"}:
        raise ValueError(f"建议状态不可再决策: {sug.status}")

    if action == "reject":
        if not (note or "").strip():
            raise ValueError("拒绝建议必须填写原因")
        sug.status = "rejected"
        sug.reject_reason = note
        sug.decided_at = _utcnow()
        sug.decided_by = actor
        session.flush()
        return sug

    if action not in {"accept", "edit_accept"}:
        raise ValueError("action 只能是 accept / reject / edit_accept")

    if action == "edit_accept" and patch:
        for key in (
            "proposed_scope_level",
            "proposed_scope_dept_ids",
            "proposed_scope_all_in_level",
            "definition",
            "check_type",
            "proposed_owner_dept_id",
            "proposed_rule_key",
        ):
            if key in patch and patch[key] is not None:
                setattr(sug, key, patch[key])

    owner_id = getattr(sug, "proposed_owner_dept_id", None)
    depts = list(sug.proposed_scope_dept_ids or [])
    if owner_id is None and len(depts) == 1:
        owner_id = int(depts[0])

    # 接受前再过闸门
    status, reason = gate_suggestion(
        check_type=sug.check_type,
        proposed_scope_level=sug.proposed_scope_level,
        proposed_scope_dept_ids=depts,
        proposed_scope_all_in_level=bool(sug.proposed_scope_all_in_level),
        definition=sug.definition or {},
        source_refs=list(sug.source_refs or []),
        proposed_owner_dept_id=owner_id,
    )
    if status != "pending":
        raise ValueError(f"不能接受：{reason}")

    definition = sug.definition or {}
    retire = list(definition.get("retire_coverage_matters") or [])
    detectors = definition.get("detectors") or {}
    add_matters = list(definition.get("coverage_matters") or detectors.get("coverage_matters") or [])
    if retire and not add_matters:
        apply_retire_coverage_on_accept(session, sug)
        sug.status = "accepted"
        sug.accepted_rule_id = None
        sug.decided_at = _utcnow()
        sug.decided_by = actor
        sug.reject_reason = ""
        session.flush()
        return sug

    # 新建正式规则时不要把 retire 字段写进生效 definition
    clean_def = {k: v for k, v in definition.items() if k != "retire_coverage_matters"}
    type_cn = {
        "overlap": "重叠",
        "omission": "遗漏",
        "vague": "模糊",
        "broken_handoff": "流程不完整",
        "conflict": "冲突",
        "coverage": "应管未管",
        "hard_to_assign": "难定责",
    }.get(sug.check_type, sug.check_type)
    stats = sug.support_stats or {}
    display = (stats.get("display_name") or "").strip()
    if display.startswith("文档抽取"):
        display = ""
    if not display:
        intent = str((definition or {}).get("intent") or "").strip()
        snippet = re.sub(r"^检查[^：:]*[：:]", "", intent).strip()[:18]
        display = f"{type_cn}：{snippet}" if snippet else f"{type_cn}规则"
    from duty_engine.rule_source import attach_provenance, canonicalize_rule_source

    clean_def = attach_provenance(
        clean_def,
        entry=sug.source or "manual",
        source_refs=list(sug.source_refs or []),
        extra={"suggestion_id": sug.id, "accepted_by": actor},
    )
    rule_key = (getattr(sug, "proposed_rule_key", None) or "").strip() or display
    rule = upsert_review_rule(
        session,
        scene_id=sug.scene_id,
        rule_key=rule_key,
        version="v1",
        name=display,
        check_type=sug.check_type,
        scope_level=sug.proposed_scope_level,
        scope_dept_ids=depts,
        scope_all_in_level=bool(sug.proposed_scope_all_in_level),
        definition=clean_def,
        enabled=True,
        owner_dept_id=owner_id,
        created_by=actor,
        source=canonicalize_rule_source(sug.source),
    )
    sug.status = "accepted"
    sug.accepted_rule_id = rule.id
    sug.decided_at = _utcnow()
    sug.decided_by = actor
    sug.reject_reason = ""
    session.flush()
    return sug
