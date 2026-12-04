# -*- coding: utf-8 -*-
"""从权责清单表格条目抽取审核规则草稿（coverage / overlap）。

完整性：每个部门段有条目；每条主项各生成一条覆盖规则（不再整部门打包）。
有效性：事项类型合法或空；definition 过闸门 schema；归属节点可解析。
正确性：coverage 事项来自该部门原文；overlap 仅在多家同名事项时提出。
"""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from typing import Any

from sqlalchemy.orm import Session

from common.models import RuleSuggestion
from duty_engine.rule_propose import create_suggestion

_KNOWN_POWER_TYPES = {
    "行政处罚",
    "行政许可",
    "行政强制",
    "行政确认",
    "行政裁决",
    "行政征收",
    "行政规划",
    "行政奖励",
    "行政给付",
    "其他权力",
}


def _norm_title(text: str) -> str:
    return re.sub(r"\s+", "", (text or "").strip())


def validate_power_list_items(
    items: list[dict],
    *,
    org_sections: list[dict] | None = None,
) -> dict[str, Any]:
    """抽取前闸门：完整 / 有效。返回 report，errors 非空则不应写规则。"""
    errors: list[str] = []
    warnings: list[str] = []
    parents = [i for i in items if not i.get("is_sub_item")]
    if not parents:
        errors.append("没有可抽取的职权主项")
        return {"ok": False, "errors": errors, "warnings": warnings, "stats": {}}

    missing_dept = sum(1 for i in parents if not (i.get("department_name") or "").strip())
    missing_matter = sum(1 for i in parents if not (i.get("matter_title") or "").strip())
    missing_ref = sum(1 for i in parents if not (i.get("source_ref") or "").strip())
    if missing_dept:
        errors.append(f"{missing_dept} 条主项缺少部门")
    if missing_matter:
        errors.append(f"{missing_matter} 条主项缺少事项名称")
    if missing_ref:
        errors.append(f"{missing_ref} 条主项缺少出处")

    bad_type = 0
    for i in parents:
        pt = (i.get("power_type") or "").strip()
        if pt and pt not in _KNOWN_POWER_TYPES:
            bad_type += 1
    if bad_type:
        warnings.append(f"{bad_type} 条事项类型不在常见枚举内（仍抽取）")

    by_dept: dict[str, int] = defaultdict(int)
    for i in parents:
        by_dept[(i.get("department_name") or "").strip()] += 1

    if org_sections:
        for sec in org_sections:
            name = (sec.get("primary") or "").strip()
            if name and by_dept.get(name, 0) == 0:
                warnings.append(f"部门段「{name}」下没有职权条目")

    empty_depts = [d for d, c in by_dept.items() if d and c == 0]
    if empty_depts:
        warnings.append(f"{len(empty_depts)} 个部门无条目")

    stats = {
        "parent_count": len(parents),
        "sub_count": sum(1 for i in items if i.get("is_sub_item")),
        "dept_count": len([d for d in by_dept if d]),
        "by_dept": dict(by_dept),
    }
    return {
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "stats": stats,
    }


def _slug(check_type: str, text: str) -> str:
    label = {"coverage": "工作覆盖", "overlap": "重叠"}.get(check_type, check_type)
    short = _norm_title(text)[:18] or hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]
    return f"{label}·{short}"


def _matter_key(dept: str, title: str, seq: str, source_ref: str) -> str:
    raw = f"{dept}|{seq}|{title}|{source_ref}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def _coverage_definition(
    dept: str,
    matter: str,
    *,
    power_type: str = "",
    sub_items: list[str] | None = None,
) -> dict:
    subs = [s for s in (sub_items or []) if (s or "").strip()]
    look = [matter] + subs[:8]
    type_hint = f"事项类型：{power_type}" if power_type else "权责清单联审"
    return {
        "intent": f"检查「{dept}」职权事项「{matter}」是否被材料覆盖",
        "applies_when": [
            f"审核部门为「{dept}」的职责材料时",
            type_hint,
        ],
        "look_for": look[:10] or [dept],
        "ask_claims": [
            {"id": "matter", "q": f"材料是否写明职权事项「{matter}」？列出原文。"},
            {"id": "roles", "q": "该事项是否明确主责部门？"},
        ],
        "pass_example": f"材料中能对应到「{matter}」并写清主责",
        "fail_example": f"清单事项「{matter}」在材料中找不到对应主责表述",
        "exceptions": [],
        "decide": f"若材料遗漏「{dept}」清单事项「{matter}」则命中 coverage",
        "severity": "major",
        "evidence_need": "必须引用权责清单事项名称与材料原文",
        "detectors": {
            "coverage_matters": [matter],
            "deontic": "role",
            "subject": dept,
            "power_type": power_type,
            "sub_items": subs[:20],
        },
        "coverage_matters": [matter],
    }


