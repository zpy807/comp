"""anydoc 原生库适配（ctypes / 子进程）；对齐 Go AnydocReader 的 PDF / 矢量图回退。"""

from __future__ import annotations

import ctypes
import io
import os
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from weknora.docreader.models import Document
from weknora.docreader.parser.pdf_parser import PDFParser

SUPPORTED = {
    "doc",
    "docx",
    "docm",
    "odt",
    "rtf",
    "ppt",
    "pptx",
    "pptm",
    "odp",
    "xls",
    "xlsx",
    "xlsm",
    "ods",
    "epub",
    "csv",
    "pdf",
}


def anydoc_available(_overrides=None) -> tuple[bool, str]:
    if _find_lib() or shutil.which("anydoc-cli") or os.environ.get("ANYDOC_CLI"):
        return True, ""
    return False, "anydoc 原生库未构建（设置 ANYDOC_LIB 或 ANYDOC_CLI）"


def supports(file_type: str) -> bool:
    return (file_type or "").lower().lstrip(".") in SUPPORTED


def parse_anydoc(
    content: bytes,
    file_name: str,
    file_type: str,
    *,
    extract_images: bool = True,
    fallback_parser: Any = None,
) -> Document:
    ft = (file_type or "").lower().lstrip(".")
    if not ft:
        ft = Path(file_name or "").suffix.lstrip(".").lower()

    if extract_images and ft == "pptx" and _office_has_vector_media(content, "ppt/media/"):
        return _fallback_markitdown(
            content, file_name, ft, fallback_parser, reason="pptx_vector_media"
        )
    if extract_images and ft == "docx" and _office_has_vector_media(content, "word/media/"):
        return _fallback_markitdown(
            content, file_name, ft, fallback_parser, reason="docx_vector_media"
        )

    if ft == "pdf":
        try:
            text = _convert(content, file_name, ft, extract_images=False)
            if len((text or "").strip()) < 20:
                return _fallback_pdf(content, file_name, fallback_parser, reason="scanned_pdf")
            return Document(
                content=text,
                metadata={"engine": "anydoc", "parser": "anydoc", "source_format": "pdf"},
            )
        except Exception as exc:
            return _fallback_pdf(
                content, file_name, fallback_parser, reason="invalid_structure", err=exc
            )

    text = _convert(content, file_name, ft, extract_images=extract_images)
    return Document(
        content=text or "",
        metadata={"engine": "anydoc", "parser": "anydoc", "source_format": ft},
    )


def _fallback_markitdown(
    content: bytes, file_name: str, file_type: str, fallback_parser, *, reason: str
) -> Document:
    if fallback_parser is None:
        raise RuntimeError(
            f"anydoc conversion of {file_name!r} with EMF/WMF images requires a connected docreader"
        )
    doc = fallback_parser.parse_file(
        file_name, file_type, content, parser_engine="markitdown"
    )
    meta = dict(doc.metadata or {})
    meta.setdefault("parser", "markitdown")
    meta["anydoc_fallback"] = reason
    doc.metadata = meta
    return doc


def _fallback_pdf(
    content: bytes, file_name: str, fallback_parser, *, reason: str, err: Exception | None = None
) -> Document:
    if fallback_parser is not None:
        doc = fallback_parser.parse_file(
            file_name, "pdf", content, parser_engine="builtin"
        )
        meta = dict(doc.metadata or {})
        meta.setdefault("parser", "builtin")
        meta["anydoc_fallback"] = reason
        if reason == "scanned_pdf" and not meta.get("image_source_type"):
            meta["image_source_type"] = "scanned_pdf"
        doc.metadata = meta
        return doc
    # 无 Parser 时直接走本地 PDFParser
    doc = PDFParser(file_name, "pdf").parse_into_text(content)
    meta = dict(doc.metadata or {})
    meta["anydoc_fallback"] = reason
    if reason == "scanned_pdf":
        meta.setdefault("image_source_type", "scanned_pdf")
    doc.metadata = meta
    _ = err
    return doc


def _office_has_vector_media(data: bytes, prefix: str) -> bool:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            for name in zf.namelist():
                if not name.startswith(prefix):
                    continue
                ext = Path(name).suffix.lower()
                if ext in (".emf", ".wmf"):
                    return True
    except Exception:
        return False
    return False


def _convert(content: bytes, file_name: str, file_type: str, *, extract_images: bool) -> str:
    cli = os.environ.get("ANYDOC_CLI") or shutil.which("anydoc-cli")
    if cli:
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / (file_name or f"input.{file_type}")
            src.write_bytes(content)
            out = Path(td) / "out.md"
            cmd = [cli, "convert", str(src), "-o", str(out)]
            if not extract_images:
                cmd.append("--no-images")
            subprocess.run(cmd, check=True, timeout=300, capture_output=True)
            return out.read_text(encoding="utf-8", errors="replace")
    lib = _find_lib()
    if not lib:
        raise RuntimeError("anydoc not available")
    dll = ctypes.CDLL(lib)
    if not hasattr(dll, "anydoc_convert_file"):
        raise RuntimeError("anydoc lib missing anydoc_convert_file")
    with tempfile.TemporaryDirectory() as td:
        src = Path(td) / (file_name or f"input.{file_type}")
        out = Path(td) / "out.md"
        src.write_bytes(content)
        dll.anydoc_convert_file.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int]
        dll.anydoc_convert_file.restype = ctypes.c_int
        rc = dll.anydoc_convert_file(
            str(src).encode(), str(out).encode(), 1 if extract_images else 0
        )
        if rc != 0 or not out.exists():
            raise RuntimeError(f"anydoc convert failed rc={rc}")
        return out.read_text(encoding="utf-8", errors="replace")


def _find_lib() -> str | None:
    env = os.environ.get("ANYDOC_LIB")
    if env and Path(env).exists():
        return env
    for name in ("anydoc.dll", "libanydoc.so", "libanydoc.dylib"):
        p = Path(name)
        if p.exists():
            return str(p.resolve())
    return None
