"""从知识片段 / 手工输入生成规则建议（F-16）；不得自动启用。"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from common.models import ReviewRule, RuleSuggestion, validate_review_rule_scope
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
) -> tuple[str, str]:
    """返回 (status, reject_or_fail_reason)。pending 表示可进人审台。"""
    if not (proposed_scope_level or "").strip():
        return "failed_gate", "缺少建议适用层级"
    if not source_refs:
        return "failed_gate", "缺少知识出处，不能启用"
    if check_type == "coverage":
        matters = (definition or {}).get("coverage_matters") or []
        retire = (definition or {}).get("retire_coverage_matters") or []
        if not matters and not retire:
            return "failed_gate", "覆盖类建议须含 coverage_matters 或 retire_coverage_matters"
    try:
        # 用 enabled=True 跑同样校验，确保以后能接受
        validate_review_rule_scope(
            scope_level=proposed_scope_level,
            scope_dept_ids=proposed_scope_dept_ids,
            scope_all_in_level=proposed_scope_all_in_level,
            enabled=True,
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
    matters = set((definition or {}).get("coverage_matters") or [])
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
        have = set((rule.definition or {}).get("coverage_matters") or [])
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
) -> RuleSuggestion:
    definition = definition or {}
    source_refs = list(source_refs or [])
    status, reason = gate_suggestion(
        check_type=check_type,
        proposed_scope_level=proposed_scope_level,
        proposed_scope_dept_ids=proposed_scope_dept_ids,
        proposed_scope_all_in_level=proposed_scope_all_in_level,
        definition=definition,
        source_refs=source_refs,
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
        check_type=check_type,
        proposed_scope_level=proposed_scope_level,
        proposed_scope_dept_ids=list(proposed_scope_dept_ids or []),
        proposed_scope_all_in_level=proposed_scope_all_in_level,
        definition=definition,
        source_refs=source_refs,
        support_stats=support_stats or {},
        status=status,
        reject_reason=reason if status != "pending" else "",
        created_from_feedback_id=created_from_feedback_id,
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
) -> list[RuleSuggestion]:
    """最小挖规则：把事项列表做成 coverage 建议。"""
    cleaned = [m.strip() for m in matters if (m or "").strip()]
    if not cleaned:
        return []
    sug = create_suggestion(
        session,
        scene_id=scene_id,
        source="knowledge_base",
        check_type="coverage",
        proposed_scope_level=scope_level,
        proposed_scope_dept_ids=[],
        proposed_scope_all_in_level=False,
        definition={"coverage_matters": cleaned},
        source_refs=source_refs,
        support_stats={"proposer": actor, "matter_count": len(cleaned)},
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
        ):
            if key in patch and patch[key] is not None:
                setattr(sug, key, patch[key])

    # 接受前再过闸门
    status, reason = gate_suggestion(
        check_type=sug.check_type,
        proposed_scope_level=sug.proposed_scope_level,
        proposed_scope_dept_ids=list(sug.proposed_scope_dept_ids or []),
        proposed_scope_all_in_level=bool(sug.proposed_scope_all_in_level),
        definition=sug.definition or {},
        source_refs=list(sug.source_refs or []),
    )
    if status != "pending":
        raise ValueError(f"不能接受：{reason}")

    definition = sug.definition or {}
    retire = list(definition.get("retire_coverage_matters") or [])
    add_matters = list(definition.get("coverage_matters") or [])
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
    rule_key = f"{sug.check_type}.suggested.{sug.id}"
    rule = upsert_review_rule(
        session,
        scene_id=sug.scene_id,
        rule_key=rule_key,
        version="v1",
        name=f"建议采纳#{sug.id}",
        check_type=sug.check_type,
        scope_level=sug.proposed_scope_level,
        scope_dept_ids=list(sug.proposed_scope_dept_ids or []),
        scope_all_in_level=bool(sug.proposed_scope_all_in_level),
        definition=clean_def,
        enabled=True,
    )
    sug.status = "accepted"
    sug.accepted_rule_id = rule.id
    sug.decided_at = _utcnow()
    sug.decided_by = actor
    sug.reject_reason = ""
    session.flush()
    return sug
