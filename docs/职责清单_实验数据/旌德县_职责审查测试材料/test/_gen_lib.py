# -*- coding: utf-8 -*-
"""联审测试材料生成公共工具：读权责清单、写 Word、写金标。"""

from __future__ import annotations

import json
import re
from collections import OrderedDict
from pathlib import Path

import openpyxl
from docx import Document
from docx.enum.text import WD_LINE_SPACING
from docx.shared import Pt

ROOT = Path(__file__).resolve().parent
XLSX = ROOT.parent.parent / "旌德县2025年权责清单" / "旌德县县级权责清单.xlsx"
if not XLSX.exists():
    XLSX = Path(
        r"D:\project\comp\docs\职责清单_实验数据\旌德县2025年权责清单\旌德县县级权责清单.xlsx"
    )


def short_dept(full: str) -> str:
    return full.split("（")[0].strip()


def load_catalog(path: Path | None = None) -> OrderedDict[str, list[dict]]:
    path = path or XLSX
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    ws = wb["旌德县"]
    depts: OrderedDict[str, list[dict]] = OrderedDict()
    cur = None
    for r in ws.iter_rows(min_row=4, values_only=True):
        a, b, c, d, e = (list(r) + [None] * 5)[:5]
        a = str(a).strip() if a is not None else ""
        if re.match(r"^[一二三四五六七八九十百千]+、", a) and not b and not c:
            cur = re.sub(r"^[一二三四五六七八九十百千]+、", "", a).strip()
            depts[cur] = []
            continue
        if cur and c:
            depts[cur].append(
                {
                    "type": str(b or "").strip(),
                    "matter": str(c).strip(),
                    "sub": str(d or "").strip(),
                }
            )
    wb.close()
    return depts


