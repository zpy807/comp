from __future__ import annotations

import base64
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages"))

from weknora.docparser.router import parse_with_engines
from weknora.docreader.app_env import load_app_env
from weknora.docreader.models import Document
from weknora.docreader.parser import Parser
from weknora.docreader.utils.ssrf import is_ssrf_safe_url
from weknora.docparser.image_pipeline import preprocess_image, run_image_pipeline
from weknora.docparser.mineru import _split_pdf_for_cloud
from weknora.docparser.simple_reader import parse_simple


FIXTURES = ROOT / "tests" / "fixtures" / "docreader"


def test_document_process_timeout_env(monkeypatch):
    monkeypatch.setenv("WEKNORA_DOCUMENT_PROCESS_TIMEOUT", "30m")
    monkeypatch.setenv("WEKNORA_DOCREADER_CALL_TIMEOUT", "10m")
    cfg = load_app_env()
    assert cfg.document_process_timeout_sec == 1800
    assert cfg.docreader_call_timeout_sec == 600


def test_simple_engine_preferred_when_no_engine():
    raw = (FIXTURES / "sample.txt").read_bytes()
    doc = parse_with_engines(
        Parser(),
        file_name="sample.txt",
        file_type="txt",
        content=raw,
        parser_engine="",
    )
    assert "巡检" in doc.content


def test_simple_reader_csv():
    doc = parse_simple("a.csv", "csv", b"a,b\n1,2\n")
    assert doc is not None
    assert "1" in doc.content


def test_ssrf_blocks_metadata_and_local():
    assert is_ssrf_safe_url("http://metadata.google.internal/")[0] is False
    assert is_ssrf_safe_url("http://localhost/admin")[0] is False
    assert is_ssrf_safe_url("ftp://example.com/x")[0] is False


def test_image_pipeline_smartocr_scanned_placeholder():
    # 无 OCR 后端时不应崩溃，内容保持原样或仅拼接空
    tiny = base64.b64encode(b"\x89PNG\r\n\x1a\n").decode("ascii")
    doc = Document(
        content="page",
        images={"images/page_1.jpg": tiny},
        metadata={"image_source_type": "scanned_pdf"},
    )
    out = run_image_pipeline(
        doc,
        kb_config={
            "image_processing_config": {
                "image_pipeline": "smartocr",
                "image_pipeline_params": {
                    "smartocr": {"enable_ocr": True, "enable_caption": False}
                },
            }
        },
    )
    assert "page" in out.content


def test_preprocess_image_noop_on_junk():
    assert preprocess_image(b"not-an-image", mode="auto") == b"not-an-image"


def test_split_pdf_small_returns_single():
    raw = (FIXTURES / "blank.pdf").read_bytes()
    parts = _split_pdf_for_cloud(raw)
    assert len(parts) == 1
    assert parts[0] == raw


def test_parse_url_ssrf_safe_public_or_skip():
    # 不发起真实外网；只验证 Parser 接口存在
    p = Parser()
    assert hasattr(p, "parse_url")
