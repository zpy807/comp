from __future__ import annotations

from io import BytesIO

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Pt


INTERNAL_BANNER = "仅内部审核使用，不进正式发文附件，不当对外材料。机器只提问、不定权。"


def markdown_to_docx_bytes(markdown: str, title: str = "内部审核报告") -> bytes:
    doc = Document()
    section = doc.sections[0]
    header = section.header.paragraphs[0]
    header.text = INTERNAL_BANNER
    for run in header.runs:
        run.font.size = Pt(8)
        run.font.name = "宋体"
        run._element.rPr.rFonts.set(qn("w:eastAsia"), "宋体")

    footer = section.footer.paragraphs[0]
    footer.text = "内部材料 · 禁止对外报送"
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER

    h = doc.add_heading(title, level=0)
    h.alignment = WD_ALIGN_PARAGRAPH.CENTER
    note = doc.add_paragraph(INTERNAL_BANNER)
    note.runs[0].bold = True

    for raw in (markdown or "").splitlines():
        line = raw.rstrip()
        if not line:
            doc.add_paragraph("")
            continue
        if line.startswith("# "):
            doc.add_heading(line[2:].strip(), level=1)
        elif line.startswith("## "):
            doc.add_heading(line[3:].strip(), level=2)
        elif line.startswith("### "):
            doc.add_heading(line[4:].strip(), level=3)
        elif line.startswith("#### "):
            doc.add_heading(line[5:].strip(), level=4)
        elif line.startswith("- "):
            doc.add_paragraph(line[2:], style="List Bullet")
        elif line.startswith("> "):
            p = doc.add_paragraph(line[2:])
            p.runs[0].italic = True
        else:
            doc.add_paragraph(line)

    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()
