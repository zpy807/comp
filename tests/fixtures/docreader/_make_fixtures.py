from __future__ import annotations

import io
from pathlib import Path

from pypdf import PdfWriter

root = Path(__file__).resolve().parent
(root / "sample.txt").write_text(
    "值班计划第一项：巡检机房\n\n第二项：核对清单",
    encoding="utf-8",
)
(root / "sample.json").write_text(
    '{"duty":"night","owner":"张三"}',
    encoding="utf-8",
)
(root / "sample.md").write_text(
    "# 标题\n\n| A | B |\n| --- | --- |\n| 1 | 2 |\n",
    encoding="utf-8",
)
(root / "sample.csv").write_text("name,dept\nAlice,RD\nBob,QA\n", encoding="utf-8")
try:
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["姓名", "部门"])
    ws.append(["张三", "研发"])
    wb.save(root / "sample.xlsx")
except Exception as e:
    print("xlsx skip", e)

w = PdfWriter()
w.add_blank_page(width=200, height=200)
buf = io.BytesIO()
w.write(buf)
(root / "blank.pdf").write_bytes(buf.getvalue())
print("ok", [p.name for p in root.iterdir() if p.is_file()])
