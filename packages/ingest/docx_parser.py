from __future__ import annotations

from pathlib import Path

from docx import Document

from ingest.column_map import build_header_index, row_to_item


class DocxDutyParser:
    """从 Word 表格拆职责条目；表头用列名对照，认不出的列不丢弃（进备注旁路）。"""

    def parse(self, path: Path, department_hint: str = "") -> list[dict]:
        doc = Document(str(path))
        items: list[dict] = []
        if not doc.tables:
            return [
                {
                    "seq": "1",
                    "department_name": department_hint,
                    "office_name": "",
                    "matter_title": "",
                    "duty_text": "",
                    "role": "不明",
                    "basis": "",
                    "remark": "无表格，待确认",
                    "source_ref": f"{path.name}#table=none",
                    "needs_confirm": True,
                }
            ]

        for t_idx, table in enumerate(doc.tables):
            if len(table.rows) < 2:
                continue
            headers = [c.text.strip() for c in table.rows[0].cells]
            header_index = build_header_index(headers)
            if "matter_title" not in header_index and "duty_text" not in header_index:
                # 不像职责表，整表进待确认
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
                extra = {"remark": ""}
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
        return items
