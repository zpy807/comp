from __future__ import annotations

from duty_engine.types import FusedFinding

RED_CATEGORIES = {"overlap", "hard_to_assign", "broken_handoff", "conflict"}
YELLOW_CATEGORIES = {"vague", "suspended", "omission"}


def assign_severity(ff: FusedFinding) -> str:
    """红：多主责/难定责/高影响；黄：近义疑似、写不清；绿：可关闭（此处机器侧很少直接绿）。"""
    if ff.category in RED_CATEGORIES and ff.confidence == "high":
        return "red"
    if ff.category in RED_CATEGORIES:
        return "red" if len(ff.channels) >= 2 else "yellow"
    if ff.category in YELLOW_CATEGORIES:
        return "yellow"
    return "yellow"


def build_review_hint(ff: FusedFinding) -> str:
    parts = []
    if ff.category == "overlap":
        parts.append("建议核对各方原文边界，确认是否允许双主办；系统不定谁该主责。")
        parts.append(f"建议找相关部门确认：{'、'.join(ff.departments) or '相关单位'}。")
    elif ff.category == "suspended":
        parts.append("建议补看是否有其他部门在别的表述下写了主办；若确实无人主责，标红退回补写。")
    elif ff.category == "vague":
        parts.append("建议改写为：谁 + 管什么对象 + 做什么动作 + 主办/配合。")
    elif ff.category == "broken_handoff":
        parts.append("建议补齐下游审批/把关职责，或说明申报后的归口部门。")
    elif ff.category == "omission":
        parts.append("此为对照框架增强发现；请确认业务上是否必须有人认领主责。")
    elif ff.category == "hard_to_assign":
        if ff.conflict_type == "真空":
            parts.append("真空：事项无人写主责。请补写唯一主办，或确认是否应拆事项；系统不定谁该主责。")
        else:
            parts.append("出事难定责：请人工指定唯一主责或拆分事项。")
    elif ff.category == "conflict":
        if ff.conflict_type == "一般要求与例外未写清":
            parts.append("一方写原则/例外，一方写绝对口径：请统一边界后再定主责。")
        else:
            parts.append("表述冲突：请对照双方原文，统一角色与流程口径。")

    if "semantic" in ff.channels and "structural" not in ff.channels:
        parts.append("目前主要靠语义通道命中，建议人工复核近义是否确为同一事。")
    if ff.confidence == "low":
        parts.append("把握偏低，已升级人工，勿直接当正式意见。")
    if not parts:
        parts.append("请结合证据链抽查原文后给出人审结论。")
    return " ".join(parts)
