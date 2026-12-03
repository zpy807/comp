"""工作主题与规则缺口（F-22）。"""

from __future__ import annotations

from sqlalchemy.orm import Session

from common.models import ReviewRule, WorkTopic
from org.service import collect_coverage_matters


def upsert_work_topic(
    session: Session,
    *,
    scene_id: int,
    title: str,
    aliases: list[str] | None = None,
) -> WorkTopic:
    title = (title or "").strip()
    if not title:
        raise ValueError("主题标题不能为空")
    row = (
        session.query(WorkTopic)
        .filter_by(scene_id=scene_id, title=title)
        .one_or_none()
    )
    if row is None:
        row = WorkTopic(
            scene_id=scene_id,
            title=title,
            aliases=list(aliases or []),
            linked_rule_ids=[],
            status="gap",
            enabled=True,
        )
        session.add(row)
    else:
        if aliases is not None:
            row.aliases = list(aliases)
        row.enabled = True
    session.flush()
    return row


def refresh_topic_coverage(session: Session, scene_id: int) -> list[WorkTopic]:
    """对照启用规则，刷新主题 covered/gap/partial。"""
    rules = (
        session.query(ReviewRule)
        .filter_by(scene_id=scene_id, enabled=True)
        .all()
    )
    coverage_matters = set(collect_coverage_matters(rules))
    # 其它规则也按名称弱匹配
    rule_names = {(r.name or "").strip() for r in rules}
    topics = list(session.query(WorkTopic).filter_by(scene_id=scene_id, enabled=True).all())
    for t in topics:
        aliases = [t.title] + list(t.aliases or [])
        linked = []
        hits = 0
        for r in rules:
            blob = " ".join(
                [
                    r.name or "",
                    r.rule_key or "",
                    " ".join((r.definition or {}).get("coverage_matters") or []),
                ]
            )
            if any(a and a in blob for a in aliases):
                linked.append(r.id)
                hits += 1
        if t.title in coverage_matters or t.title in rule_names:
            if t.id not in linked:
                # 直接命中覆盖清单
                for r in rules:
                    if t.title in ((r.definition or {}).get("coverage_matters") or []):
                        linked.append(r.id)
                        hits += 1
        t.linked_rule_ids = sorted(set(linked))
        if hits >= 1:
            t.status = "covered"
        else:
            t.status = "gap"
    session.flush()
    return topics


def list_gaps(session: Session, scene_id: int) -> list[WorkTopic]:
    refresh_topic_coverage(session, scene_id)
    return list(
        session.query(WorkTopic)
        .filter_by(scene_id=scene_id, enabled=True)
        .filter(WorkTopic.status.in_(["gap", "partial"]))
        .order_by(WorkTopic.id)
        .all()
    )
