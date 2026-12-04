# -*- coding: utf-8 -*-
"""权责/职责清单多格式统一解析。

覆盖：
1. 县级权责 Excel（段标题 + 事项类型列）→ 复用 xlsx_duty_parser
2. 大纲目录（Word 段落 / PDF 文本）：一、行政许可 / 1.事项 /（1）子项
3. 富表 Word：职权名称 + 实施依据 + 责任事项 + 职权类别行
4. 调整意见类 PDF：尽量抽部门与事项名；抽不全则 needs_confirm
"""

from __future__ import annotations

import re
from collections import OrderedDict
from pathlib import Path
from typing import Any

from ingest.xlsx_duty_parser import (
    XlsxDutyParser,
    parse_dept_header,
    split_sub_items,
)

_DEPT_LINE = re.compile(
    r"^[\u4e00-\u9fffA-Za-z0-9（）()·\-—]{2,40}(?:局|委员会|办公室|中心|部|厅|支队)$"
)
# 段标题只用中文序号（一、二…）；阿拉伯数字开头是事项，不能当段
_SECTION = re.compile(
    r"^([一二三四五六七八九十百零〇两]+)[、.．]\s*(.+?)(?:[（(]\s*共?\s*\d+\s*项\s*[）)])?\s*$"
)
_ITEM = re.compile(r"^(\d+)\s*[、.．]\s*(.+)$")
_SUB = re.compile(r"^[（(]\s*([0-9一二三四五六七八九十]+)\s*[）)]\s*(.+)$")
_POWER_CAT = re.compile(r"职权类别[:：]\s*(.+)$")
_POWER_TYPES = (
    "行政处罚",
    "行政许可",
    "行政强制",
    "行政确认",
    "行政裁决",
    "行政征收",
    "行政规划",
    "行政奖励",
    "行政给付",
    "行政检查",
    "其他权力",
    "其他职权",
)
_ORG_HINT = re.compile(
    r"(市|县|区|州)?[\u4e00-\u9fff]{1,12}(住房和城乡建设局|住建局|发展和改革委员会|"
    r"教育(?:体育)?局|公安局|民政局|司法局|财政局|人力资源和社会保障局|"
    r"自然资源(?:和规划)?局|交通运输局|农业农村局|文化(?:和旅游)?局|"
    r"卫生健康委员会|应急管理局|市场监督管理局|林业局|税务局|"
    r"[\u4e00-\u9fff]{1,8}(?:局|委员会|办公室))"
)


def _blank_item(**kwargs) -> dict:
    base = {
        "seq": "",
        "department_name": "",
        "office_name": "",
        "matter_title": "",
        "duty_text": "",
        "role": "主责",
        "basis": "",
        "remark": "",
        "source_ref": "",
        "needs_confirm": False,
        "power_type": "",
        "is_sub_item": False,
        "parent_matter": "",
    }
    base.update(kwargs)
    return base


def guess_department_name(*texts: str, filename: str = "") -> str:
    """从标题行/文件名猜实施主体。"""
    for text in texts:
        for line in (text or "").splitlines():
            s = line.strip().replace(" ", "")
            if not s or len(s) > 40:
                continue
            if "权责清单" in s or "动态调整" in s or "流程图" in s:
                # 「周口市住房和城乡建设局权责清单」→ 截到局/委
                m = _ORG_HINT.search(s)
                if m:
                    return m.group(0)
                continue
            if _DEPT_LINE.match(s):
                return s
            m = _ORG_HINT.search(s)
            if m:
                return m.group(0)
    stem = Path(filename or "").stem
    m = _ORG_HINT.search(stem.replace("_", ""))
    if m:
        return m.group(0)
    # 文件名常见「住建局」
    if "住建局" in stem:
        return "周口市住房和城乡建设局" if "周口" in stem else "住房和城乡建设局"
    return ""


