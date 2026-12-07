from __future__ import annotations

from sqlalchemy.orm import Session

from common.models import DutyItem, Finding
from duty_engine.rules import LEAD_ROLES, SUPPORT_ROLES


def _matched_items(items: list[DutyItem], keyword: str) -> list[DutyItem]:
    return [
        i
        for i in items
        if keyword
        and (keyword in (i.matter_title or "") or keyword in (i.duty_text or ""))
    ]


def _summarize(matched: list[DutyItem]) -> tuple[str, str, list[str], list[DutyItem]]:
    leads = [i for i in matched if i.role in LEAD_ROLES]
    supports = [i for i in matched if i.role in SUPPORT_ROLES]
    lead_depts = sorted({i.department_name for i in leads})
    if not matched:
        return "no_match", "未找到相关职责条目", lead_depts, supports
    if len(lead_depts) == 1:
        return "unique_lead", f"主责部门：{lead_depts[0]}", lead_depts, supports
    if len(lead_depts) > 1:
        return "contested", f"多家争主：{'、'.join(lead_depts)}", lead_depts, supports
    return "vacuum", "相关条目无主责，难定责", lead_depts, supports


def query_accountability(session: Session, batch_id: int, keyword: str) -> dict:
    """难定责查询（旧批次路径）：给定关键词，看主责是否唯一。"""
    keyword = (keyword or "").strip()
    items = list(session.query(DutyItem).filter_by(batch_id=batch_id).all())
    matched = _matched_items(items, keyword)
    status, summary, lead_depts, supports = _summarize(matched)

    finding = None
    if status in {"contested", "vacuum"} and keyword:
        key = f"hard_to_assign:{keyword}"
        existing = (
            session.query(Finding)
            .filter_by(batch_id=batch_id, finding_key=key)
            .one_or_none()
        )
        if existing is None:
            finding = Finding(
                batch_id=batch_id,
                finding_key=key,
                category="hard_to_assign",
                matter=keyword,
                summary=summary,
                departments=lead_depts or sorted({i.department_name for i in matched}),
                evidence=[
                    {
                        "department": i.department_name,
                        "role": i.role,
                        "text": i.duty_text,
                        "source_ref": i.source_ref,
                    }
                    for i in matched[:10]
                ],
                strategy="accountability_query",
                confidence="high" if status == "contested" else "medium",
                conflict_type="主责对立" if status == "contested" else "",
            )
            session.add(finding)
            session.flush()
        else:
            finding = existing

    return {
        "keyword": keyword,
        "status": status,
        "summary": summary,
        "lead_departments": lead_depts,
        "support_departments": sorted({i.department_name for i in supports}),
        "matched_count": len(matched),
        "finding_id": finding.id if finding else None,
        "items": [
            {
                "id": i.id,
                "department_name": i.department_name,
                "matter_title": i.matter_title,
                "role": i.role,
                "source_ref": i.source_ref,
            }
            for i in matched
        ],
    }


def query_accountability_for_materials(
    session: Session,
    *,
    material_ids: list[int],
    keyword: str,
    audit_review_id: int | None = None,
) -> dict:
    """难定责查询（新路径）：在勾选材料范围内看主责是否唯一。"""
    keyword = (keyword or "").strip()
    if not material_ids:
        return {
            "keyword": keyword,
            "status": "no_match",
            "summary": "未选择材料",
            "lead_departments": [],
            "support_departments": [],
            "matched_count": 0,
            "finding_id": None,
            "items": [],
        }
    items = (
        session.query(DutyItem)
        .filter(DutyItem.material_id.in_(material_ids))
        .all()
    )
    matched = _matched_items(items, keyword)
    status, summary, lead_depts, supports = _summarize(matched)

    finding = None
    if status in {"contested", "vacuum"} and keyword and audit_review_id is not None:
        key = f"hard_to_assign:{keyword}"
        existing = (
            session.query(Finding)
            .filter_by(audit_review_id=audit_review_id, finding_key=key)
            .one_or_none()
        )
        if existing is None:
            finding = Finding(
                audit_review_id=audit_review_id,
                finding_key=key,
                category="hard_to_assign",
                matter=keyword,
                summary=summary,
                departments=lead_depts or sorted({i.department_name for i in matched}),
                evidence=[
                    {
                        "department": i.department_name,
                        "role": i.role,
                        "text": i.duty_text,
                        "source_ref": i.source_ref,
                    }
                    for i in matched[:10]
                ],
                strategy="accountability_query",
                confidence="high" if status == "contested" else "medium",
                conflict_type="主责对立" if status == "contested" else "",
                source_kind="cross_check",
            )
            session.add(finding)
            session.flush()
        else:
            finding = existing

    return {
        "keyword": keyword,
        "status": status,
        "summary": summary,
        "lead_departments": lead_depts,
        "support_departments": sorted({i.department_name for i in supports}),
        "matched_count": len(matched),
        "finding_id": finding.id if finding else None,
        "items": [
            {
                "id": i.id,
                "department_name": i.department_name,
                "matter_title": i.matter_title,
                "role": i.role,
                "source_ref": i.source_ref,
            }
            for i in matched
        ],
    }
