"""字段级溯源：把 source_ref 解析成可点回的结构化锚点。

对标市场调研「溯源 ≠ 审计 ≠ 治理」：这里只做溯源层（字段来自哪一页/表/行）。
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import parse_qs


_ROW_RE = re.compile(r"(?:^|[&#?])row=(\d+)", re.I)
_TABLE_RE = re.compile(r"(?:^|[&#?])table=([^&#]+)", re.I)
_PAGE_RE = re.compile(r"(?:^|[&#?])page=([^&#]+)", re.I)
_SLIDE_RE = re.compile(r"(?:^|[&#?])slide=(\d+)", re.I)
_CELL_RE = re.compile(r"(?:^|[&#?])cell=([^&#]+)", re.I)


def parse_source_ref(source_ref: str | None) -> dict[str, Any]:
    """解析 `文件名#table=1&row=3` / `file.csv#row=2` 一类锚点。"""
    raw = (source_ref or "").strip()
    out: dict[str, Any] = {
        "source_ref": raw,
        "source_file": "",
        "locator": {},
        "display": raw or "（无出处）",
    }
    if not raw:
        return out

    if "#" in raw:
        file_part, frag = raw.split("#", 1)
    else:
        file_part, frag = raw, ""
    out["source_file"] = file_part.strip()

    locator: dict[str, Any] = {}
    if frag:
        # 兼容 query 风格与简单 key=value
        qs = parse_qs(frag.replace("&", "&"), keep_blank_values=True)
        for k, vals in qs.items():
            if vals:
                locator[k] = vals[0]
        m = _ROW_RE.search(frag)
        if m:
            locator["row"] = int(m.group(1))
        m = _TABLE_RE.search(frag)
        if m:
            locator["table"] = m.group(1)
        m = _PAGE_RE.search(frag)
        if m:
            locator["page"] = m.group(1)
        m = _SLIDE_RE.search(frag)
        if m:
            locator["slide"] = int(m.group(1))
        m = _CELL_RE.search(frag)
        if m:
            locator["cell"] = m.group(1)

    out["locator"] = locator
    parts = [out["source_file"]] if out["source_file"] else []
    if "table" in locator:
        parts.append(f"表{locator['table']}")
    if "page" in locator:
        parts.append(f"第{locator['page']}页")
    if "slide" in locator:
        parts.append(f"第{locator['slide']}页幻灯片")
    if "row" in locator:
        parts.append(f"第{locator['row']}行")
    if "cell" in locator:
        parts.append(f"单元格{locator['cell']}")
    out["display"] = " · ".join(parts) if parts else raw
    return out


def enrich_evidence(ev: dict[str, Any]) -> dict[str, Any]:
    """给证据字典补上 provenance 字段，不覆盖已有同名键。"""
    if not isinstance(ev, dict):
        return ev
    if ev.get("knowledge_hits") is not None or ev.get("pair_scores") is not None:
        return ev
    prov = parse_source_ref(ev.get("source_ref"))
    merged = {**ev}
    merged.setdefault("source_file", prov["source_file"])
    merged.setdefault("source_locator", prov["locator"])
    merged.setdefault("source_display", prov["display"])
    return merged


def evidence_from_item(item: Any, **extra: Any) -> dict[str, Any]:
    """从职责条目生成带溯源的证据。"""
    base = {
        "department": getattr(item, "department_name", None) or extra.get("department"),
        "office": getattr(item, "office_name", None),
        "matter": getattr(item, "matter_title", None) or extra.get("matter"),
        "role": getattr(item, "role", None),
        "text": getattr(item, "duty_text", None),
        "source_ref": getattr(item, "source_ref", None) or "",
    }
    base.update({k: v for k, v in extra.items() if v is not None})
    return enrich_evidence(base)
