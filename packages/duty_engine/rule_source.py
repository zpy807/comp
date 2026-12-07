# -*- coding: utf-8 -*-
"""规则来源：四入口统一编码与展示文案。"""

from __future__ import annotations

from typing import Any

# 存储用原始码
SOURCE_MANUAL = "manual"
SOURCE_KNOWLEDGE_BASE = "knowledge_base"
SOURCE_POWER_LIST = "power_list"
SOURCE_FEEDBACK = "feedback_flywheel"

# 对外规范码（API source / source_canon）
CANON_MANUAL = "manual"
CANON_POWER_LIST = "power_list"
CANON_KNOWLEDGE = "knowledge_extract"
CANON_FEEDBACK = "feedback"

SOURCE_LABEL = {
    CANON_MANUAL: "人工维护",
    CANON_POWER_LIST: "清单导入",
    CANON_KNOWLEDGE: "知识库抽取",
    CANON_FEEDBACK: "飞轮",
}

SOURCE_HINT = {
    CANON_MANUAL: "规则管理里手工新建或编辑",
    CANON_POWER_LIST: "从权责清单文件抽出",
    CANON_KNOWLEDGE: "从知识库文档抽出",
    CANON_FEEDBACK: "从人审反馈提炼（不自动生效）",
}

_RAW_TO_CANON = {
    SOURCE_MANUAL: CANON_MANUAL,
    "human": CANON_MANUAL,
    "人工": CANON_MANUAL,
    "人工维护": CANON_MANUAL,
    SOURCE_POWER_LIST: CANON_POWER_LIST,
    "list_extract": CANON_POWER_LIST,
    "清单导入": CANON_POWER_LIST,
    SOURCE_KNOWLEDGE_BASE: CANON_KNOWLEDGE,
    "knowledge_extract": CANON_KNOWLEDGE,
    "kb": CANON_KNOWLEDGE,
    "知识库抽取": CANON_KNOWLEDGE,
    # 旧版曾把清单与知识库收成一类；无更细线索时按知识库展示
    "kb_or_list": CANON_KNOWLEDGE,
    SOURCE_FEEDBACK: CANON_FEEDBACK,
    "feedback": CANON_FEEDBACK,
    "review_feedback": CANON_FEEDBACK,
    "飞轮": CANON_FEEDBACK,
    "联审反馈提炼": CANON_FEEDBACK,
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
    """从规则列 / provenance 解析来源。

    优先看 provenance.entry_raw（接受待审时留下的原始入口，如 power_list），
    避免旧数据把清单导入收成 knowledge_extract 后分不清。
    """
    prov = provenance if isinstance(provenance, dict) else None
    if not prov and isinstance(definition, dict):
        raw_prov = definition.get("provenance")
        prov = raw_prov if isinstance(raw_prov, dict) else None

    if prov:
        raw_entry = (prov.get("entry_raw") or "").strip()
        if raw_entry:
            return canonicalize_rule_source(raw_entry)

    from_col = canonicalize_rule_source(source) if (source or "").strip() else ""
    if from_col and from_col != CANON_MANUAL:
        return from_col

    if prov:
        from_prov = canonicalize_rule_source(prov.get("entry") or prov.get("source"))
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
    # 保留原始入口码便于追溯（尤其是清单导入）
    if entry and entry.strip():
        prov["entry_raw"] = (entry or "").strip()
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
