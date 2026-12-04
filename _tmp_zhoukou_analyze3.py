# -*- coding: utf-8 -*-
"""Extract unique duty items from attachment6 tables + PDF page text stats."""
from __future__ import annotations

from collections import Counter, OrderedDict
from pathlib import Path

from docx import Document
from pypdf import PdfReader

ROOT = Path(r"d:\project\comp\docs\职责清单_实验数据\职权调整实例_周口市住建局")
OUT = Path(r"d:\project\comp\_tmp_zhoukou_analysis3.txt")


def cell_text(cell) -> str:
    return "\n".join(p.text.strip() for p in cell.paragraphs if p.text and p.text.strip()).strip()


def unique_row(cells: list[str]) -> list[str]:
    out = []
    for c in cells:
        if not out or out[-1] != c:
            out.append(c)
    return out


def main():
    lines = []
    path = ROOT / "周口市住建局_2017完整分册与2018申报/01_2017年依据/02_附件6_住建局保留的权责清单及流程图.docx"
    doc = Document(str(path))

    # For each catalog-like table (0-6), extract unique (seq, name, sub) and offices
    for ti in range(min(7, len(doc.tables))):
        table = doc.tables[ti]
        # find header
        header_idx = None
        headers = None
        for ri, row in enumerate(table.rows[:8]):
            cells = [cell_text(c) for c in row.cells]
            joined = "".join(cells)
            if "序号" in joined and "职权名称" in joined:
                header_idx = ri
                headers = unique_row(cells)
                # normalize newlines in headers
                headers = [h.replace("\n", "") for h in headers]
                break
        # also capture power_type banner rows before header
        banners = []
        for ri in range(0, header_idx or 0):
            cells = [cell_text(c) for c in table.rows[ri].cells]
            uniq = unique_row([c for c in cells if c])
            if uniq:
                banners.append((ri, uniq))

        items = OrderedDict()  # key -> first row meta
        offices = Counter()
        steps = Counter()
        for ri in range((header_idx or 0) + 1, len(table.rows)):
            cells = [cell_text(c) for c in table.rows[ri].cells]
            # map by raw ncols matching header length of raw row
            if not any(cells):
                continue
            # Use positional: typically 序号,职权名称,子项?,实施依据,办理环节,责任事项,责任科室,...
            # Detect if 子项 column present
            has_sub = headers is not None and any("子项" in h for h in headers)
            seq = cells[0].strip() if cells else ""
            name = cells[1].strip() if len(cells) > 1 else ""
            if has_sub:
                sub = cells[2].strip() if len(cells) > 2 else ""
                basis = cells[3].strip() if len(cells) > 3 else ""
                step = cells[4].strip() if len(cells) > 4 else ""
                duty_step = cells[5].strip() if len(cells) > 5 else ""
                office = cells[6].strip() if len(cells) > 6 else ""
            else:
                sub = ""
                basis = cells[2].strip() if len(cells) > 2 else ""
                step = cells[3].strip() if len(cells) > 3 else ""
                duty_step = cells[4].strip() if len(cells) > 4 else ""
                office = cells[5].strip() if len(cells) > 5 else ""

            if not name:
                continue
            # skip non-numeric seq rows that look like banners
            key = (seq, name, sub)
            if key not in items:
                items[key] = {
                    "basis_snip": basis[:80],
                    "office": office.replace("\n", "/"),
                    "first_step": step,
                    "first_duty": duty_step[:60],
                    "row_count": 1,
                }
            else:
                items[key]["row_count"] += 1
            if office:
                offices[office.replace("\n", "/")] += 1
            if step:
                steps[step] += 1

        lines.append("=" * 70)
        lines.append(f"TABLE[{ti}] headers={headers}")
        lines.append(f"banners={banners}")
        lines.append(f"unique_items={len(items)} total_dataish_rows={sum(v['row_count'] for v in items.values())}")
        lines.append(f"top_offices={offices.most_common(8)}")
        lines.append(f"top_steps={steps.most_common(10)}")
        lines.append("first 5 unique items:")
        for i, (k, v) in enumerate(items.items()):
            if i >= 5:
                break
            lines.append(f"  {k} office={v['office']} steps_rows={v['row_count']} basis={v['basis_snip']!r}")
        lines.append("last 3 unique items:")
        last = list(items.items())[-3:]
        for k, v in last:
            lines.append(f"  {k} office={v['office']} steps_rows={v['row_count']}")

    # PDF: dump each page char count + first 400 chars of every page for short ones
    for pdf in sorted(ROOT.rglob("*.pdf")):
        reader = PdfReader(str(pdf))
        lines.append("=" * 70)
        lines.append(f"PDF DETAIL: {pdf.name} pages={len(reader.pages)}")
        for i, page in enumerate(reader.pages):
            t = page.extract_text() or ""
            lines.append(f"  page[{i}] chars={len(t.strip())}")
            if t.strip():
                # show more for first page and any with content
                sample = t.strip()[:600].replace("\r", "")
                lines.append("    SAMPLE:")
                for ln in sample.split("\n")[:25]:
                    lines.append(f"      {ln}")
            else:
                lines.append("    (no extractable text)")

    OUT.write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote {OUT}")


if __name__ == "__main__":
    main()
