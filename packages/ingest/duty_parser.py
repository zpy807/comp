from __future__ import annotations

from pathlib import Path

from ingest.csv_parser import CsvDutyParser
from ingest.docx_parser import DocxDutyParser
from ingest.pdf_parser import PdfDutyParser
from ingest.pptx_parser import PptxDutyParser


class DutyParserDispatcher:
    """按扩展名选择职责拆条器。"""

    def __init__(self):
        self._csv = CsvDutyParser()
        self._docx = DocxDutyParser()
        self._pdf = PdfDutyParser()
        self._pptx = PptxDutyParser()

    def parse(self, path: Path, department_hint: str = "") -> list[dict]:
        suffix = path.suffix.lower()
        if suffix == ".csv":
            return self._csv.parse(path, department_hint=department_hint)
        if suffix in {".docx", ".doc"}:
            return self._docx.parse(path, department_hint=department_hint)
        if suffix == ".pdf":
            return self._pdf.parse(path, department_hint=department_hint)
        if suffix in {".pptx", ".ppt"}:
            return self._pptx.parse(path, department_hint=department_hint)
        # 未知格式：不丢弃，进待确认
        return [
            {
                "seq": "1",
                "department_name": department_hint,
                "office_name": "",
                "matter_title": f"不支持的格式: {suffix or '无扩展名'}",
                "duty_text": "",
                "role": "不明",
                "basis": "",
                "remark": "待确认",
                "source_ref": path.name,
                "needs_confirm": True,
            }
        ]
