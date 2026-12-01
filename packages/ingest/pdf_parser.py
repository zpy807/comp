from __future__ import annotations

from pathlib import Path

from pypdf import PdfReader

from ingest.column_map import build_header_index, row_to_item


class PdfDutyParser:
    """简易 PDF 拆条：按文本行尝试对齐表头；失败行进待确认，不静默丢弃。"""

    def parse(self, path: Path, department_hint: str = "") -> list[dict]:
        reader = PdfReader(str(path))
        lines: list[str] = []
        for page in reader.pages:
            text = page.extract_text() or ""
            lines.extend([ln.strip() for ln in text.splitlines() if ln.strip()])

        if not lines:
            return [
                {
                    "seq": "1",
                    "department_name": department_hint,
                    "office_name": "",
                    "matter_title": "",
                    "duty_text": "",
                    "role": "不明",
                    "basis": "",
                    "remark": "PDF 无文本，待确认（可能需 OCR）",
                    "source_ref": f"{path.name}#page=all",
                    "needs_confirm": True,
                }
            ]

        # 找表头行
        header_idx = None
        header_index: dict[str, int] = {}
        for i, line in enumerate(lines):
            parts = [p for p in line.replace("\t", " ").split("  ") if p.strip()]
            if len(parts) < 3:
                parts = line.split()
            idx = build_header_index(parts)
            if "matter_title" in idx or "duty_text" in idx:
                header_idx = i
                header_index = idx
                headers = parts
                break

        if header_idx is None:
            return [
                {
                    "seq": "1",
                    "department_name": department_hint,
                    "office_name": "",
                    "matter_title": "PDF文本未能对齐表头",
                    "duty_text": "\n".join(lines[:40]),
                    "role": "不明",
                    "basis": "",
                    "remark": "待确认",
                    "source_ref": f"{path.name}#raw",
                    "needs_confirm": True,
                }
            ]

        items: list[dict] = []
        for r_idx, line in enumerate(lines[header_idx + 1 :], start=1):
            parts = [p.strip() for p in line.replace("\t", " ").split("  ") if p.strip()]
            if len(parts) < 2:
                parts = line.split()
            if not parts:
                continue
            item = row_to_item(
                parts,
                header_index,
                source_ref=f"{path.name}#row={r_idx}",
                department_hint=department_hint,
            )
            if not item["seq"]:
                item["seq"] = str(r_idx)
            # PDF 拆列不稳定时强制待确认
            if len(parts) < max(header_index.values(), default=0) + 1:
                item["needs_confirm"] = True
            items.append(item)
        if not items:
            items.append(
                {
                    "seq": "1",
                    "department_name": department_hint,
                    "office_name": "",
                    "matter_title": "PDF有表头无数据行",
                    "duty_text": "",
                    "role": "不明",
                    "basis": "",
                    "remark": "待确认",
                    "source_ref": f"{path.name}#empty",
                    "needs_confirm": True,
                }
            )
        return items