def parse_outline_lines(
    lines: list[str],
    *,
    department: str,
    source: str,
) -> dict[str, Any]:
    """解析「一、类型 / 1.事项 /（1）子项」大纲。"""
    items: list[dict] = []
    power_type = ""
    parent_seq = ""
    parent_matter = ""
    for i, raw in enumerate(lines):
        line = re.sub(r"\s+", "", (raw or "").strip())
        if not line:
            continue
        # 跳过页码、附件号
        if re.fullmatch(r"[—\-–]?\s*\d+\s*[—\-–]?", line) or line.startswith("附件"):
            continue
        sm = _SECTION.match(line)
        if sm:
            body = sm.group(2)
            for pt in _POWER_TYPES:
                if body.startswith(pt) or pt in body:
                    power_type = pt
                    break
            else:
                power_type = body[:12]
            continue
        im = _ITEM.match(line)
        if im:
            parent_seq = im.group(1)
            parent_matter = im.group(2).strip("。.;；")
            type_prefix = f"[{power_type}]" if power_type else ""
            items.append(
                _blank_item(
                    seq=parent_seq,
                    department_name=department,
                    matter_title=parent_matter,
                    duty_text=f"{type_prefix} {parent_matter}".strip(),
                    power_type=power_type,
                    source_ref=f"{source}#line={i + 1}",
                    needs_confirm=not department or not parent_matter,
                )
            )
            continue
        su = _SUB.match(line)
        if su and parent_matter:
            sub = su.group(2).strip("。.;；")
            sub_no = su.group(1)
            type_prefix = f"[{power_type}]" if power_type else ""
            items.append(
                _blank_item(
                    seq=f"{parent_seq}-{sub_no}",
                    department_name=department,
                    matter_title=sub,
                    duty_text=f"{type_prefix} 父事项「{parent_matter}」子项：{sub}".strip(),
                    power_type=power_type,
                    is_sub_item=True,
                    parent_matter=parent_matter,
                    source_ref=f"{source}#line={i + 1}",
                    needs_confirm=not department or not sub,
                )
            )
    sections = []
    if department:
        sections.append(
            {"primary": department, "aliases": [], "raw": department, "ordinal": ""}
        )
    return {
        "items": items,
        "org_sections": sections,
        "format": "outline",
        "source": source,
    }


def _norm_header_cell(text: str) -> str:
    return re.sub(r"\s+", "", (text or "").strip())


_NOISE_ROW = re.compile(
    r"^(服务电话|受理地点|办公地址|咨询电话|监督电话|流程图|重大行政处罚|"
    r"提出改进建议|定额室受理)"
)


def _is_noise_rich_row(vals: list[str], *, matter: str, seq: str) -> bool:
    """过滤富表里的电话/地点/流程图噪音行。"""
    compact = _norm_header_cell("".join(vals))
    if not compact:
        return True
    if _NOISE_ROW.search(compact):
        return True
    if "服务电话" in compact or "受理地点" in compact:
        return True
    m = _norm_header_cell(matter)
    if m and _NOISE_ROW.search(m):
        return True
    # 无序号且事项像地址/电话
    if not seq and m and ("电话" in m or "地点" in m or "地址" in m):
        return True
    return False


def _map_rich_headers(headers: list[str]) -> dict[str, int]:
    index: dict[str, int] = {}
    for i, h in enumerate(headers):
        n = _norm_header_cell(h)
        if n in {"序号", "编号"}:
            index["seq"] = i
        elif n in {"职权名称", "权力名称", "事项名称", "职权事项"}:
            index["matter_title"] = i
        elif n in {"子项", "分项", "子事项"}:
            index["sub_items"] = i
        elif n in {"实施依据", "设定依据", "依据"}:
            index["basis"] = i
        elif n in {"责任事项", "职责内容", "责任内容"}:
            index["duty_text"] = i
        elif n in {"责任科室", "责任处室", "承办科室", "内设机构", "责任单位"}:
            index["office_name"] = i
        elif n in {"办理环节", "环节"}:
            index["step"] = i
        elif n in {"备注", "说明"}:
            index["remark"] = i
        elif n in {"事项类型", "职权类型", "权力类型"}:
            index["power_type"] = i
    return index


