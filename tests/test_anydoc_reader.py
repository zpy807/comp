"""anydoc 读取引擎的分支，对齐 Go anydoc_reader_test（不依赖原生库）。"""

from __future__ import annotations

import base64
import io
import struct
import sys
import types
import zipfile
from pathlib import Path

import pytest


def _skip_pkg_init(name: str, path: Path) -> None:
    """跳过会把整个解析器栈拉进来的包初始化，只加载这次要测的文件。"""
    if name in sys.modules:
        return
    mod = types.ModuleType(name)
    mod.__path__ = [str(path)]
    mod.__package__ = name
    sys.modules[name] = mod
    parent, _, child = name.rpartition(".")
    if parent and parent in sys.modules:
        setattr(sys.modules[parent], child, mod)


_root = Path(__file__).resolve().parents[1] / "packages" / "weknora"
import weknora  # noqa: E402

_skip_pkg_init("weknora.docreader", _root / "docreader")
_skip_pkg_init("weknora.docparser", _root / "docparser")

from weknora.docparser import anydoc_adapter, anydoc_binding  # noqa: E402
from weknora.docreader.models import Document


class _Fallback:
    def __init__(self, result=None, err=None, connected=True):
        self.result = result
        self.err = err
        self.connected = connected
        self.calls = []

    def is_connected(self):
        return self.connected

    def parse_file(self, file_name, file_type, content, parser_engine="", engine_overrides=None):
        self.calls.append(
            {
                "file_name": file_name,
                "file_type": file_type,
                "content": content,
                "engine": parser_engine,
            }
        )
        if self.err:
            raise self.err
        return self.result


def _u32(n: int) -> bytes:
    return struct.pack("<I", n)


def _i32(n: int) -> bytes:
    return struct.pack("<i", n)


def _u64(n: int) -> bytes:
    return struct.pack("<Q", n)


def _s(text: str) -> bytes:
    raw = text.encode()
    return _u32(len(raw)) + raw


def test_image_names_and_section_match_go():
    # 标题「章」下面一张 png，alt 两侧有空格。图片名按出现顺序，第一节引用优先。
    blob = b"".join(
        [
            _u32(2),
            _i32(0),
            bytes([1]),
            _i32(-1),
            _u32(1),
            _i32(0),
            _s("章"),
            bytes([0, 0, 0, 0]),
            _i32(1),
            _u32(1),
            _i32(2),
            _s(" 图 "),
            _i32(1),
            _u64(0),
            _u32(0),
            _u32(1),
            _u64(0),
            _s("image/png"),
            _s("word/media/image1.png"),
            _u32(4) + b"PNG!",
        ]
    )
    doc = anydoc_binding._Decoder(blob).document()
    assets = anydoc_binding.collect_assets(doc)
    assert len(assets) == 1
    assert assets[0].name == "image-1.png"
    assert assets[0].alt == "图"
    assert assets[0].section == "章"
    assert assets[0].data == b"PNG!"
    images = anydoc_adapter._images_from_assets(assets)
    assert base64.b64decode(images["images/image-1.png"]) == b"PNG!"


def test_extension_table_matches_go():
    assert anydoc_binding.extension_for("image/jpeg") == ".jpg"
    assert anydoc_binding.extension_for("image/svg+xml") == ".svg"
    assert anydoc_binding.extension_for("image/emf") == ".emf"
    assert anydoc_binding.extension_for("application/octet-stream") == ".bin"


def test_rejects_unsupported_and_url():
    with pytest.raises(RuntimeError, match="png"):
        anydoc_adapter.parse_anydoc(b"not a png", "photo.png", "png")
    with pytest.raises(RuntimeError, match="not URLs"):
        anydoc_adapter.parse_anydoc(b"", "report.docx", "docx", url="https://example.com/report.docx")


def test_zip_legacy_extension_is_treated_as_ooxml(monkeypatch):
    seen = {}

    def fake_convert(data, fmt, *, with_assets):
        seen["fmt"] = fmt
        seen["assets"] = with_assets
        return anydoc_binding.Result(markdown="# ok")

    monkeypatch.setattr(anydoc_adapter.anydoc, "convert", fake_convert)
    monkeypatch.setattr(anydoc_adapter.anydoc, "version", lambda: "0.2.4")
    raw = b"PK\x03\x04" + b"rest"
    doc = anydoc_adapter.parse_anydoc(raw, "old.doc", "doc", extract_images=False)
    assert seen["fmt"] == "docx"
    assert seen["assets"] is False
    assert doc.metadata["source_format"] == "docx"
    assert doc.metadata["parser"] == "anydoc"