def pick_matters(
    items: list[dict],
    n: int,
    prefer: str | None = None,
    *,
    offset: int = 0,
) -> list[str]:
    pool = items
    if prefer:
        preferred = [x for x in items if prefer in (x.get("type") or "")]
        if len(preferred) >= max(3, n // 2):
            pool = preferred + [x for x in items if x not in preferred]
    uniq: list[str] = []
    seen: set[str] = set()
    for x in pool:
        m = (x.get("matter") or "").strip()
        if not m or m in seen:
            continue
        seen.add(m)
        uniq.append(m)
    if not uniq:
        return []
    start = abs(offset) % len(uniq)
    rotated = uniq[start:] + uniq[:start]
    return rotated[:n]


def find_dept(catalog: OrderedDict, keyword: str) -> tuple[str, list[dict]]:
    for k, v in catalog.items():
        if keyword in k:
            return k, v
    raise KeyError(keyword)


def set_run_font(run, size=12, bold=False):
    run.font.name = "宋体"
    run.font.size = Pt(size)
    run.bold = bold
    r = run._element
    rPr = r.get_or_add_rPr()
    from docx.oxml.ns import qn

    rFonts = rPr.get_or_add_rFonts()
    rFonts.set(qn("w:eastAsia"), "宋体")


def add_para(doc: Document, text: str, *, size=12, bold=False, space_after=6):
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(space_after)
    p.paragraph_format.line_spacing_rule = WD_LINE_SPACING.ONE_POINT_FIVE
    run = p.add_run(text)
    set_run_font(run, size=size, bold=bold)
    return p


def write_docx_v2(
    path: Path,
    *,
    dept_full: str,
    title_note: str,
    sections: list[tuple[str, list[str]]],
    footer_note: str = "",
    extra_other: bool = True,
):
    doc = Document()
    add_para(doc, short_dept(dept_full), size=16, bold=True, space_after=4)
    add_para(doc, "2025年部门职责清单（报送稿）", size=14, bold=True, space_after=2)
    add_para(doc, title_note, size=10, space_after=8)
    add_para(
        doc,
        "说明：本材料依据县级权责清单事项改写为部门职责表述，条目式正文，非表格；仅用于联审功能验证。",
        size=10,
        space_after=10,
    )
    has_other = False
    for sec_title, lines in sections:
        if sec_title.startswith("三、"):
            has_other = True
        add_para(doc, sec_title, size=12, bold=True, space_after=4)
        for i, line in enumerate(lines, 1):
            add_para(doc, f"{i}. {line}", size=12, space_after=2)
        add_para(doc, "", size=10, space_after=2)
    if extra_other and not has_other:
        add_para(doc, "三、其他工作", size=12, bold=True, space_after=4)
        add_para(doc, "1. 承担县委、县政府交办的其他任务。", size=12, space_after=2)
    if footer_note:
        add_para(doc, "", size=10)
        add_para(doc, "附：测试标注（正式业务材料中不会出现）", size=10, bold=True, space_after=2)
        add_para(doc, footer_note, size=9, space_after=2)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(path)


def hit(category, matter=None, departments=None, evidence=None, reason=""):
    item = {"category": category, "reason": reason}
    if matter:
        item["matter"] = matter
    if departments:
        item["departments"] = departments
    if evidence:
        item["evidence_contains_any"] = evidence
    return item


def dump_expected(batch_dir: Path, payload: dict):
    (batch_dir / "expected.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    lines = [
        f"# {payload['meta']['name']}",
        "",
        f"- 批次：`{payload['meta']['batch_id']}`",
        f"- 难度：{payload['meta']['difficulty']}",
        f"- 焦点：{payload['meta']['focus']}",
        f"- 操作：{payload['scenario']['upload_hint']}",
        "",
        "## 材料",
        "",
    ]
    for f in payload["fixtures"]:
        planted = "、".join(f.get("planted_issues") or ["（干净对照）"])
        lines.append(f"- `{f['file']}` · {f['department']} · 埋点：{planted}")
    lines += ["", "## 必须命中（must_hit）", ""]
    if not payload["scenario"]["must_hit"]:
        lines.append("- （无）")
    for i, h in enumerate(payload["scenario"]["must_hit"], 1):
        deps = "、".join(h.get("departments") or [])
        matter = h.get("matter") or ""
        lines.append(
            f"{i}. `{h['category']}`"
            + (f" · 事项「{matter}」" if matter else "")
            + (f" · 部门 {deps}" if deps else "")
        )
        if h.get("reason"):
            lines.append(f"   - 原因：{h['reason']}")
        if h.get("evidence_contains_any"):
            lines.append(f"   - 证据关键词：{' / '.join(h['evidence_contains_any'][:6])}")
    lines += ["", "## 条件命中（should_hit）", ""]
    if not payload["scenario"].get("should_hit"):
        lines.append("- （无）")
    for i, h in enumerate(payload["scenario"].get("should_hit") or [], 1):
        lines.append(f"{i}. `{h['category']}`" + (f" · {h.get('matter','')}" if h.get("matter") else ""))
        if h.get("reason"):
            lines.append(f"   - {h['reason']}")
    lines += ["", "## 不得误报（must_not_hit）", ""]
    if not payload["scenario"].get("must_not_hit"):
        lines.append("- （无）")
    for i, h in enumerate(payload["scenario"].get("must_not_hit") or [], 1):
        lines.append(f"{i}. 不应出现 `{h['category']}`" + (f" · {h.get('matter','')}" if h.get("matter") else ""))
        if h.get("reason"):
            lines.append(f"   - {h['reason']}")
    (batch_dir / "expected.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def clear_batch_dir(batch_dir: Path) -> None:
    if batch_dir.exists():
        for p in batch_dir.glob("*"):
            if p.is_file():
                p.unlink()
    batch_dir.mkdir(parents=True, exist_ok=True)


def engine_categories() -> list[str]:
    return [
        "overlap",
        "vague",
        "broken_handoff",
        "hard_to_assign",
        "omission",
        "coverage",
        "conflict",
    ]