def parse_rich_docx_tables(path: Path, department_hint: str = "") -> dict[str, Any]:
    """周口「保留权责清单」类富表：同序号多行按办理环节聚合。"""
    from docx import Document

    doc = Document(str(path))
    paras = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    department = department_hint or guess_department_name(*paras[:12], filename=path.name)
    power_type = ""
    # key -> aggregated item
    bundled: "OrderedDict[tuple, dict]" = OrderedDict()
    offices: set[str] = set()

    for t_idx, table in enumerate(doc.tables):
        if len(table.rows) < 2:
            continue
        header_row_idx = None
        col_index: dict[str, int] = {}
        for ri, row in enumerate(table.rows[:8]):
            cells = [c.text.strip() for c in row.cells]
            joined = "".join(cells)
            cm = _POWER_CAT.search(joined.replace(" ", ""))
            if cm:
                power_type = cm.group(1).strip()
                for pt in _POWER_TYPES:
                    if pt in power_type:
                        power_type = pt
                        break
                continue
            mapped = _map_rich_headers(cells)
            if "matter_title" in mapped and ("seq" in mapped or "duty_text" in mapped or "basis" in mapped):
                header_row_idx = ri
                col_index = mapped
                break
        if header_row_idx is None:
            continue

        def cell(vals: list[str], field: str) -> str:
            i = col_index.get(field)
            if i is None or i >= len(vals):
                return ""
            return (vals[i] or "").strip()

        for r_idx, row in enumerate(table.rows[header_row_idx + 1 :], start=1):
            vals = [c.text.strip() for c in row.cells]
            if not any(vals):
                continue
            joined = "".join(vals)
            if "职权类别" in joined.replace(" ", ""):
                cm = _POWER_CAT.search(joined.replace(" ", ""))
                if cm:
                    power_type = cm.group(1).strip()
                    for pt in _POWER_TYPES:
                        if pt in power_type:
                            power_type = pt
                            break
                continue
            # 再次遇到表头则跳过
            if _norm_header_cell(vals[0]) == "序号" and "职权" in "".join(vals):
                col_index = _map_rich_headers(vals)
                continue

            seq = cell(vals, "seq")
            matter = cell(vals, "matter_title")
            sub = cell(vals, "sub_items")
            basis = cell(vals, "basis")
            duty = cell(vals, "duty_text")
            office = re.sub(r"\s+", "", cell(vals, "office_name"))
            step = cell(vals, "step")
            remark = cell(vals, "remark")
            row_type = cell(vals, "power_type") or power_type

            if _is_noise_rich_row(vals, matter=matter, seq=seq):
                continue
            if not matter and not duty:
                continue
            if not matter:
                # 责任事项不能顶替职权名称，避免把环节说明当成事项
                continue
            key = (seq or "", matter, sub or "")
            type_prefix = f"[{row_type}]" if row_type else ""
            piece = duty
            if step and duty:
                piece = f"{step}：{duty}"
            elif step:
                piece = step

            if key not in bundled:
                title = matter
                text_parts = [p for p in (type_prefix, matter) if p]
                if sub:
                    text_parts.append(f"子项：{sub}")
                if piece:
                    text_parts.append(piece)
                bundled[key] = _blank_item(
                    seq=seq or str(len(bundled) + 1),
                    department_name=department,
                    office_name=office,
                    matter_title=title if not sub else f"{title}·{sub}" if sub else title,
                    duty_text=" ".join(text_parts).strip(),
                    basis=basis,
                    remark=remark,
                    power_type=row_type,
                    source_ref=f"{path.name}#table={t_idx + 1}&row={r_idx}",
                    needs_confirm=not department or not title,
                    parent_matter=matter if sub else "",
                    is_sub_item=bool(sub),
                )
                # 父事项也保留一条（无子项后缀）便于覆盖检查
                if sub:
                    parent_key = (seq or "", matter, "")
                    if parent_key not in bundled:
                        bundled[parent_key] = _blank_item(
                            seq=seq or str(len(bundled) + 1),
                            department_name=department,
                            office_name=office,
                            matter_title=matter,
                            duty_text=f"{type_prefix} {matter}".strip(),
                            basis=basis,
                            power_type=row_type,
                            source_ref=f"{path.name}#table={t_idx + 1}&row={r_idx}&parent=1",
                            needs_confirm=not department or not matter,
                        )
            else:
                cur = bundled[key]
                if piece and piece not in (cur.get("duty_text") or ""):
                    cur["duty_text"] = f"{cur['duty_text']}；{piece}"
                if basis and not cur.get("basis"):
                    cur["basis"] = basis
                if office and not cur.get("office_name"):
                    cur["office_name"] = office
            if office:
                offices.add(office)

    items = list(bundled.values())
    # 展开纯「子项」列里用 | 拼接的情况（富表通常一行一子项，这里兜底）
    expanded: list[dict] = []
    for it in items:
        expanded.append(it)
    sections = []
    if department:
        sections.append(
            {
                "primary": department,
                "aliases": [],
                "raw": department,
                "ordinal": "",
                "offices": sorted(offices),
            }
        )
    return {
        "items": expanded,
        "org_sections": sections,
        "format": "rich_table",
        "source": path.name,
        "offices": sorted(offices),
    }