def test_vector_pptx_uses_markitdown():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("ppt/media/chart.emf", b"emf")
    fb = _Fallback(result=Document(content="raster", metadata={}))
    doc = anydoc_adapter.parse_anydoc(buf.getvalue(), "deck.pptx", "pptx", fallback_parser=fb)
    assert fb.calls[0]["engine"] == "markitdown"
    assert doc.metadata["anydoc_fallback"] == "pptx_vector_media"
    assert doc.metadata["parser"] == "markitdown"


def test_vector_without_fallback_names_imagemagick():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("ppt/media/chart.wmf", b"wmf")
    with pytest.raises(RuntimeError, match="ImageMagick"):
        anydoc_adapter.parse_anydoc(buf.getvalue(), "deck.pptx", "pptx")


def test_scanned_pdf_fallback(monkeypatch):
    monkeypatch.setattr(
        anydoc_adapter.anydoc,
        "convert",
        lambda *a, **k: (_ for _ in ()).throw(
            anydoc_binding.ConvertError("needs_ocr", "PDF has no extractable text: OCR is required")
        ),
    )
    fb = _Fallback(
        result=Document(
            content="![page](images/page_1.jpg)",
            metadata={"image_source_type": "scanned_pdf"},
        )
    )
    doc = anydoc_adapter.parse_anydoc(b"%PDF", "exam.pdf", "pdf", fallback_parser=fb)
    assert fb.calls[0]["engine"] == "builtin"
    assert doc.metadata["anydoc_fallback"] == "scanned_pdf"
    assert "page_1" in doc.content


def test_scanned_pdf_without_fallback_keeps_ocr_error(monkeypatch):
    monkeypatch.setattr(
        anydoc_adapter.anydoc,
        "convert",
        lambda *a, **k: (_ for _ in ()).throw(
            anydoc_binding.AnyDocError("PDF has no extractable text: OCR is required")
        ),
    )
    with pytest.raises(RuntimeError, match="OCR is required"):
        anydoc_adapter.parse_anydoc(b"%PDF", "exam.pdf", "pdf")


def test_disconnected_fallback_keeps_error(monkeypatch):
    monkeypatch.setattr(
        anydoc_adapter.anydoc,
        "convert",
        lambda *a, **k: (_ for _ in ()).throw(
            anydoc_binding.ConvertError("malformed", "invalid PDF structure")
        ),
    )
    fb = _Fallback(connected=False)
    with pytest.raises(RuntimeError, match="invalid PDF structure"):
        anydoc_adapter.parse_anydoc(b"%PDF", "report.pdf", "pdf", fallback_parser=fb)


def test_empty_pdf_markdown_is_scanned(monkeypatch):
    monkeypatch.setattr(
        anydoc_adapter.anydoc,
        "convert",
        lambda *a, **k: anydoc_binding.Result(markdown="   "),
    )
    fb = _Fallback(result=Document(content="pages", metadata={}))
    doc = anydoc_adapter.parse_anydoc(b"%PDF", "scan.pdf", "pdf", fallback_parser=fb)
    assert doc.metadata["anydoc_fallback"] == "scanned_pdf"
    assert doc.metadata["image_source_type"] == "scanned_pdf"


def test_kingsoft_dps_uses_markitdown_and_encrypted_does_not(monkeypatch):
    real_convert = anydoc_binding.convert

    def boom(*a, **k):
        raise anydoc_binding.ConvertError("malformed", "not a presentation")

    monkeypatch.setattr(anydoc_adapter.anydoc, "convert", boom)
    fb = _Fallback(result=Document(content="ok", metadata={}))
    doc = anydoc_adapter.parse_anydoc(b"dps", "a.dps", "dps", fallback_parser=fb)
    assert fb.calls[0]["engine"] == "markitdown"
    assert doc.metadata["anydoc_fallback"] == "kingsoft_format"

    def encrypted(*a, **k):
        raise anydoc_binding.ConvertError("encrypted", "document is encrypted")

    monkeypatch.setattr(anydoc_adapter.anydoc, "available", lambda: True)
    monkeypatch.setattr(anydoc_adapter.anydoc, "to_markdown_bytes", encrypted)
    monkeypatch.setattr(anydoc_adapter.anydoc, "convert", real_convert)
    with pytest.raises(RuntimeError, match="encrypted"):
        anydoc_adapter.parse_anydoc(
            b"wps", "a.wps", "wps", extract_images=False, fallback_parser=fb
        )
    assert len(fb.calls) == 1
