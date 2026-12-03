"""飞轮：从人审经验生成规则建议（F-21）；默认不改正式规则。"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from sqlalchemy.orm import Session

from common.models import FeedbackEvent, Finding, OrgNode, ReviewRule, RuleSuggestion
from duty_engine.rule_propose import (
    apply_retire_coverage_on_accept,
    create_suggestion,
    decide_suggestion,
    gate_suggestion,
)


def _scene_root_id(session: Session, scene_id: int) -> int | None:
    root = (
        session.query(OrgNode)
        .filter_by(scene_id=scene_id, parent_id=None, enabled=True)
        .order_by(OrgNode.id)
        .first()
    )
    return root.id if root else None


def list_feedback_events(
    session: Session,
    *,
    scene_id: int,
    learnable_only: bool = False,
    limit: int = 200,
) -> list[FeedbackEvent]:
    q = session.query(FeedbackEvent).filter_by(scene_id=scene_id)
    if learnable_only:
        q = q.filter_by(learnable=True)
    return list(q.order_by(FeedbackEvent.id.desc()).limit(limit).all())


def disable_feedback_learning(session: Session, event_id: int) -> FeedbackEvent:
    ev = session.get(FeedbackEvent, event_id)
    if ev is None:
        raise ValueError("feedback event not found")
    ev.promotion_status = "disabled"
    ev.learnable = False
    # 作废由此事件生成、尚未接受的建议
    pending = (
        session.query(RuleSuggestion)
        .filter_by(scene_id=ev.scene_id, created_from_feedback_id=event_id, status="pending")
        .all()
    )
    for sug in pending:
        sug.status = "rejected"
        sug.reject_reason = "来源经验已停用"
    session.flush()
    return ev


def promote_feedback_to_suggestions(
    session: Session,
    *,
    scene_id: int,
    min_count: int = 1,
) -> list[RuleSuggestion]:
    """
    聚合可学习的人审意见 → 规则建议。
    - 多次驳回「覆盖类遗漏」→ 建议收回该覆盖事项
    - 改判且写了理由 → 建议把事项纳入覆盖清单（补漏）
    绝不直接 enabled 正式规则。
    """
    events = (
        session.query(FeedbackEvent)
        .filter_by(scene_id=scene_id, learnable=True, promotion_status="recorded")
        .order_by(FeedbackEvent.id)
        .all()
    )
    reject_cov: dict[str, list[FeedbackEvent]] = defaultdict(list)
    relabel_matters: dict[str, list[FeedbackEvent]] = defaultdict(list)

    for ev in events:
        finding = session.get(Finding, ev.finding_id) if ev.finding_id else None
        matter = ""
        if finding is not None:
            matter = (finding.matter or "").strip()
        if not matter:
            matter = str((ev.payload or {}).get("matter") or "").strip()
        if not matter:
            continue

        if ev.action == "reject_finding" and finding is not None:
            if finding.source_kind == "coverage_rule" or "coverage" in (finding.channels or []):
                reject_cov[matter].append(ev)
        elif ev.action == "relabel" and (ev.reason or "").strip():
            relabel_matters[matter].append(ev)

    created: list[RuleSuggestion] = []

    for matter, evs in reject_cov.items():
        if len(evs) < min_count:
            continue
        # 避免重复待确认建议
        dup = (
            session.query(RuleSuggestion)
            .filter_by(scene_id=scene_id, status="pending", source="feedback_flywheel")
            .all()
        )
        if any(
            matter in ((s.definition or {}).get("retire_coverage_matters") or [])
            for s in dup
        ):
            continue
        primary = evs[0]
        owner_id = _scene_root_id(session, scene_id)
        sug = create_suggestion(
            session,
            scene_id=scene_id,
            source="feedback_flywheel",
            check_type="coverage",
            proposed_scope_level="*",
            proposed_scope_dept_ids=[owner_id] if owner_id else [],
            proposed_scope_all_in_level=False,
            definition={
                "intent": f"收回误报覆盖事项：{matter}",
                "applies_when": ["覆盖检查出现该事项时"],
                "look_for": [matter],
                "ask_claims": [{"id": "m", "q": f"是否仍应强制覆盖「{matter}」？"}],
                "pass_example": "不再将该事项作为强制覆盖",
                "fail_example": "继续误报该覆盖遗漏",
                "exceptions": [],
                "decide": "接受后从启用覆盖规则中移除该事项",
                "severity": "minor",
                "evidence_need": "人审驳回记录",
                "coverage_matters": [],
                "retire_coverage_matters": [matter],
            },
            source_refs=[
                {
                    "ref": f"feedback:{e.id}",
                    "finding_id": e.finding_id,
                    "reason": e.reason,
                    "action": e.action,
                }
                for e in evs
            ],
            support_stats={"reject_count": len(evs), "matter": matter},
            created_from_feedback_id=primary.id,
            proposed_owner_dept_id=owner_id,
        )
        if sug.status == "pending":
            created.append(sug)
            for e in evs:
                e.promotion_status = "suggested"

    for matter, evs in relabel_matters.items():
        if len(evs) < min_count:
            continue
        dup = (
            session.query(RuleSuggestion)
            .filter_by(scene_id=scene_id, status="pending", source="feedback_flywheel")
            .all()
        )
        if any(
            matter in ((s.definition or {}).get("coverage_matters") or []) for s in dup
        ):
            continue
        primary = evs[0]
        owner_id = _scene_root_id(session, scene_id)
        sug = create_suggestion(
            session,
            scene_id=scene_id,
            source="feedback_flywheel",
            check_type="coverage",
            proposed_scope_level="*",
            proposed_scope_dept_ids=[owner_id] if owner_id else [],
            definition={
                "intent": f"补覆盖事项：{matter}",
                "applies_when": ["联审检查工作覆盖时"],
                "look_for": [matter],
                "ask_claims": [{"id": "m", "q": f"材料是否覆盖「{matter}」？"}],
                "pass_example": "事项有主责",
                "fail_example": "事项无人主责",
                "exceptions": [],
                "decide": "无人主责则命中遗漏",
                "severity": "minor",
                "evidence_need": "职责原文",
                "coverage_matters": [matter],
                "detectors": {"coverage_matters": [matter]},
            },
            source_refs=[
                {
                    "ref": f"feedback:{e.id}",
                    "finding_id": e.finding_id,
                    "reason": e.reason,
                    "action": e.action,
                }
                for e in evs
            ],
            support_stats={"relabel_count": len(evs), "matter": matter},
            created_from_feedback_id=primary.id,
            proposed_owner_dept_id=owner_id,
        )
        if sug.status == "pending":
            created.append(sug)
            for e in evs:
                e.promotion_status = "suggested"

    session.flush()
    return created


def decide_flywheel_suggestion(
    session: Session,
    suggestion_id: int,
    *,
    action: str,
    actor: str,
    note: str = "",
) -> dict[str, Any]:
    """接受/拒绝飞轮建议；retire 类走特殊落地。"""
    sug = session.get(RuleSuggestion, suggestion_id)
    if sug is None:
        raise ValueError("suggestion not found")

    if action == "reject":
        decide_suggestion(session, suggestion_id, action="reject", actor=actor, note=note)
        return {"suggestion_id": suggestion_id, "status": "rejected"}

    retire = list((sug.definition or {}).get("retire_coverage_matters") or [])
    add_matters = list((sug.definition or {}).get("coverage_matters") or [])

    if retire and not add_matters:
        # 收回覆盖：不新建空 coverage 规则，直接改现有规则
        from datetime import datetime, timezone

        status, reason = gate_suggestion(
            check_type=sug.check_type,
            proposed_scope_level=sug.proposed_scope_level or "*",
            proposed_scope_dept_ids=list(sug.proposed_scope_dept_ids or []),
            proposed_scope_all_in_level=bool(sug.proposed_scope_all_in_level),
            definition=sug.definition or {},
            source_refs=list(sug.source_refs or []),
        )
        if status != "pending":
            raise ValueError(f"不能接受：{reason}")
        touched = apply_retire_coverage_on_accept(session, sug)
        sug.status = "accepted"
        sug.decided_at = datetime.now(timezone.utc).replace(tzinfo=None)
        sug.decided_by = actor
        sug.reject_reason = ""
        if sug.created_from_feedback_id:
            ev = session.get(FeedbackEvent, sug.created_from_feedback_id)
            if ev:
                ev.promotion_status = "promoted"
        session.flush()
        return {
            "suggestion_id": suggestion_id,
            "status": "accepted",
            "retired_matters": retire,
            "touched_rule_ids": touched,
        }

    # 普通：新增覆盖事项
    decide_suggestion(session, suggestion_id, action="accept", actor=actor, note=note)
    if sug.created_from_feedback_id:
        ev = session.get(FeedbackEvent, sug.created_from_feedback_id)
        if ev:
            ev.promotion_status = "promoted"
    session.flush()
    return {
        "suggestion_id": suggestion_id,
        "status": sug.status,
        "accepted_rule_id": sug.accepted_rule_id,
    }