def parse_docx_power_list(path: Path, department_hint: str = "") -> dict[str, Any]:
    from docx import Document

    doc = Document(str(path))
    # 优先富表
    if doc.tables:
        rich = parse_rich_docx_tables(path, department_hint=department_hint)
        # 有效主项够多才认作富表
        parents = [i for i in rich["items"] if not i.get("is_sub_item")]
        if len(parents) >= 3:
            return rich

    paras = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    department = department_hint or guess_department_name(*paras[:20], filename=path.name)
    outline = parse_outline_lines(paras, department=department, source=path.name)
    if outline["items"]:
        return outline

    # 都失败：退回旧表格拆条并包装
    from ingest.docx_parser import DocxDutyParser

    items = DocxDutyParser().parse(path, department_hint=department)
    for it in items:
        it.setdefault("power_type", "")
        it.setdefault("is_sub_item", False)
        it.setdefault("parent_matter", "")
        if not it.get("role") or it["role"] == "不明":
            it["role"] = "主责"
        if department and not it.get("department_name"):
            it["department_name"] = department
    sections = []
    if department:
        sections.append({"primary": department, "aliases": [], "raw": department, "ordinal": ""})
    return {
        "items": items,
        "org_sections": sections,
        "format": "docx_fallback",
        "source": path.name,
    }


def _pdf_lines(path: Path) -> tuple[list[str], str]:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    lines: list[str] = []
    full_parts: list[str] = []
    for page in reader.pages:
        text = page.extract_text() or ""
        full_parts.append(text)
        for ln in text.splitlines():
            s = ln.strip()
            if s:
                lines.append(s)
    return lines, "\n".join(full_parts)


def parse_pdf_power_list(path: Path, department_hint: str = "") -> dict[str, Any]:
    lines, full = _pdf_lines(path)
    department = department_hint or guess_department_name(
        *lines[:30], full[:500], filename=path.name
    )
    if not lines:
        return {
            "items": [
                _blank_item(
                    seq="1",
                    department_name=department,
                    matter_title="PDF无文本",
                    remark="待确认（可能需 OCR）",
                    source_ref=f"{path.name}#empty",
                    needs_confirm=True,
                    role="不明",
                )
            ],
            "org_sections": (
                [{"primary": department, "aliases": [], "raw": department, "ordinal": ""}]
                if department
                else []
            ),
            "format": "pdf_empty",
            "source": path.name,
        }

    # 先试大纲
    outline = parse_outline_lines(lines, department=department, source=path.name)
    if len(outline["items"]) >= 5:
        return outline

    # 调整意见 / 自查表：抓取编号事项行
    items: list[dict] = []
    seen: set[str] = set()
    for i, ln in enumerate(lines):
        compact = re.sub(r"\s+", "", ln)
        m = _ITEM.match(compact)
        if not m:
            continue
        title = m.group(2)
        # 过滤表头噪声
        if title in {"名称", "序号", "权力名称", "权力类型"} or len(title) < 4:
            continue
        if title in seen:
            continue
        seen.add(title)
        items.append(
            _blank_item(
                seq=m.group(1),
                department_name=department,
                matter_title=title,
                duty_text=title,
                source_ref=f"{path.name}#line={i + 1}",
                needs_confirm=True,
                remark="来自 PDF 调整/登记表，列对齐可能不准",
            )
        )

    sections = []
    if department:
        sections.append({"primary": department, "aliases": [], "raw": department, "ordinal": ""})
    if not items:
        # 至少带回部门，便于建组织
        items.append(
            _blank_item(
                seq="1",
                department_name=department,
                matter_title="PDF未能稳定拆条",
                duty_text=full[:500],
                source_ref=f"{path.name}#raw",
                needs_confirm=True,
                role="不明",
            )
        )
    return {
        "items": items,
        "org_sections": sections,
        "format": "pdf_heuristic",
        "source": path.name,
    }


