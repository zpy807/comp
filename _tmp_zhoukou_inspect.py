# -*- coding: utf-8 -*-
"""Inspect Zhoukou duty-list sample docs (docx + pdf)."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(r"d:\project\comp\docs\职责清单_实验数据\职权调整实例_周口市住建局")
OUT = Path(r"d:\project\comp\_tmp_zhoukou_report.json")
PYDOCX = True
PYPDF = True

try:
    from docx import Document
except ImportError:
    PYDOCX = False

try:
    from pypdf import PdfReader
except ImportError:
    PYPDF = False


def cell_text(cell) -> str:
    return "\n".join(p.text.strip() for p in cell.paragraphs if p.text and p.text.strip()).strip()


def dump_docx(path: Path) -> dict:
    doc = Document(str(path))
    paras = [p.text.strip() for p in doc.paragraphs if p.text and p.text.strip()]
    tables_info = []
    for ti, table in enumerate(doc.tables):
        rows_dump = []
        for ri, row in enumerate(table.rows[:8]):  # a bit more for header detection
            cells = [cell_text(c) for c in row.cells]
            rows_dump.append(cells)
        # header-like: first row; also look for row with many short labels
        header_like = rows_dump[0] if rows_dump else []
        # unique column count estimate
        ncol = len(header_like)
        tables_info.append(
            {
                "index": ti,
                "nrows": len(table.rows),
                "ncols": ncol,
                "header_like_row": header_like,
                "first_3_data_rows": rows_dump[:3],
                "rows_0_to_7": rows_dump,
            }
        )
    return {
        "paragraph_count_total": len(doc.paragraphs),
        "paragraph_count_nonempty": len(paras),
        "first_30_nonempty_paragraphs": paras[:30],
        "table_count": len(doc.tables),
        "tables": tables_info,
    }


def dump_pdf(path: Path) -> dict:
    reader = PdfReader(str(path))
    n = len(reader.pages)
    sample_pages = min(3, n)
    texts = []
    empty_pages = 0
    for i in range(sample_pages):
        t = reader.pages[i].extract_text() or ""
        texts.append(t)
        if not t.strip():
            empty_pages += 1
    joined = "\n\n===== PAGE BREAK =====\n\n".join(texts)
    # Also try extracting a middle page and last page if longer
    extra = {}
    if n > 3:
        mid = n // 2
        for label, idx in [("middle", mid), ("last", n - 1)]:
            t = reader.pages[idx].extract_text() or ""
            extra[f"page_{idx}_chars"] = len(t)
            extra[f"page_{idx}_sample"] = t[:800]
    # Heuristic: scanned if little extractable text
    total_chars = sum(len(t.strip()) for t in texts)
    looks_scanned = total_chars < 80 or empty_pages == sample_pages
    looks_text_table = ("|" in joined) or ("序号" in joined) or ("职权" in joined) or ("\t" in joined)
    return {
        "page_count": n,
        "sample_pages": sample_pages,
        "chars_in_sample": total_chars,
        "looks_scanned_or_image": looks_scanned,
        "looks_like_text_tables": looks_text_table and not looks_scanned,
        "first_2000_chars": joined[:2000],
        "extra_pages": extra,
    }


def main():
    report = {
        "root": str(ROOT),
        "python_docx_available": PYDOCX,
        "pypdf_available": PYPDF,
        "files": [],
        "docx": {},
        "pdf": {},
    }
    for p in sorted(ROOT.rglob("*")):
        if not p.is_file():
            continue
        rel = str(p.relative_to(ROOT)).replace("\\", "/")
        entry = {
            "relative_path": rel,
            "extension": p.suffix.lower(),
            "size_bytes": p.stat().st_size,
            "size_kb": round(p.stat().st_size / 1024, 1),
            "size_mb": round(p.stat().st_size / (1024 * 1024), 2),
        }
        report["files"].append(entry)
        key = rel
        if p.suffix.lower() == ".docx":
            if not PYDOCX:
                report["docx"][key] = {"error": "python-docx not installed"}
            else:
                try:
                    report["docx"][key] = dump_docx(p)
                except Exception as e:
                    report["docx"][key] = {"error": repr(e)}
        elif p.suffix.lower() == ".pdf":
            if not PYPDF:
                report["pdf"][key] = {"error": "pypdf not installed"}
            else:
                try:
                    report["pdf"][key] = dump_pdf(p)
                except Exception as e:
                    report["pdf"][key] = {"error": repr(e)}

    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote {OUT}")
    print(f"files={len(report['files'])} docx={len(report['docx'])} pdf={len(report['pdf'])}")


if __name__ == "__main__":
    main()
