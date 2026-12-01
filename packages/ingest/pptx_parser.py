from __future__ import annotations

from pathlib import Path

from pptx import Presentation

from ingest.column_map import build_header_index, row_to_item


class PptxDutyParser:
    """从 PPT 表格拆条；版式乱或无表则进待确认。"""

    def parse(self, path: Path, department_hint: str = "") -> list[dict]:
        prs = Presentation(str(path))
        items: list[dict] = []
        slide_no = 0
        for slide in prs.slides:
            slide_no += 1
            for shape in slide.shapes:
                if not shape.has_table:
                    continue
                table = shape.table
                rows = list(table.rows)
                if len(rows) < 2:
                    continue
                headers = [c.text.strip() for c in rows[0].cells]
                header_index = build_header_index(headers)
                if "matter_title" not in header_index and "duty_text" not in header_index:
                    items.append(
                        {
                            "seq": str(slide_no),
                            "department_name": department_hint,
                            "office_name": "",
                            "matter_title": f"幻灯片{slide_no}表头未识别",
                            "duty_text": " | ".join(headers),
                            "role": "不明",
                            "basis": "",
                            "remark": "待确认",
                            "source_ref": f"{path.name}#slide={slide_no}",
                            "needs_confirm": True,
                        }
                    )
                    continue
                for r_idx, row in enumerate(rows[1:], start=1):
                    cells = [c.text.strip() for c in row.cells]
                    if not any(cells):
                        continue
                    item = row_to_item(
                        cells,
                        header_index,
                        source_ref=f"{path.name}#slide={slide_no}&row={r_idx}",
                        department_hint=department_hint,
                    )
                    if not item["department_name"] and department_hint:
                        item["department_name"] = department_hint
                    if not item["seq"]:
                        item["seq"] = str(r_idx)
                    items.append(item)

        if not items:
            items.append(
                {
                    "seq": "1",
                    "department_name": department_hint,
                    "office_name": "",
                    "matter_title": "",
                    "duty_text": "",
                    "role": "不明",
                    "basis": "",
                    "remark": "PPT 无可用表格，待确认",
                    "source_ref": f"{path.name}#none",
                    "needs_confirm": True,
                }
            )
        return items
