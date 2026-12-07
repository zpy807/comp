from __future__ import annotations

import re
from pathlib import Path

from docx import Document

from ingest.column_map import build_header_index, row_to_item

_ITEM_LINE = re.compile(r"^(\d+)[\.、．]\s*(.+)$")
_SECTION_LINE = re.compile(r"^[一二三四五六七八九十百]+[、.．]")
_QUOTED_MATTER = re.compile(r"「([^」]+)」")
_APPENDIX = re.compile(r"^附[：:]")
_SKIP_PREFIX = re.compile(r"^(说明[：:]|预期问题)")


_BAN_LEAD_RE = re.compile(
    r"不得作为(?:本局|本部门|该局)?主责|"
    r"不得作为(?:本局|本部门)?主办|"
    r"不得由本局作为主责|"
    r"本局不得作为主责|"
    r"不得作为主责部门"
)


def _infer_role(text: str) -> str:
    if _BAN_LEAD_RE.search(text or ""):
        return "不得主责"
    # 点名他局主责、本局配合 → 配合（避免把协同句误判成双主责）
    if re.search(r"本局配合|本部门配合|我局配合", text) and re.search(
        r"由.{2,20}主责|[^本][^局]{0,6}局主责", text
    ):
        return "配合"
    if re.search(r"本局主责|本局主办|本部门主责|本部门主办", text):
        return "主责"
    if re.search(r"(^|[。；;])[^。；;]{0,6}主责|(^|[。；;])[^。；;]{0,6}主办", text):
        return "主责"
    if re.search(r"主责办理|主责对|主责开展|主办", text):
        return "主责"
    if re.search(r"配合|协办", text):
        return "配合"
    return "不明"


def _infer_matter(text: str) -> str:
    quoted = _QUOTED_MATTER.findall(text)
    if quoted:
        return quoted[0].strip()
    # 无书名号时截短句作事项名，便于模糊/难定责挂证据
    compact = re.sub(r"\s+", "", text).strip("。.;；")
    return compact[:36] if compact else ""


def parse_duty_paragraphs(
    lines: list[str],
    *,
    department: str,
    source: str,
) -> list[dict]:
    """解析「1. 本局主责办理「事项」…」段落列举式职责稿。"""
    items: list[dict] = []
    in_appendix = False
    for i, raw in enumerate(lines):
        text = (raw or "").strip()
        if not text:
            continue
        if _APPENDIX.match(text):
            in_appendix = True
            continue
        if in_appendix:
            continue
        if _SECTION_LINE.match(text):
            continue
        if _SKIP_PREFIX.match(text):
            continue
        # 标题行：整行等于部门名
        if department and text == department:
            continue
        if "职责清单" in text or "报送稿" in text or "联审测试" in text:
            continue

        m = _ITEM_LINE.match(text)
        if not m:
            continue
        seq, body = m.group(1), m.group(2).strip()
        if not body:
            continue
        matter = _infer_matter(body)
        role = _infer_role(body)
        items.append(
            {
                "seq": seq,
                "department_name": department,
                "office_name": "",
                "matter_title": matter,
                "duty_text": body,
                "role": role,
                "basis": "",
                "remark": "",
                "source_ref": f"{source}#para={i + 1}",
                "needs_confirm": not matter,
            }
        )
    return items


class DocxDutyParser:
    """从 Word 表格拆职责条目；无表时再试段落列举式。"""

    def parse(self, path: Path, department_hint: str = "") -> list[dict]:
        doc = Document(str(path))
        items: list[dict] = []
        if doc.tables:
            for t_idx, table in enumerate(doc.tables):
                if len(table.rows) < 2:
                    continue
                headers = [c.text.strip() for c in table.rows[0].cells]
                header_index = build_header_index(headers)
                if "matter_title" not in header_index and "duty_text" not in header_index:
                    items.append(
                        {
                            "seq": str(t_idx + 1),
                            "department_name": department_hint,
                            "office_name": "",
                            "matter_title": f"未识别表头表{t_idx + 1}",
                            "duty_text": " | ".join(headers),
                            "role": "不明",
                            "basis": "",
                            "remark": "表头未识别",
                            "source_ref": f"{path.name}#table={t_idx + 1}",
                            "needs_confirm": True,
                        }
                    )
                    continue

                known_cols = set(header_index.values())
                for r_idx, row in enumerate(table.rows[1:], start=1):
                    cells = [c.text.strip() for c in row.cells]
                    if not any(cells):
                        continue
                    unknown = [
                        f"{headers[i]}={cells[i]}"
                        for i in range(min(len(headers), len(cells)))
                        if i not in known_cols and cells[i]
                    ]
                    item = row_to_item(
                        cells,
                        header_index,
                        source_ref=f"{path.name}#table={t_idx + 1}&row={r_idx}",
                        department_hint=department_hint,
                    )
                    if unknown:
                        suffix = "；未映射列：" + "；".join(unknown)
                        item["remark"] = (item.get("remark") or "") + suffix
                    if not item["seq"]:
                        item["seq"] = str(r_idx)
                    items.append(item)
            if items:
                return items

        # 无可用表格：按段落列举拆条
        paras = [p.text for p in doc.paragraphs]
        dept = department_hint
        if not dept:
            for p in paras[:5]:
                t = (p or "").strip()
                if t and "局" in t and len(t) < 40 and "说明" not in t:
                    dept = t
                    break
        para_items = parse_duty_paragraphs(paras, department=dept or "", source=path.name)
        if para_items:
            return para_items

        return [
            {
                "seq": "1",
                "department_name": department_hint,
                "office_name": "",
                "matter_title": "",
                "duty_text": "",
                "role": "不明",
                "basis": "",
                "remark": "无表格且未识别段落条目，待确认",
                "source_ref": f"{path.name}#table=none",
                "needs_confirm": True,
            }
        ]
