from __future__ import annotations

import re
from typing import Any

from duty_engine.types import FusedFinding

# 风险等级排序：红优先
SEVERITY_RANK = {"red": 0, "yellow": 1, "green": 2}

# 给人看的分档含义（与联审提示词口径一致）
SEVERITY_MEANING = {
    "red": "红档（高风险）：牵涉面大、易出事难追责、表述直接打架，或多部门主责冲突，应优先处理。",
    "yellow": "黄档（需复核）：需要改写或人工再看，但暂不至于立刻造成重大定责风险。",
    "green": "绿档（提示）：仅作提示，一般可关闭或确认例外。",
}

SEVERITY_SHORT = {"red": "红档", "yellow": "黄档", "green": "绿档"}

_SEVERITY_ALIASES = {
    "red": "red",
    "红": "red",
    "高": "red",
    "高风险": "red",
    "严重": "red",
    "major": "red",
    "yellow": "yellow",
    "黄": "yellow",
    "中": "yellow",
    "中风险": "yellow",
    "一般": "yellow",
    "minor": "yellow",
    "green": "green",
    "绿": "green",
    "低": "green",
    "低风险": "green",
}


def normalize_severity(value: str | None) -> str:
    """把大模型可能写出的各种叫法收成 red / yellow / green。"""
    raw = (value or "").strip().lower()
    if not raw:
        return ""
    if raw in SEVERITY_RANK:
        return raw
    return _SEVERITY_ALIASES.get(raw) or _SEVERITY_ALIASES.get((value or "").strip()) or ""


def pick_severity(values: list[str] | None) -> str:
    """多条判定里取最高风险；都没有则黄（不按问题类型推断）。"""
    normalized = [normalize_severity(v) for v in (values or [])]
    chosen = [v for v in normalized if v in SEVERITY_RANK]
    if not chosen:
        return "yellow"
    return min(chosen, key=lambda s: SEVERITY_RANK[s])


def assign_severity(ff: FusedFinding) -> str:
    """落库前的风险等级：只用大模型已给出的判定，绝不按问题类型映射。"""
    # fusion 会把命中上的 severity 写到 FusedFinding.severity；这里再规范化一次
    return pick_severity([ff.severity]) if ff.severity else "yellow"


_SEVERITY_PREFIX_RE = re.compile(
    r"^(?:红档|黄档|绿档)(?:（[^）]*）)?\s*[—\-：:]\s*"
    r"(?:牵涉面大[^。]*。|需要改写[^。]*。|仅作提示[^。]*。)?\s*"
    r"(?:本条依据[：:]\s*)?",
    re.S,
)


def strip_severity_meaning_prefix(text: str) -> str:
    """去掉已拼接的「黄档（需复核）：…本条依据：」外壳，只留真正的本条理由。"""
    raw = (text or "").strip()
    if not raw:
        return ""
    # 常见完整模板：含义句 + 本条依据：xxx
    m = re.search(r"本条依据[：:]\s*(.+)$", raw, flags=re.S)
    if m:
        return m.group(1).strip().rstrip("。") + "。" if m.group(1).strip() else ""
    cleaned = _SEVERITY_PREFIX_RE.sub("", raw).strip()
    # 若整段就是分档含义本身，视为无本条依据
    for meaning in SEVERITY_MEANING.values():
        if cleaned.rstrip("。") == meaning.rstrip("。") or raw.rstrip("。") == meaning.rstrip("。"):
            return ""
        # 含义里「红档（高风险）：」后半段
        tail = meaning.split("：", 1)[-1].strip()
        if cleaned.rstrip("。") == tail.rstrip("。"):
            return ""
    return cleaned


def explain_severity(
    *,
    severity: str | None,
    confidence: str | None = None,
    departments: list[str] | None = None,
    evidence_text: str = "",
    model_reason: str = "",
    category: str = "",
) -> str:
    """
    只生成「本条为何定成该档」的具体理由，不重复分档含义。
    含义由前端用 SEVERITY_MEANING / 分档标签单独展示一次即可。
    """
    model = strip_severity_meaning_prefix(model_reason)
    if model:
        return model if model.endswith("。") else f"{model}。"

    deps = [str(d).strip() for d in (departments or []) if str(d).strip()]
    conf = (confidence or "").strip().lower()
    conf_zh = {"high": "高", "medium": "中", "low": "偏低"}.get(conf, "")
    evidence_len = len((evidence_text or "").strip())
    sev = normalize_severity(severity) or "yellow"
    bits: list[str] = []
    if sev == "red":
        if len(deps) >= 2:
            bits.append(f"牵涉 {len(deps)} 个部门（{'、'.join(deps)}）")
        elif deps:
            bits.append(f"涉及部门：{'、'.join(deps)}")
        if conf == "high":
            bits.append("模型把握较高")
        elif conf_zh:
            bits.append(f"模型把握{conf_zh}")
        if evidence_len >= 40:
            bits.append("有较充分的原文证据支撑")
        if category in {"overlap", "conflict", "hard_to_assign"}:
            bits.append("属于主责冲突/难定责类问题，定责风险更高")
        if not bits:
            bits.append("按案情影响判定为应优先处理")
    elif sev == "green":
        bits.append("影响有限，可作为提示保留")
        if conf_zh:
            bits.append(f"模型把握{conf_zh}")
    else:
        bits.append("需要改写或复核，但未达到应优先处置的高风险门槛")
        if conf in {"medium", "low"}:
            bits.append(f"模型把握{conf_zh or conf}，建议人审再看")
        elif conf == "high":
            bits.append("虽把握不低，但后果尚未到红档")
        if deps:
            bits.append(f"涉及：{'、'.join(deps)}")
    return "；".join(bits) + "。"


def explain_severity_for_finding(finding: Any) -> str:
    """兼容 ORM Finding / FusedFinding / dict。只返回本条依据，不含分档含义外壳。"""
    if isinstance(finding, dict):
        sev = finding.get("severity")
        conf = finding.get("confidence")
        deps = finding.get("departments") or []
        model_reason = finding.get("severity_reason") or ""
        category = finding.get("category") or ""
        evidence = finding.get("evidence") or []
    else:
        sev = getattr(finding, "severity", None)
        conf = getattr(finding, "confidence", None)
        deps = getattr(finding, "departments", None) or []
        model_reason = getattr(finding, "severity_reason", None) or ""
        category = getattr(finding, "category", None) or ""
        evidence = getattr(finding, "evidence", None) or []
    # 库里若已有完整「含义+依据」，先剥掉外壳，避免前端再叠一层
    only = strip_severity_meaning_prefix(str(model_reason or ""))
    if only:
        return only if only.endswith("。") else f"{only}。"
    evidence_text = ""
    if isinstance(evidence, list):
        evidence_text = "；".join(
            str((e or {}).get("text") or "") for e in evidence if isinstance(e, dict)
        )
    elif isinstance(evidence, str):
        evidence_text = evidence
    return explain_severity(
        severity=sev,
        confidence=conf,
        departments=list(deps) if isinstance(deps, list) else [],
        evidence_text=evidence_text,
        model_reason="",
        category=str(category or ""),
    )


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
    if ff.severity == "red":
        parts.append("大模型判定为高风险，建议优先处理。")
    if not parts:
        parts.append("请结合证据链抽查原文后给出人审结论。")
    return " ".join(parts)
