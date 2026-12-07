"""anydoc 进程内文档转换。对齐 Go AnydocReader。

嵌入图按文档模型插回 Markdown 原位。没有文字层、或结构被 anydoc 拒绝的 PDF，
交给 builtin。带 EMF/WMF 的 PPTX/DOCX 交给 markitdown（那边能光栅化）。
金山扩展名转换失败时，wps/et 回 builtin，dps 回 markitdown。
"""

from __future__ import annotations

import base64
import io
import logging
import zipfile
from pathlib import Path
from typing import Any

from weknora.docparser import anydoc_binding as anydoc
from weknora.docreader.models import Document

logger = logging.getLogger(__name__)

SUPPORTED = set(anydoc.SUPPORTED_EXTENSIONS)

_ZIP_LOCAL = b"PK\x03\x04"


def anydoc_available(_overrides=None) -> tuple[bool, str]:
    if anydoc.available():
        return True, ""
    return False, anydoc.unavailable_reason()


def supports(file_type: str) -> bool:
    fmt, ok = anydoc.format_for_file(file_type, "")
    return ok and bool(fmt)


def parse_anydoc(
    content: bytes,
    file_name: str,
    file_type: str,
    *,
    extract_images: bool = True,
    fallback_parser: Any = None,
    url: str = "",
) -> Document:
    if url and not content:
        raise RuntimeError("anydoc engine reads uploaded documents, not URLs")

    ft = _file_type(file_type, file_name)
    fmt, ok = anydoc.format_for_file(ft, file_name)
    if not ok:
        raise RuntimeError(f"anydoc engine does not support file type {ft!r}")

    # WPS / 改过扩展名的 Office 文件，内容其实是 OOXML 压缩包。
    if content.startswith(_ZIP_LOCAL):
        if fmt == "doc":
            fmt = "docx"
        elif fmt == "ppt":
            fmt = "pptx"

    if extract_images and ft in ("pptx", "ppt", "dps") and _office_has_vector_media(
        content, "ppt/media/"
    ):
        return _read_vector_pptx(content, file_name, ft, fallback_parser)
    if extract_images and ft in ("docx", "doc", "wps") and _office_has_vector_media(
        content, "word/media/"
    ):
        return _read_vector_docx(content, file_name, ft, fallback_parser)

    converted = None
    err: Exception | None = None
    try:
        converted = anydoc.convert(content, fmt, with_assets=extract_images)
    except Exception as exc:
        err = exc

    if fmt == "pdf" and anydoc.pdf_invalid_structure(err):
        return _read_pdf_fallback(
            content, file_name, fallback_parser, err, "invalid_structure"
        )
    if fmt == "pdf" and (anydoc.pdf_needs_ocr(err) or _pdf_markdown_is_empty(converted, err)):
        return _read_pdf_fallback(content, file_name, fallback_parser, err, "scanned_pdf")
    if err is not None and _is_kingsoft(ft) and _should_fallback_kingsoft(err):
        return _read_kingsoft_fallback(content, file_name, ft, fallback_parser, err)
    if err is not None:
        raise RuntimeError(f"anydoc conversion failed for {file_name!r}: {err}") from err

    assert converted is not None
    if converted.assets_error is not None:
        logger.warning(
            "[anydoc] %r parsed as text but its images were dropped: %s",
            file_name,
            converted.assets_error,
        )
    return Document(
        content=converted.markdown,
        images=_images_from_assets(converted.assets),
        metadata={
            "parser": "anydoc",
            "engine": "anydoc",
            "anydoc_version": anydoc.version(),
            "source_format": fmt,
        },
    )


def _file_type(file_type: str, file_name: str) -> str:
    ft = (file_type or "").strip().lower().lstrip(".")
    if ft:
        return ft
    return Path(file_name or "").suffix.lower().lstrip(".")


def _office_has_vector_media(data: bytes, prefix: str) -> bool:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            for info in archive.infolist():
                if info.is_dir() or not info.filename.startswith(prefix):
                    continue
                ext = Path(info.filename).suffix.lower()
                if ext in (".emf", ".wmf"):
                    return True
    except Exception:
        return False
    return False


def _can_fallback(fallback) -> bool:
    if fallback is None:
        return False
    connected = getattr(fallback, "is_connected", None)
    if callable(connected):
        return bool(connected())
    return True


