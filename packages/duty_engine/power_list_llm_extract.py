# -*- coding: utf-8 -*-
"""权责/职责清单：整齐 Excel 走表格解析；Word/乱版用大模型补抽事项。"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from common.adapters import NullLlmClient
from duty_engine.remote_llm import (
    MockDutyLlmClient,
    OpenAICompatibleDutyClient,
    duty_llm_enabled,
    get_duty_chat_client,
    message_content,
)

_STRUCTURED_FORMATS = {
    "xlsx_sections",
    "xlsx",
    "rich_docx",
    "csv",
}


def _needs_llm_extract(parsed: dict[str, Any]) -> bool:
    fmt = str(parsed.get("format") or "")
    items = list(parsed.get("items") or [])
    if fmt in _STRUCTURED_FORMATS and len(items) >= 5:
        return False
    # 大纲/散文/回退或条目过少
    if fmt in {"outline", "docx_fallback", "pdf_outline", "pdf_fallback"}:
        return True
    if len(items) < 3:
        return True
    # 事项名过短或大量 needs_confirm
    weak = sum(
        1
        for it in items
        if it.get("needs_confirm")
        or len(str(it.get("matter_title") or "")) < 4
    )
    return weak >= max(2, len(items) // 2)


def _read_plaintext(path: Path, limit: int = 12000) -> str:
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix in {".docx", ".doc"}:
        from docx import Document

        doc = Document(str(path))
        paras = [p.text.strip() for p in doc.paragraphs if p.text and p.text.strip()]
        for table in doc.tables:
            for row in table.rows:
                cells = [c.text.strip() for c in row.cells if c.text and c.text.strip()]
                if cells:
                    paras.append(" | ".join(cells))
        text = "\n".join(paras)
    elif suffix == ".pdf":
        try:
            from pypdf import PdfReader

            reader = PdfReader(str(path))
            text = "\n".join((page.extract_text() or "") for page in reader.pages)
        except Exception:
            text = path.read_bytes()[:limit].decode("utf-8", errors="ignore")
    elif suffix in {".xlsx", ".xlsm"}:
        try:
            import openpyxl

            wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
            lines: list[str] = []
            for ws in wb.worksheets:
                for row in ws.iter_rows(values_only=True):
                    cells = [str(c).strip() for c in row if c is not None and str(c).strip()]
                    if cells:
                        lines.append(" | ".join(cells))
                    if sum(len(x) for x in lines) >= limit:
                        break
            text = "\n".join(lines)
        except Exception:
            text = ""
    else:
        text = path.read_text(encoding="utf-8", errors="ignore")
    return text[:limit]


def _parse_json_array(raw: str) -> list[dict[str, Any]]:
    text = (raw or "").strip()
    if not text:
        return []
    # 去掉 ```json 围栏
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    if fence:
        text = fence.group(1).strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\[[\s\S]*\]", text)
        if not m:
            return []
        try:
            data = json.loads(m.group(0))
        except json.JSONDecodeError:
            return []
    if not isinstance(data, list):
        return []
    return [x for x in data if isinstance(x, dict)]


def llm_extract_power_list_items(
    path: Path,
    *,
    department_hint: str = "",
    client: Any | None = None,
) -> list[dict[str, Any]]:
    """调用大模型从正文抽出事项列表。"""
    client = client if client is not None else get_duty_chat_client()
    if isinstance(client, NullLlmClient):
        return []
    text = _read_plaintext(path)
    if not text.strip():
        return []

    prompt = (
        "你是权责清单结构化助手。从下面材料中抽出事项条目，返回 JSON 数组，"
        "每项字段：department_name, matter_title, duty_text, role, power_type。"
        "role 取 主责/配合/不明；不要编造材料没有的事项。\n"
        f"部门提示：{department_hint or '（无）'}\n"
        f"材料：\n{text}\n"
    )

    if isinstance(client, MockDutyLlmClient):
        # mock：按行号粗提「1. …」句，便于无密钥联调
        from ingest.docx_parser import parse_duty_paragraphs

        rows = parse_duty_paragraphs(
            text.splitlines(),
            department=department_hint or "",
            source=path.name,
        )
        for r in rows:
            r.setdefault("power_type", "")
            r["role"] = r.get("role") or "主责"
        return rows

    if not isinstance(client, OpenAICompatibleDutyClient):
        # 启发式客户端只有 suggest
        raw = client.suggest(prompt)
        rows = _parse_json_array(raw)
    else:
        resp = client.chat(
            [
                {
                    "role": "system",
                    "content": "只输出 JSON 数组，不要解释。",
                },
                {"role": "user", "content": prompt},
            ],
            temperature=0.1,
            max_tokens=4096,
            purpose="power_list_llm_extract",
        )
        rows = _parse_json_array(message_content(resp))

    out: list[dict[str, Any]] = []
    for i, row in enumerate(rows, start=1):
        matter = str(row.get("matter_title") or "").strip()
        if not matter:
            continue
        dept = str(row.get("department_name") or department_hint or "").strip()
        out.append(
            {
                "seq": str(row.get("seq") or i),
                "department_name": dept,
                "office_name": str(row.get("office_name") or ""),
                "matter_title": matter,
                "duty_text": str(row.get("duty_text") or matter),
                "role": str(row.get("role") or "主责"),
                "basis": str(row.get("basis") or ""),
                "remark": "llm_extract",
                "source_ref": f"{path.name}#llm={i}",
                "needs_confirm": False,
                "power_type": str(row.get("power_type") or ""),
            }
        )
    return out


def enrich_power_list_parsed(
    parsed: dict[str, Any],
    path: Path,
    *,
    department_hint: str = "",
    client: Any | None = None,
) -> dict[str, Any]:
    """
    若非模型解析偏弱且启用了大模型，则用 LLM 补抽并合并事项。
    Excel 等结构化结果默认不动。
    """
    if not duty_llm_enabled():
        parsed = dict(parsed)
        parsed["llm_extract"] = {"applied": False, "reason": "DUTY_LLM_ENABLED=0"}
        return parsed
    if not _needs_llm_extract(parsed):
        parsed = dict(parsed)
        parsed["llm_extract"] = {"applied": False, "reason": "structured_ok"}
        return parsed

    client = client if client is not None else get_duty_chat_client()
    extracted = llm_extract_power_list_items(
        path, department_hint=department_hint, client=client
    )
    parsed = dict(parsed)
    if not extracted:
        parsed["llm_extract"] = {"applied": False, "reason": "empty_or_no_client"}
        return parsed

    # 合并：LLM 结果优先补全新事项名
    existing = {(it.get("department_name"), it.get("matter_title")) for it in (parsed.get("items") or [])}
    merged = list(parsed.get("items") or [])
    added = 0
    for it in extracted:
        key = (it.get("department_name"), it.get("matter_title"))
        if key in existing:
            continue
        existing.add(key)
        merged.append(it)
        added += 1
    parsed["items"] = merged
    parsed["llm_extract"] = {
        "applied": True,
        "added": added,
        "extracted": len(extracted),
        "format_before": parsed.get("format"),
    }
    if added:
        parsed["format"] = f"{parsed.get('format')}+llm"
    return parsed
