# -*- coding: utf-8 -*-
"""从县级权责清单 Excel 拆条：按部门段切分，展开子项。"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ingest.column_map import build_header_index, normalize_header

_DEPT_ORD = re.compile(
    r"^([一二三四五六七八九十百零〇两\d]+)[、.．]\s*(.+)$"
)
_PAREN = re.compile(r"（([^）]+)）|\(([^)]+)\)")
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
    "其他权力",
)


def parse_dept_header(raw: str) -> dict[str, Any]:
    """把「一、县某某局（挂牌甲、挂牌乙）」拆成主名 + 别名。"""
    text = (raw or "").strip()
    ordinal = ""
    body = text
    m = _DEPT_ORD.match(text)
    if m:
        ordinal = m.group(1)
        body = m.group(2).strip()

    aliases: list[str] = []
    primary = body
    pm = _PAREN.search(body)
    if pm:
        primary = (body[: pm.start()] + body[pm.end() :]).strip() or body
        inner = (pm.group(1) or pm.group(2) or "").strip()
        for part in re.split(r"[、，,;/；]", inner):
            name = part.strip()
            if name and name != primary and name not in aliases:
                aliases.append(name)
    return {
        "ordinal": ordinal,
        "primary": primary,
        "aliases": aliases,
        "raw": text,
    }


def split_sub_items(text: str) -> list[str]:
    """拆「子项」列：优先 |，否则分号，再否则逗号。不按顿号切，避免误伤事项名。"""
    raw = (text or "").strip()
    if not raw:
        return []
    if "|" in raw:
        parts = raw.split("|")
    elif "；" in raw or ";" in raw:
        parts = re.split(r"[；;]", raw)
    elif "，" in raw or "," in raw:
        parts = re.split(r"[，,]", raw)
    else:
        parts = [raw]
    out: list[str] = []
    for p in parts:
        s = p.strip().strip("。.")
        if s:
            out.append(s)
    return out or [raw]


def _cell_str(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v == int(v):
        return str(int(v))
    return str(v).strip()


def _is_dept_section_row(vals: list[str]) -> bool:
    """部门段：单格，或合并展开后多列同值，且匹配「一、部门名」。"""
    nonempty = [v for v in vals if v]
    if not nonempty:
        return False
    raw = nonempty[0]
    if not _DEPT_ORD.match(raw):
        return False
    # 合并单元格展开后整行同文，仍算段标题
    if len(set(nonempty)) == 1:
        return True
    return False


def _looks_like_header(vals: list[str]) -> bool:
    joined = "".join(vals)
    has_seq = "序号" in joined
    has_matter = ("事项名称" in joined) or ("职权名称" in joined)
    has_type = ("事项类型" in joined) or ("职权类型" in joined)
    return has_seq and (has_matter or has_type)


def _fill_merged(ws) -> list[list[Any]]:
    """读工作表并把合并区左上角值填到各格。"""
    merges = list(ws.merged_cells.ranges)
    grid: dict[tuple[int, int], Any] = {}
    max_r, max_c = 0, 0
    for row in ws.iter_rows():
        for cell in row:
            grid[(cell.row, cell.column)] = cell.value
            max_r = max(max_r, cell.row)
            max_c = max(max_c, cell.column)
    for rng in merges:
        top_left = grid.get((rng.min_row, rng.min_col))
        for r in range(rng.min_row, rng.max_row + 1):
            for c in range(rng.min_col, rng.max_col + 1):
                if grid.get((r, c)) in (None, ""):
                    grid[(r, c)] = top_left
    rows: list[list[Any]] = []
    for r in range(1, max_r + 1):
        rows.append([grid.get((r, c)) for c in range(1, max_c + 1)])
    return rows


def extract_org_sections_from_rows(rows: list[list[str]]) -> list[dict[str, Any]]:
    """只抽部门段，供无组织结构时建树。"""
    sections: list[dict[str, Any]] = []
    for i, vals in enumerate(rows):
        if _is_dept_section_row(vals):
            raw = next(v for v in vals if v)
            info = parse_dept_header(raw)
            info["row"] = i
            sections.append(info)
    return sections


class XlsxDutyParser:
    """权责清单 / 职责表 Excel 拆条。"""

    def parse(self, path: Path, department_hint: str = "") -> list[dict]:
        parsed = self.parse_workbook(path, department_hint=department_hint)
        return parsed["items"]

    def parse_workbook(self, path: Path, department_hint: str = "") -> dict[str, Any]:
        try:
            import openpyxl
        except ImportError as exc:
            raise RuntimeError("解析 xlsx 需要安装 openpyxl") from exc

        wb = openpyxl.load_workbook(path, data_only=True)
        try:
            all_items: list[dict] = []
            all_sections: list[dict[str, Any]] = []
            sheet_meta: list[dict[str, Any]] = []
            for sheet_name in wb.sheetnames:
                ws = wb[sheet_name]
                raw_rows = _fill_merged(ws)
                str_rows = [[_cell_str(c) for c in row] for row in raw_rows]
                # 去掉行尾空列
                cleaned: list[list[str]] = []
                for row in str_rows:
                    while row and not row[-1]:
                        row.pop()
                    cleaned.append(row)

                sections = extract_org_sections_from_rows(cleaned)
                for s in sections:
                    s["sheet"] = sheet_name
                all_sections.extend(sections)

                items, header_cols, stats = self._parse_sheet_rows(
                    cleaned,
                    path_name=path.name,
                    sheet_name=sheet_name,
                    department_hint=department_hint,
                )
                all_items.extend(items)
                sheet_meta.append(
                    {
                        "sheet": sheet_name,
                        "header": header_cols,
                        "item_count": len(items),
                        "section_count": len(sections),
                        **stats,
                    }
                )
        finally:
            wb.close()

        return {
            "items": all_items,
            "org_sections": all_sections,
            "sheets": sheet_meta,
            "source": path.name,
        }

    def _parse_sheet_rows(
        self,
        rows: list[list[str]],
        *,
        path_name: str,
        sheet_name: str,
        department_hint: str,
    ) -> tuple[list[dict], list[str] | None, dict[str, int]]:
        header_idx: int | None = None
        header_cols: list[str] | None = None
        col_index: dict[str, int] = {}
        current_dept = department_hint or ""
        items: list[dict] = []
        stats = {"parent_rows": 0, "sub_rows": 0, "skipped": 0}

        for i, vals in enumerate(rows):
            if not any(vals):
                continue
            if header_idx is None and _looks_like_header(vals):
                header_idx = i
                header_cols = vals
                col_index = self._build_power_header_index(vals)
                continue
            if header_idx is None:
                continue

            if _is_dept_section_row(vals):
                info = parse_dept_header(next(v for v in vals if v))
                current_dept = info["primary"]
                continue

            item_or_list = self._row_to_items(
                vals,
                col_index=col_index,
                department=current_dept or department_hint,
                path_name=path_name,
                sheet_name=sheet_name,
                row_num=i + 1,
            )
            if not item_or_list:
                stats["skipped"] += 1
                continue
            for it in item_or_list:
                if it.get("is_sub_item"):
                    stats["sub_rows"] += 1
                else:
                    stats["parent_rows"] += 1
                items.append(it)
        return items, header_cols, stats

    @staticmethod
    def _build_power_header_index(headers: list[str]) -> dict[str, int]:
        """标准字段 + 权责清单专用列。"""
        index = build_header_index(headers)
        # 事项类型 / 职权类型
        for i, h in enumerate(headers):
            n = normalize_header(h)
            if n in {"事项类型", "职权类型", "权力类型", "powertype", "事项类别"}:
                index["power_type"] = i
            if n in {"子项", "分项", "子事项", "细分事项"}:
                index["sub_items"] = i
            if n in {"事项名称", "职权名称", "权力名称", "职权事项"} and "matter_title" not in index:
                index["matter_title"] = i
        return index

    def _row_to_items(
        self,
        cells: list[str],
        *,
        col_index: dict[str, int],
        department: str,
        path_name: str,
        sheet_name: str,
        row_num: int,
    ) -> list[dict]:
        def cell(field: str, default: str = "") -> str:
            i = col_index.get(field)
            if i is None or i >= len(cells):
                return default
            return (cells[i] or "").strip()

        seq = cell("seq")
        power_type = cell("power_type")
        matter = cell("matter_title")
        sub_raw = cell("sub_items")
        remark = cell("remark")
        basis = cell("basis")
        duty_from_col = cell("duty_text")

        # 无表头映射时按常见列位兜底：0序号 1类型 2名称 3子项 4备注
        if not col_index:
            seq = cells[0] if len(cells) > 0 else ""
            power_type = cells[1] if len(cells) > 1 else ""
            matter = cells[2] if len(cells) > 2 else ""
            sub_raw = cells[3] if len(cells) > 3 else ""
            remark = cells[4] if len(cells) > 4 else ""

        if not power_type and matter in _POWER_TYPES:
            # 偶发列错位：类型写在名称位
            power_type, matter = matter, power_type

        seq_ok = bool(re.match(r"^\d+(\.\d+)?$", seq or ""))
        if not matter and not power_type:
            return []
        if not seq_ok and not power_type and not matter:
            return []
        # 部门段误入数据行：已在上层过滤
        if not matter and power_type and power_type not in _POWER_TYPES:
            return []
        if not matter:
            return []

        dept = cell("department_name") or department
        source = f"{path_name}#sheet={sheet_name}&row={row_num}"
        type_prefix = f"[{power_type}]" if power_type else ""
        parent_text_parts = [p for p in (type_prefix, matter) if p]
        if duty_from_col:
            parent_text_parts.append(duty_from_col)
        subs = split_sub_items(sub_raw)
        if subs:
            parent_text_parts.append("子项：" + "；".join(subs[:12]) + ("…" if len(subs) > 12 else ""))

        parent = {
            "seq": seq or str(row_num),
            "department_name": dept,
            "office_name": cell("office_name"),
            "matter_title": matter,
            "duty_text": " ".join(parent_text_parts).strip(),
            "role": cell("role") or "主责",
            "basis": basis,
            "remark": remark,
            "source_ref": source,
            "needs_confirm": not dept or not matter,
            "power_type": power_type,
            "is_sub_item": False,
            "parent_matter": "",
        }
        out = [parent]
        for j, sub in enumerate(subs, start=1):
            out.append(
                {
                    "seq": f"{parent['seq']}-{j}",
                    "department_name": dept,
                    "office_name": "",
                    "matter_title": sub,
                    "duty_text": f"{type_prefix} 父事项「{matter}」子项：{sub}".strip(),
                    "role": "主责",
                    "basis": basis,
                    "remark": remark,
                    "source_ref": f"{source}&sub={j}",
                    "needs_confirm": not dept or not sub,
                    "power_type": power_type,
                    "is_sub_item": True,
                    "parent_matter": matter,
                }
            )
        return out