def _read_vector_docx(content, file_name, file_type, fallback) -> Document:
    if not _can_fallback(fallback):
        raise RuntimeError(
            f"anydoc conversion of {file_name!r} with EMF/WMF images requires a connected docreader"
        )
    return _run_fallback(
        fallback,
        content,
        file_name,
        file_type,
        engine="markitdown",
        reason="docx_vector_media",
        fail_prefix="anydoc DOCX vector-media fallback",
    )


def _read_vector_pptx(content, file_name, file_type, fallback) -> Document:
    if not _can_fallback(fallback):
        raise RuntimeError(
            f"anydoc conversion of {file_name!r} with EMF/WMF images requires a connected docreader "
            "with MarkItDown and ImageMagick"
        )
    logger.info(
        "[anydoc] %r contains EMF/WMF images, falling back to markitdown for rasterization",
        file_name,
    )
    return _run_fallback(
        fallback,
        content,
        file_name,
        file_type,
        engine="markitdown",
        reason="pptx_vector_media",
        fail_prefix="anydoc PPTX vector-media fallback",
    )


def _pdf_markdown_is_empty(converted, err: Exception | None) -> bool:
    if err is not None or converted is None:
        return False
    return (converted.markdown or "").strip() == ""


def _read_pdf_fallback(content, file_name, fallback, convert_err, reason: str) -> Document:
    if not _can_fallback(fallback):
        if convert_err is not None:
            raise RuntimeError(
                f"anydoc conversion failed for {file_name!r}: {convert_err}"
            ) from convert_err
        raise RuntimeError(
            f"anydoc conversion failed for {file_name!r}: PDF has no extractable text; OCR is required"
        )
    logger.info("[anydoc] falling back to builtin for %r: %s", file_name, reason)
    try:
        result = fallback.parse_file(file_name, "pdf", content, parser_engine="builtin")
    except Exception as exc:
        raise RuntimeError(
            f"anydoc PDF fallback ({reason}) failed for {file_name!r}: {exc}"
        ) from exc
    if result is None:
        raise RuntimeError(
            f"anydoc PDF fallback ({reason}) returned no result for {file_name!r}"
        )
    meta = dict(result.metadata or {})
    if not meta.get("parser"):
        meta["parser"] = "builtin"
    meta["anydoc_fallback"] = reason
    if reason == "scanned_pdf" and not meta.get("image_source_type"):
        meta["image_source_type"] = "scanned_pdf"
    result.metadata = meta
    return result


def _is_kingsoft(ft: str) -> bool:
    return ft in ("wps", "et", "dps")


def _should_fallback_kingsoft(err: Exception) -> bool:
    return (
        not anydoc.is_error(err, anydoc.ErrUnavailable)
        and not anydoc.is_error(err, anydoc.ErrEncrypted)
        and not anydoc.is_error(err, anydoc.ErrResourceLimit)
    )


def _read_kingsoft_fallback(content, file_name, ft, fallback, convert_err) -> Document:
    if not _can_fallback(fallback):
        raise RuntimeError(
            f"anydoc conversion failed for {file_name!r}: {convert_err}"
        ) from convert_err
    engine = "markitdown" if ft == "dps" else "builtin"
    logger.info(
        "[anydoc] falling back to %s for Kingsoft document %r: %s",
        engine,
        file_name,
        convert_err,
    )
    return _run_fallback(
        fallback,
        content,
        file_name,
        ft,
        engine=engine,
        reason="kingsoft_format",
        fail_prefix=f"anydoc Kingsoft fallback ({engine})",
    )


def _run_fallback(fallback, content, file_name, file_type, *, engine, reason, fail_prefix) -> Document:
    try:
        result = fallback.parse_file(
            file_name, file_type, content, parser_engine=engine
        )
    except Exception as exc:
        raise RuntimeError(f"{fail_prefix} failed for {file_name!r}: {exc}") from exc
    if result is None:
        raise RuntimeError(f"{fail_prefix} returned no result for {file_name!r}")
    meta = dict(result.metadata or {})
    if not meta.get("parser"):
        meta["parser"] = engine
    meta["anydoc_fallback"] = reason
    result.metadata = meta
    return result


def _images_from_assets(assets: list) -> dict[str, str]:
    if not assets:
        return {}
    images: dict[str, str] = {}
    for asset in assets:
        ref = anydoc.IMAGE_DIR + asset.name
        images[ref] = base64.b64encode(asset.data).decode("ascii")
    return images