def _overlap_definition(matter: str, depts: list[str], refs: list[dict]) -> dict:
    return {
        "intent": f"检查事项「{matter}」是否被多家同时写主责",
        "applies_when": [
            f"多家材料出现事项「{matter}」时",
            f"涉及部门：{'、'.join(depts)}",
        ],
        "look_for": ["主责", "主办", matter],
        "ask_claims": [
            {"id": "excerpt", "q": f"哪些部门把「{matter}」写成了主责/主办？"},
            {"id": "roles", "q": "是否存在双主责？"},
        ],
        "pass_example": "仅一家主责，其余配合或不涉及",
        "fail_example": f"{'、'.join(depts)} 均写主责",
        "exceptions": [],
        "decide": f"若两家及以上对「{matter}」均写主责则命中 overlap",
        "severity": "major",
        "evidence_need": "引用各方职责原文短句",
        "detectors": {
            "deontic": "role",
            "action_excerpt": matter[:80],
            "subject": "、".join(depts[:4]),
        },
    }


def _clear_stale_power_list_suggestions(session: Session, scene_id: int) -> int:
    """重新抽取时清掉本场景未审结的权责清单草稿，避免旧打包规则残留。"""
    rows = (
        session.query(RuleSuggestion)
        .filter_by(scene_id=scene_id, source="power_list")
        .filter(RuleSuggestion.status.in_(("pending", "failed_gate", "redundant")))
        .all()
    )
    n = len(rows)
    for row in rows:
        session.delete(row)
    if n:
        session.flush()
    return n


