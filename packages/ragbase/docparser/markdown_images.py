"""Markdown / HTML 图片引用扫描（对齐 Go extractImageRefsFromContent）。"""

from __future__ import annotations

import re
from urllib.parse import unquote

_IMG_MD = re.compile(r"!\[(.*?)\]\(([^()\n]*(?:\([^)]*\)[^()\n]*)*)\)")
_IMG_HTML = re.compile(r"""(?is)<img\b[^>]*?\bsrc\s*=\s*(["'])(.*?)\1""")
_ESCAPED_IMG = re.compile(r"!\\\[(.*?)\\?\]\(([^()\n]*(?:\([^)]*\)[^()\n]*)*)\)")
_ESCAPED_HEADING = re.compile(r"(?m)^\\(#{1,6})(\s+)")


def extract_image_refs(content: str) -> list[str]:
    refs: list[str] = []
    for m in _IMG_MD.finditer(content or ""):
        refs.append((m.group(2) or "").strip())
    for m in _IMG_HTML.finditer(content or ""):
        refs.append(m.group(2) or "")
    return refs


def normalize_image_path(path: str) -> str:
    p = (path or "").strip()
    if not p:
        return ""
    try:
        decoded = unquote(p)
        if decoded:
            p = decoded
    except Exception:
        pass
    p = p.lstrip("./")
    p = p.lstrip("/")
    if p.startswith("images/"):
        p = p[len("images/") :]
    return p


def match_image_refs(md_content: str, image_path: str) -> list[str]:
    target = normalize_image_path(image_path)
    if not target:
        return []
    matched: list[str] = []
    seen: set[str] = set()
    for ref in extract_image_refs(md_content):
        if normalize_image_path(ref) != target:
            continue
        if ref in seen:
            continue
        matched.append(ref)
        seen.add(ref)
    return matched


def unescape_markdown_image_syntax(content: str) -> str:
    return _ESCAPED_IMG.sub(r"![\1](\2)", content or "")


def normalize_escaped_headings(content: str) -> str:
    return _ESCAPED_HEADING.sub(r"\1\2", content or "")


def normalize_mineru_markdown(content: str) -> str:
    content = unescape_markdown_image_syntax(content)
    content = normalize_escaped_headings(content)
    return content


def original_image_markdown(file_name: str) -> tuple[str, str]:
    from urllib.parse import quote

    name = file_name or "image.png"
    ref = "images/" + quote(name, safe="")
    alt = (
        name.replace("\\", "\\\\")
        .replace("[", "\\[")
        .replace("]", "\\]")
        .replace("\r\n", " ")
        .replace("\r", " ")
        .replace("\n", " ")
    )
    return f"![{alt}]({ref})", ref


def ensure_original_image_ref(
    *,
    file_name: str,
    file_type: str,
    content: bytes,
    md: str,
    images: dict[str, str],
) -> tuple[str, dict[str, str]]:
    import base64

    ft = (file_type or "").lower().lstrip(".")
    if not ft and file_name:
        from pathlib import Path

        ft = Path(file_name).suffix.lstrip(".").lower()
    if ft not in {"jpg", "jpeg", "png", "gif", "bmp", "tiff", "webp"}:
        return md, images
    if not content:
        return md, images
    name = file_name or f"image.{ft}"
    line, ref = original_image_markdown(name)
    if f"images/{name}" in md or ref in md:
        return md, images
    md = line if not (md or "").strip() else f"{line}\n\n{md}"
    images = dict(images or {})
    images[ref] = base64.b64encode(content).decode("ascii")
    return md, images
