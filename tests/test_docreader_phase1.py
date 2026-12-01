from __future__ import annotations

import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages"))

from weknora.docreader.engine_rules import resolve_parser_engine
from weknora.docreader.parser import Parser, registry
from weknora.docparser.engines import list_all_engines
from weknora.docparser.router import parse_with_engines


def test_registry_has_core_engines():
    names = {e["name"] for e in registry.list_engines()}
    assert "builtin" in names
    assert "markitdown" in names
    assert "opendataloader" in names


def test_list_all_engines_includes_remote():
    names = {e["name"] for e in list_all_engines()}
    for n in (
        "builtin",
        "markitdown",
        "opendataloader",
        "simple",
        "anydoc",
        "mineru",
        "mineru_cloud",
        "paddleocr_vl",
        "paddleocr_vl_cloud",
        "weknoracloud",
    ):
        assert n in names


def test_parse_txt_and_json():
    # 对齐上游：txt/json 走 App simple，不进 builtin registry
    p = Parser()
    doc = parse_with_engines(p, file_name="a.txt", file_type="txt", content=b"hello duty\n\nworld")
    assert "hello" in doc.content
    assert doc.source_blocks
    doc2 = parse_with_engines(p, file_name="a.json", file_type="json", content=b'{"a":1}')
    assert "a" in doc2.content


def test_parse_pdf_basic():
    from pypdf import PdfWriter

    buf = io.BytesIO()
    w = PdfWriter()
    w.add_blank_page(width=200, height=200)
    w.write(buf)
    # 空白页无图时上游可判为 text 且正文为空；强制扫描验证渲染链路
    doc = Parser().parse_file(
        "blank.pdf",
        "pdf",
        buf.getvalue(),
        engine_overrides={"pdf_force_scanned": True},
    )
    assert doc.content
    assert "page_1" in doc.content or doc.images
    assert doc.metadata.get("page_count") == 1
    assert doc.metadata.get("image_source_type") == "scanned_pdf"


def test_excel_header_override():
    try:
        import openpyxl
    except ImportError:
        return
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["姓名", "部门"])
    ws.append(["张三", "研发"])
    buf = io.BytesIO()
    wb.save(buf)
    raw = buf.getvalue()
    doc = Parser().parse_file(
        "t.xlsx",
        "xlsx",
        raw,
        engine_overrides={"xlsx_first_row_as_header": True},
    )
    assert "姓名: 张三" in doc.content or "张三" in doc.content
    assert any(b.get("locator", {}).get("type") == "sheet" for b in doc.source_blocks)


def test_resolve_parser_engine_rules():
    engine, overrides = resolve_parser_engine(
        "xlsx",
        {
            "parser_engine_rules": [
                {
                    "file_types": ["xlsx", "xls"],
                    "engine": "builtin",
                    "xlsx_first_row_as_header": True,
                }
            ]
        },
    )
    assert engine == "builtin"
    assert overrides.get("xlsx_first_row_as_header") is True


def test_ssrf_blocks_localhost():
    from weknora.docreader.utils.ssrf import is_ssrf_safe_url

    assert is_ssrf_safe_url("http://127.0.0.1/x")[0] is False
    assert is_ssrf_safe_url("http://169.254.169.254/latest")[0] is False
