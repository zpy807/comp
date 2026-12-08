"""知识库 parser_engine_rules 解析。"""

from __future__ import annotations

from typing import Any


def resolve_parser_engine(
    file_type: str,
    chunking_config: dict[str, Any] | None,
    *,
    request_engine: str = "",
) -> tuple[str, dict[str, Any]]:
    """返回 (engine, overrides)。

    显式 request_engine 优先；否则按 KB rules 匹配 file_types。
    """
    ft = (file_type or "").lower().lstrip(".")
    overrides: dict[str, Any] = {}
    cfg = chunking_config or {}
    rules = cfg.get("parser_engine_rules") or []
    matched_engine = ""
    for rule in rules:
        if not isinstance(rule, dict):
            continue
        types = [str(t).lower().lstrip(".") for t in (rule.get("file_types") or [])]
        if types and ft not in types:
            continue
        eng = (rule.get("engine") or "").strip()
        if eng:
            matched_engine = eng
        # xlsx 表头只对 builtin/空引擎生效
        if "xlsx_first_row_as_header" in rule and ft in ("xlsx", "xls"):
            if not eng or eng == "builtin":
                overrides["xlsx_first_row_as_header"] = rule.get("xlsx_first_row_as_header")
        if "pdf_force_scanned" in rule and ft == "pdf":
            overrides["pdf_force_scanned"] = rule.get("pdf_force_scanned")
        if "xlsx_percent_as_text" in rule and ft in ("xlsx", "xls"):
            overrides["xlsx_percent_as_text"] = rule.get("xlsx_percent_as_text")
        # 其它覆盖透传
        for k, v in rule.items():
            if k in ("file_types", "engine", "xlsx_first_row_as_header", "pdf_force_scanned"):
                continue
            if k.startswith("odl_") or k.startswith("anydoc_") or k.startswith("xlsx_") or k.startswith("pdf_"):
                overrides[k] = v
    engine = (request_engine or matched_engine or "").strip()
    if not engine:
        engine = _prefer_anydoc(ft)
    return engine, overrides


def _prefer_anydoc(file_type: str) -> str:
    """已链接 anydoc 时，非 PDF / 非 simple 的 office 格式默认走 anydoc（对齐 Ragbase）。"""
    try:
        from ragbase.docparser import anydoc_adapter
        from ragbase.docparser.simple_reader import SIMPLE_TYPES

        ft = (file_type or "").lower().lstrip(".")
        # Go：simple 格式与 PDF 不走 prefer-anydoc
        if ft in SIMPLE_TYPES or ft == "pdf":
            return ""
        ok, _ = anydoc_adapter.anydoc_available()
        if ok and anydoc_adapter.supports(ft):
            return "anydoc"
    except Exception:
        pass
    return ""


def intersect_source_blocks(
    blocks: list[dict[str, Any]],
    start: int,
    end: int,
) -> list[dict[str, Any]]:
    """按 markdown 区间求交得到分块 locators。"""
    out: list[dict[str, Any]] = []
    for b in blocks or []:
        bs = int(b.get("start") or 0)
        be = int(b.get("end") or 0)
        if be <= start or bs >= end:
            continue
        loc = dict(b.get("locator") or {})
        quote_start = max(bs, start)
        quote_end = min(be, end)
        loc["quote_start"] = quote_start
        loc["quote_end"] = quote_end
        out.append(loc)
    return out
