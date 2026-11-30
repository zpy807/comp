from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages"))

from ingest.registry import ParserEngineRegistry, ParsedDocument


def test_builtin_txt_and_supported_list():
    reg = ParserEngineRegistry()
    doc = reg.parse_bytes(b"hello\nworld", file_name="a.txt", file_type="txt")
    assert isinstance(doc, ParsedDocument)
    assert "hello" in doc.content
    assert "docx" in reg.supported()
    assert "pptx" in reg.supported()


def test_pptx_fallback_engine():
    reg = ParserEngineRegistry()
    # 无真实 pptx 时至少能解析到 office 引擎类
    cls = reg.get_parser_class("", "pptx")
    assert cls.__name__ == "PptxParser"
