"""从 MinerU 结果 ZIP 抽取 markdown 与图片（带体积预算）。"""

from __future__ import annotations

import base64
import mimetypes
from pathlib import Path
from urllib.parse import unquote

from weknora.docparser.markdown_images import extract_image_refs
from weknora.docparser.zip_limits import (
    ResultPackageTooLarge,
    MINERU_MAX_IMAGE_BYTES_ENV,
    mineru_max_image_bytes,
    open_zip_bytes,
    read_zip_entry_capped,
)


def extract_markdown_zip(
    zip_data: bytes,
    *,
    log_label: str = "MinerU",
    max_images: int | None = None,
) -> tuple[str, dict[str, str]]:
    """返回 (markdown, {original_ref: base64})。"""
    if max_images is None:
        max_images = mineru_max_image_bytes()
    with open_zip_bytes(zip_data) as zf:
        entries = {info.filename: info for info in zf.infolist() if not info.is_dir()}
        md_files = [n for n in entries if n.endswith(".md")]
        if not md_files:
            raise RuntimeError("no .md file found in zip")
        md_files.sort(key=lambda n: (n.count("/"), n))
        md_name = md_files[0]
        md_text = read_zip_entry_capped(zf, entries[md_name]).decode("utf-8", errors="replace")
        md_dir = str(Path(md_name).parent).replace("\\", "/")
        if md_dir == ".":
            md_dir = ""

        images: dict[str, str] = {}
        image_bytes = 0
        seen: set[str] = set()
        for img_path in extract_image_refs(md_text):
            if img_path.startswith(("http://", "https://", "data:")):
                continue
            if img_path in seen:
                continue
            seen.add(img_path)
            resolved = _resolve_in_zip(img_path, md_dir, entries)
            if resolved is None:
                continue
            raw = read_zip_entry_capped(zf, entries[resolved])
            if image_bytes + len(raw) > max_images:
                raise ResultPackageTooLarge(
                    f"images in {log_label!r} reached {image_bytes + len(raw)} bytes "
                    f"and exceed configured limit {max_images} bytes ({MINERU_MAX_IMAGE_BYTES_ENV})"
                )
            image_bytes += len(raw)
            images[img_path] = base64.b64encode(raw).decode("ascii")
        return md_text, images


def content_list_from_zip(zip_data: bytes) -> bytes | None:
    """尽量取出 content_list / middle.json（有则返回原始字节）。"""
    try:
        with open_zip_bytes(zip_data) as zf:
            names = [n for n in zf.namelist() if not n.endswith("/")]
            preferred = [
                n
                for n in names
                if n.endswith("content_list.json")
                or n.endswith("middle.json")
                or n.endswith("_content_list.json")
            ]
            preferred.sort(key=lambda n: (n.count("/"), n))
            if preferred:
                return read_zip_entry_capped(zf, zf.getinfo(preferred[0]))
    except Exception:
        return None
    return None


def guess_mime(path: str) -> str:
    mime, _ = mimetypes.guess_type(path)
    return mime or "image/png"


def _resolve_in_zip(img_path: str, md_dir: str, entries: dict) -> str | None:
    candidates = [img_path.replace("\\", "/")]
    try:
        decoded = unquote(candidates[0])
        if decoded != candidates[0]:
            candidates.append(decoded)
    except Exception:
        pass
    for c in candidates:
        c = c.lstrip("./")
        if c in entries:
            return c
        if md_dir:
            joined = f"{md_dir}/{c}"
            if joined in entries:
                return joined
    return None
