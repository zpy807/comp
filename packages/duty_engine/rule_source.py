# -*- coding: utf-8 -*-
"""规则来源：三入口统一编码与展示文案。"""

from __future__ import annotations

from typing import Any

# 存储/兼容用原始码
SOURCE_MANUAL = "manual"
SOURCE_KNOWLEDGE_BASE = "knowledge_base"
SOURCE_POWER_LIST = "power_list"
SOURCE_FEEDBACK = "feedback_flywheel"

# 对外规范码（API source 字段）
CANON_MANUAL = "manual"
CANON_KB_OR_LIST = "knowledge_extract"
CANON_FEEDBACK = "feedback"

SOURCE_LABEL = {
    CANON_MANUAL: "人工",
    CANON_KB_OR_LIST: "知识库/清单抽取",
    CANON_FEEDBACK: "联审反馈提炼",
}

SOURCE_HINT = {
    CANON_MANUAL: "规则管理里手工新建/编辑；新建默认可直接生效",
    CANON_KB_OR_LIST: "文档或权责清单抽出的草稿 → 待审台",
    CANON_FEEDBACK: "人工确认 finding 后提炼的草稿 → 待审台（不自动生效）",
}

_RAW_TO_CANON = {
    SOURCE_MANUAL: CANON_MANUAL,
    "human": CANON_MANUAL,
    SOURCE_KNOWLEDGE_BASE: CANON_KB_OR_LIST,
    SOURCE_POWER_LIST: CANON_KB_OR_LIST,
    "knowledge_extract": CANON_KB_OR_LIST,
    "kb": CANON_KB_OR_LIST,
    "list_extract": CANON_KB_OR_LIST,
    SOURCE_FEEDBACK: CANON_FEEDBACK,
    "feedback": CANON_FEEDBACK,
    "review_feedback": CANON_FEEDBACK,
}


def canonicalize_rule_source(raw: str | None) -> str:
    text = (raw or "").strip()
    if not text:
        return CANON_MANUAL
    return _RAW_TO_CANON.get(text, text if text in SOURCE_LABEL else CANON_MANUAL)


def rule_source_label(raw: str | None) -> str:
    return SOURCE_LABEL.get(canonicalize_rule_source(raw), SOURCE_LABEL[CANON_MANUAL])


def rule_source_hint(raw: str | None) -> str:
    return SOURCE_HINT.get(canonicalize_rule_source(raw), SOURCE_HINT[CANON_MANUAL])


def resolve_rule_source(
    *,
    source: str | None = None,
    definition: dict | None = None,
    provenance: dict | None = None,
) -> str:
    """从规则列 / provenance / definition 解析来源。

    列上有明确非人工来源时以列为准；否则看 provenance（兼容旧数据只写了 provenance）。
    """
    prov = provenance if isinstance(provenance, dict) else None
    if not prov and isinstance(definition, dict):
        raw_prov = definition.get("provenance")
        prov = raw_prov if isinstance(raw_prov, dict) else None
    from_prov = ""
    if prov:
        from_prov = canonicalize_rule_source(prov.get("entry") or prov.get("source"))
    from_col = canonicalize_rule_source(source) if (source or "").strip() else ""
    if from_col and from_col != CANON_MANUAL:
        return from_col
    if from_prov:
        return from_prov
    return from_col or CANON_MANUAL


def attach_provenance(
    definition: dict | None,
    *,
    entry: str,
    source_refs: list | None = None,
    extra: dict[str, Any] | None = None,
) -> dict:
    """写入 definition.provenance，并返回新 definition。"""
    out = dict(definition or {})
    canon = canonicalize_rule_source(entry)
    prov = dict(out.get("provenance") or {})
    prov["entry"] = canon
    # 保留原始入口码便于追溯
    if entry and entry != canon:
        prov["entry_raw"] = entry
    if source_refs is not None:
        prov["source_refs"] = list(source_refs)
    if extra:
        prov.update(extra)
    out["provenance"] = prov
    return out


def source_payload(raw: str | None) -> dict[str, str]:
    canon = canonicalize_rule_source(raw)
    return {
        "source": canon,
        "source_label": SOURCE_LABEL[canon],
        "source_hint": SOURCE_HINT[canon],
    }
