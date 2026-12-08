"""OpenDataLoader 辅助函数。从 ragbase/docreader/tests 移植，不启动 JVM。"""

from __future__ import annotations

import os
import sys
import tempfile
import types
from pathlib import Path
from unittest import mock

import pytest


def _skip_pkg_init(name: str, path: Path) -> None:
    if name in sys.modules:
        return
    mod = types.ModuleType(name)
    mod.__path__ = [str(path)]
    mod.__package__ = name
    sys.modules[name] = mod
    parent, _, child = name.rpartition(".")
    if parent and parent in sys.modules:
        setattr(sys.modules[parent], child, mod)


_root = Path(__file__).resolve().parents[1] / "packages" / "ragbase"
import ragbase  # noqa: E402

_skip_pkg_init("ragbase.docreader", _root / "docreader")
_skip_pkg_init("ragbase.docreader.parser", _root / "docreader" / "parser")

from ragbase.docreader.parser import opendataloader_parser as odl  # noqa: E402
from ragbase.docreader.parser.opendataloader_parser import (  # noqa: E402
    OpenDataLoaderParser,
    _collect_images_under_output,
    _find_markdown_file,
    _normalize_odl_image_url,
    _ping_hybrid,
    _rewrite_markdown_image_refs,
    _run_convert,
    opendataloader_available,
)


def test_hybrid_health_probe_blocks_private_url_before_request():
    with mock.patch(
        "ragbase.docreader.parser.opendataloader_parser.is_ssrf_safe_url",
        return_value=(False, "restricted test address"),
    ), mock.patch("urllib.request.build_opener") as build_opener:
        ok, msg = _ping_hybrid("http://127.0.0.1:8080", retries=1)
    assert ok is False
    assert "SSRF" in msg
    build_opener.assert_not_called()


def test_convert_blocks_private_hybrid_url():
    fake_module = mock.Mock()
    with mock.patch.dict(sys.modules, {"opendataloader_pdf": fake_module}):
        with pytest.raises(RuntimeError, match="SSRF"):
            _run_convert(
                "/tmp/input.pdf",
                "/tmp/output",
                "/tmp/output/images",
                overrides={
                    "odl_hybrid": "docling-fast",
                    "odl_hybrid_url": "http://169.254.169.254/latest/meta-data",
                },
            )
    fake_module.convert.assert_not_called()


def test_find_markdown_prefers_stem_match():
    with tempfile.TemporaryDirectory() as d:
        other = os.path.join(d, "other.md")
        target = os.path.join(d, "paper.md")
        with open(other, "w", encoding="utf-8") as f:
            f.write("x")
        with open(target, "w", encoding="utf-8") as f:
            f.write("# Title")
        assert _find_markdown_file(d, "paper") == target


def test_collect_and_rewrite_images():
    with tempfile.TemporaryDirectory() as d:
        img_dir = os.path.join(d, "images")
        os.makedirs(img_dir)
        with open(os.path.join(img_dir, "fig1.png"), "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n")
        images = _collect_images_under_output(d)
        assert "images/fig1.png" in images
        md = "See ![fig](images/fig1.png) and ![alt](./fig1.png)."
        out = _rewrite_markdown_image_refs(md, images)
        assert "![fig](images/fig1.png)" in out
        assert "![alt](images/fig1.png)" in out


def test_rewrite_angle_bracket_and_entity_urls():
    images = {"images/imageFile1.png": "e30="}
    for md_in in (
        "![image 1](<images/imageFile1.png>)",
        "![image 1](&lt;images/imageFile1.png&gt;)",
    ):
        assert _rewrite_markdown_image_refs(md_in, images) == "![image 1](images/imageFile1.png)"


def test_normalize_odl_image_url():
    assert _normalize_odl_image_url("&lt;images/imageFile2.png&gt;") == "images/imageFile2.png"
    assert _normalize_odl_image_url("<images/imageFile2.png>") == "images/imageFile2.png"


def test_short_text_falls_back_to_scanned_parser(monkeypatch):
    monkeypatch.setattr(odl, "opendataloader_available", lambda *a, **k: (True, ""))

    def fake_convert(pdf_path, output_dir, image_dir, overrides=None):
        stem = os.path.splitext(os.path.basename(pdf_path))[0]
        with open(os.path.join(output_dir, f"{stem}.md"), "w", encoding="utf-8") as f:
            f.write("x")

    monkeypatch.setattr(odl, "_run_convert", fake_convert)
    seen = {}

    class _Scan:
        def __init__(self, file_name="", file_type=""):
            seen["file_name"] = file_name

        def parse_into_text(self, content):
            from ragbase.docreader.models.document import Document

            return Document(content="scanned", metadata={"parser": "pdf_scanned"})

    fake_pdf = types.ModuleType("ragbase.docreader.parser.pdf_parser")
    fake_pdf.PDFScannedParser = _Scan
    monkeypatch.setitem(sys.modules, "ragbase.docreader.parser.pdf_parser", fake_pdf)
    doc = OpenDataLoaderParser(file_name="doc.pdf", file_type="pdf").parse_into_text(b"%PDF")
    assert doc.content == "scanned"
    assert seen["file_name"] == "doc.pdf"


def test_availability_requires_java(monkeypatch):
    monkeypatch.setattr(odl.shutil, "which", lambda name: None)
    monkeypatch.setattr(odl, "_package_available", lambda: (True, ""))
    ok, msg = opendataloader_available()
    assert ok is False
    assert "Java" in msg
