# -*- coding: utf-8 -*-
"""Deeper analysis of Zhoukou report + more table sampling."""
from __future__ import annotations

import json
import re
from pathlib import Path

from docx import Document
from pypdf import PdfReader

ROOT = Path(r"d:\project\comp\docs\职责清单_实验数据\职权调整实例_周口市住建局")
REPORT = Path(r"d:\project\comp\_tmp_zhoukou_report.json")
OUT = Path(r"d:\project\comp\_tmp_zhoukou_analysis.txt")


def cell_text(cell) -> str:
    return "\n".join(p.text.strip() for p in cell.paragraphs if p.text and p.text.strip()).strip()


def unique_row(cells: list[str]) -> list[str]:
    """Collapse merged-cell duplicates while preserving order of first occurrence."""
    out = []
    for c in cells:
        if not out or out[-1] != c:
            out.append(c)
    return out


def analyze_docx_attachment6(path: Path, lines: list[str]) -> None:
    doc = Document(str(path))
    lines.append("=" * 80)
    lines.append(f"DEEP DOCX: {path.name}")
    lines.append(f"tables={len(doc.tables)} paras_nonempty={sum(1 for p in doc.paragraphs if p.text.strip())}")

    # Categorize tables by first meaningful unique cells
    for ti, table in enumerate(doc.tables):
        nrows = len(table.rows)
        sample_rows = []
        for ri, row in enumerate(table.rows[:12]):
            cells = [cell_text(c) for c in row.cells]
            uniq = unique_row(cells)
            sample_rows.append((ri, uniq))

        # Find a header-like row containing 序号 / 职权
        header_idx = None
        header_uniq = None
        for ri, uniq in sample_rows:
            joined = "".join(uniq)
            if "序号" in joined or ("职权名称" in joined) or ("职权依据" in joined) or ("实施主体" in joined):
                header_idx = ri
                header_uniq = uniq
                break

        lines.append("-" * 60)
        lines.append(f"TABLE[{ti}] nrows={nrows} ncols_raw={len(table.rows[0].cells) if nrows else 0}")
        if header_idx is not None:
            lines.append(f"  header_row_idx={header_idx}: {header_uniq}")
        else:
            lines.append(f"  no classic header; first uniq rows:")
            for ri, uniq in sample_rows[:5]:
                lines.append(f"    r{ri}: {uniq}")

        # Dump 2-3 data rows after header
        start = (header_idx + 1) if header_idx is not None else 0
        dumped = 0
        for ri in range(start, min(nrows, start + 8)):
            cells = [cell_text(c) for c in table.rows[ri].cells]
            uniq = unique_row(cells)
            # skip empty / section banners that are single-value spanning
            if not any(uniq):
                continue
            preview = [c[:120].replace("\n", " / ") for c in uniq]
            lines.append(f"  data_r{ri}: {preview}")
            dumped += 1
            if dumped >= 3:
                break

    # List all nonempty paragraphs after first 30 (for structure)
    paras = [p.text.strip() for p in doc.paragraphs if p.text and p.text.strip()]
    lines.append("-" * 60)
    lines.append(f"ALL nonempty paragraphs ({len(paras)}):")
    for i, p in enumerate(paras, 1):
        lines.append(f"  {i:03d}| {p[:180]}")


def analyze_docx_catalog(path: Path, lines: list[str]) -> None:
    doc = Document(str(path))
    paras = [p.text.strip() for p in doc.paragraphs if p.text and p.text.strip()]
    lines.append("=" * 80)
    lines.append(f"DEEP DOCX: {path.name}")
    lines.append(f"tables={len(doc.tables)} nonempty_paras={len(paras)}")

    # Section headers
    section_re = re.compile(r"^([一二三四五六七八九十]+)[、.．]\s*(.+?)（(\d+)项）\s*$")
    item_re = re.compile(r"^(\d+)\.(.+)$")
    sub_re = re.compile(r"^（(\d+)）(.+)$")

    sections = []
    cur = None
    for p in paras:
        m = section_re.match(p)
        if m:
            cur = {"name": m.group(2), "count_claimed": int(m.group(3)), "items": 0, "subs": 0}
            sections.append(cur)
            continue
        if cur is None:
            continue
        if item_re.match(p):
            cur["items"] += 1
        elif sub_re.match(p):
            cur["subs"] += 1

    lines.append("SECTIONS:")
    for s in sections:
        lines.append(f"  {s['name']}: claimed={s['count_claimed']} top_items={s['items']} sub_items={s['subs']}")
    lines.append(f"TOTAL top_items={sum(s['items'] for s in sections)} claimed_sum={sum(s['count_claimed'] for s in sections)}")

    # Sample last paragraphs (to see if structure continues)
    lines.append("LAST 20 paras:")
    for p in paras[-20:]:
        lines.append(f"  | {p[:160]}")


def analyze_pdfs(lines: list[str]) -> None:
    report = json.loads(REPORT.read_text(encoding="utf-8"))
    lines.append("=" * 80)
    lines.append("PDF SUMMARY FROM REPORT + EXTRA")
    for rel, info in report["pdf"].items():
        lines.append("-" * 60)
        lines.append(f"PDF: {rel}")
        if "error" in info:
            lines.append(str(info))
            continue
        lines.append(
            f"  pages={info['page_count']} sample_pages={info['sample_pages']} "
            f"chars_in_sample={info['chars_in_sample']} "
            f"scanned={info['looks_scanned_or_image']} text_table={info['looks_like_text_tables']}"
        )
        lines.append("  FIRST 2000:")
        lines.append(info["first_2000_chars"])
        if info.get("extra_pages"):
            lines.append("  EXTRA:")
            for k, v in info["extra_pages"].items():
                lines.append(f"    {k}: {v if not isinstance(v, str) else v[:500]}")

    # Also try pdfminer-like check: image xobjects count via pypdf
    for p in sorted(ROOT.rglob("*.pdf")):
        reader = PdfReader(str(p))
        img_pages = 0
        text_pages = 0
        for page in reader.pages:
            t = (page.extract_text() or "").strip()
            if len(t) > 40:
                text_pages += 1
            # count images
            try:
                resources = page.get("/Resources")
                if resources:
                    resources = resources.get_object()
                    xobj = resources.get("/XObject")
                    if xobj:
                        xobj = xobj.get_object()
                        for _name, obj in xobj.items():
                            o = obj.get_object()
                            if o.get("/Subtype") == "/Image":
                                img_pages += 1
                                break
            except Exception:
                pass
        lines.append("-" * 40)
        lines.append(f"PDF image heuristic: {p.name}")
        lines.append(f"  pages_with_text>40chars={text_pages}/{len(reader.pages)} pages_with_image_xobject={img_pages}")


def main():
    lines: list[str] = []
    lines.append("FILE INVENTORY")
    for p in sorted(ROOT.rglob("*")):
        if p.is_file():
            rel = str(p.relative_to(ROOT)).replace("\\", "/")
            lines.append(f"  {p.suffix:6} {p.stat().st_size:10} bytes  {rel}")

    catalog = ROOT / "周口市住建局_2017完整分册与2018申报/01_2017年依据/01_附件1_住建局权责清单动态调整目录_368项.docx"
    attach6 = ROOT / "周口市住建局_2017完整分册与2018申报/01_2017年依据/02_附件6_住建局保留的权责清单及流程图.docx"
    analyze_docx_catalog(catalog, lines)
    analyze_docx_attachment6(attach6, lines)
    analyze_pdfs(lines)

    OUT.write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote {OUT} ({OUT.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