def propose_rules_from_power_list(
    session: Session,
    *,
    scene_id: int,
    items: list[dict],
    dept_node_ids: dict[str, int],
    org_sections: list[dict] | None = None,
    actor: str = "system",
    max_matters_per_rule: int = 120,  # 兼容旧参数；逐项模式下不再打包
    include_sub_items_in_coverage: bool = True,
    replace_pending: bool = True,
) -> tuple[list[RuleSuggestion], dict[str, Any]]:
    """
    主入口：表格条目 → 每条主项一条 coverage + 跨部门同名 overlap → 闸门 → 待审。
    返回 (suggestions, gate_report)。
    """
    report = validate_power_list_items(items, org_sections=org_sections)
    if not report["ok"]:
        return [], report

    cleared = 0
    if replace_pending:
        cleared = _clear_stale_power_list_suggestions(session, scene_id)

    parents = [i for i in items if not i.get("is_sub_item")]
    subs = [i for i in items if i.get("is_sub_item")]

    # 子项挂到「同部门 + 父事项名」下，写入 look_for
    subs_by_parent: dict[tuple[str, str], list[str]] = defaultdict(list)
    if include_sub_items_in_coverage:
        for it in subs:
            dept = (it.get("department_name") or "").strip()
            parent = (it.get("parent_matter") or "").strip()
            title = (it.get("matter_title") or "").strip()
            if not dept or not parent or not title:
                continue
            bucket = subs_by_parent[(dept, parent)]
            if title not in bucket:
                bucket.append(title)

    suggestions: list[RuleSuggestion] = []
    skipped_no_owner = 0
    skipped_empty = 0
    coverage_count = 0
    seen_matter_keys: set[str] = set()

    title_depts: dict[str, set[str]] = defaultdict(set)
    title_refs: dict[str, list[dict]] = defaultdict(list)

    for it in parents:
        dept = (it.get("department_name") or "").strip()
        title = (it.get("matter_title") or "").strip()
        if not dept or not title:
            skipped_empty += 1
            continue
        owner_id = dept_node_ids.get(dept)
        if owner_id is None and it.get("_org_node_id") is not None:
            owner_id = int(it["_org_node_id"])
        if owner_id is None:
            skipped_no_owner += 1
            continue

        seq = str(it.get("seq") or "").strip()
        source_ref = (it.get("source_ref") or "").strip()
        power_type = (it.get("power_type") or "").strip()
        mkey = _matter_key(dept, title, seq, source_ref)
        if mkey in seen_matter_keys:
            continue
        seen_matter_keys.add(mkey)

        sub_titles = list(subs_by_parent.get((dept, title)) or [])
        ref = {
            "span_id": source_ref,
            "quote": f"{dept}|{power_type}|{title}"[:200],
            "department": dept,
            "power_type": power_type,
            "seq": seq,
        }
        sug = create_suggestion(
            session,
            scene_id=scene_id,
            source="power_list",
            check_type="coverage",
            proposed_scope_level="department",
            proposed_scope_dept_ids=[owner_id],
            proposed_scope_all_in_level=False,
            definition=_coverage_definition(
                dept, title, power_type=power_type, sub_items=sub_titles
            ),
            source_refs=[ref],
            support_stats={
                "proposer": actor,
                "pipeline": "xlsx-table→coverage-per-matter",
                "matter_count": 1,
                "power_type": power_type,
                "sub_item_count": len(sub_titles),
                "seq": seq,
                "algo": "power-list-per-matter",
            },
            proposed_owner_dept_id=owner_id,
            proposed_rule_key=_slug("coverage", f"{dept}-{title}"),
            created_from_knowledge_id=f"power_list:matter:{mkey}",
        )
        suggestions.append(sug)
        coverage_count += 1

        title_depts[title].add(dept)
        if len(title_refs[title]) < 6:
            title_refs[title].append(ref)

    overlap_count = 0
    for title, depts in sorted(title_depts.items(), key=lambda x: (-len(x[1]), x[0])):
        if len(depts) < 2:
            continue
        dept_list = sorted(depts)
        owner_ids = []
        for d in dept_list:
            nid = dept_node_ids.get(d)
            if nid is not None and nid not in owner_ids:
                owner_ids.append(nid)
        if len(owner_ids) < 2:
            continue
        sug = create_suggestion(
            session,
            scene_id=scene_id,
            source="power_list",
            check_type="overlap",
            proposed_scope_level="department",
            proposed_scope_dept_ids=owner_ids,
            proposed_scope_all_in_level=False,
            definition=_overlap_definition(title, dept_list, title_refs.get(title) or []),
            source_refs=list(title_refs.get(title) or []),
            support_stats={
                "proposer": actor,
                "pipeline": "xlsx-table→overlap",
                "departments": dept_list,
                "algo": "power-list-per-matter",
            },
            proposed_owner_dept_id=owner_ids[0],
            proposed_rule_key=_slug("overlap", title),
            created_from_knowledge_id=f"power_list:overlap:{_norm_title(title)[:40]}",
        )
        suggestions.append(sug)
        overlap_count += 1

    pending = sum(1 for s in suggestions if s.status == "pending")
    failed = sum(1 for s in suggestions if s.status == "failed_gate")
    report["extraction"] = {
        "mode": "per_matter",
        "coverage_matters": coverage_count,
        "skipped_no_owner": skipped_no_owner,
        "skipped_empty": skipped_empty,
        "overlap_matters": overlap_count,
        "suggestion_count": len(suggestions),
        "pending": pending,
        "failed_gate": failed,
        "cleared_stale": cleared,
        "parent_total": len(parents),
        # 兼容旧字段名，便于前端/旧测试读取
        "coverage_depts": len({(i.get("department_name") or "") for i in parents if i.get("department_name")}),
    }
    bad_owner = [s.id for s in suggestions if s.status == "pending" and not s.proposed_owner_dept_id]
    if bad_owner:
        report["warnings"].append(f"{len(bad_owner)} 条 pending 缺少归属（不应发生）")
    # 正确性：覆盖规则应接近主项数量（允许少量无归属跳过）
    if coverage_count + skipped_no_owner + skipped_empty < len(parents) * 0.95:
        report["warnings"].append(
            f"覆盖规则 {coverage_count} 明显少于主项 {len(parents)}（跳过无归属 {skipped_no_owner}）"
        )
    report["ok"] = report["ok"] and pending > 0
    return suggestions, report