def parse_power_list_document(path: Path, department_hint: str = "") -> dict[str, Any]:
    """单文件统一入口。"""
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix in {".xlsx", ".xlsm"}:
        parsed = XlsxDutyParser().parse_workbook(path, department_hint=department_hint)
        parsed["format"] = "xlsx_sections"
        return parsed
    if suffix in {".docx", ".doc"}:
        return parse_docx_power_list(path, department_hint=department_hint)
    if suffix == ".pdf":
        return parse_pdf_power_list(path, department_hint=department_hint)
    if suffix == ".csv":
        from ingest.csv_parser import CsvDutyParser

        items = CsvDutyParser().parse(path, department_hint=department_hint)
        for it in items:
            it.setdefault("power_type", "")
            it.setdefault("is_sub_item", False)
            it.setdefault("parent_matter", "")
            if not it.get("role") or it["role"] == "不明":
                it["role"] = "主责"
        depts = []
        seen = set()
        for it in items:
            d = (it.get("department_name") or "").strip()
            if d and d not in seen:
                seen.add(d)
                depts.append({"primary": d, "aliases": [], "raw": d, "ordinal": ""})
        return {
            "items": items,
            "org_sections": depts,
            "format": "csv",
            "source": path.name,
        }
    raise ValueError(f"暂不支持的权责清单格式: {suffix or '无扩展名'}")


def parse_power_list_path(path: Path, department_hint: str = "") -> dict[str, Any]:
    """文件或目录：目录下合并所有可识别清单。"""
    path = Path(path)
    if path.is_dir():
        files = sorted(
            p
            for p in path.rglob("*")
            if p.is_file()
            and not p.name.startswith("~$")
            and p.suffix.lower() in {".xlsx", ".xlsm", ".docx", ".doc", ".pdf", ".csv"}
        )
        if not files:
            raise ValueError(f"目录下没有可识别的权责清单文件: {path}")
        merged_items: list[dict] = []
        merged_sections: list[dict] = []
        seen_dept: set[str] = set()
        formats: list[str] = []
        sources: list[str] = []
        for f in files:
            try:
                one = parse_power_list_document(f, department_hint=department_hint)
            except Exception:
                continue
            formats.append(str(one.get("format") or f.suffix))
            sources.append(f.name)
            merged_items.extend(one.get("items") or [])
            for sec in one.get("org_sections") or []:
                primary = (sec.get("primary") or "").strip()
                if primary and primary not in seen_dept:
                    seen_dept.add(primary)
                    merged_sections.append(sec)
                elif primary and primary in seen_dept:
                    # 合并 offices
                    for old in merged_sections:
                        if old.get("primary") == primary:
                            offices = list(old.get("offices") or [])
                            for o in sec.get("offices") or []:
                                if o not in offices:
                                    offices.append(o)
                            old["offices"] = offices
        return {
            "items": merged_items,
            "org_sections": merged_sections,
            "format": "directory:" + ",".join(sorted(set(formats))),
            "source": str(path),
            "sources": sources,
            "sheets": [],
        }
    return parse_power_list_document(path, department_hint=department_hint)
