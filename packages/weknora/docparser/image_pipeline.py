"""图片处理管线：default / smartocr（对齐 Go ImageResolver 多模态侧的 OCR/Caption）。"""

from __future__ import annotations

import base64
import io
import re
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

from weknora.docreader.models import Document
from weknora.docreader.utils.ssrf import is_ssrf_safe_url

_MIN_IMAGE_DIM = 64
_MIN_IMAGE_BYTES = 512
_MAX_REMOTE_IMAGE = 32 << 20


def run_image_pipeline(
    doc: Document,
    *,
    kb_config: dict[str, Any] | None = None,
    saved_images: dict[str, str] | None = None,
) -> Document:
    cfg = kb_config or {}
    img_cfg = cfg.get("image_processing_config") or {}
    pipeline = img_cfg.get("image_pipeline") or (
        "smartocr" if img_cfg.get("image_attrs_enabled") else "default"
    )
    params = (img_cfg.get("image_pipeline_params") or {}).get(pipeline) or {}
    # ProcessKnowledge 已跑过 ImageResolver；这里再兜底一次远程图
    doc = _resolve_remote_images(doc)
    texts: list[str] = []
    for name, b64 in (doc.images or {}).items():
        raw_b64 = b64
        if not raw_b64 and saved_images and name in saved_images:
            try:
                raw_b64 = base64.b64encode(Path(saved_images[name]).read_bytes()).decode("ascii")
            except Exception:
                continue
        if not raw_b64:
            continue
        try:
            raw = base64.b64decode(raw_b64)
        except Exception:
            continue
        if _is_icon_image(raw):
            continue
        mode = (params.get("preprocess") or params.get("image_preprocess") or "auto")
        raw = preprocess_image(raw, mode=mode)
        raw_b64 = base64.b64encode(raw).decode("ascii")
        meta = (doc.metadata or {}).get("image_source_type") or ""
        ocr_text = _run_ocr_caption(
            raw_b64,
            pipeline=pipeline,
            params=params,
            scanned=(meta == "scanned_pdf" or "page_" in name),
        )
        if ocr_text:
            texts.append(f"\n\n<!-- image:{name} -->\n{ocr_text}")
    if texts:
        doc.content = (doc.content or "") + "".join(texts)
    return doc


def preprocess_image(raw: bytes, mode: str = "auto") -> bytes:
    """优先走上游 image_preprocess（矫直/裁页）；失败再退 PIL 简单裁边。"""
    if mode in ("", "off"):
        return raw
    # 上游 OpenCV 矫直（需要依赖可用）
    if mode in ("auto", "always", "unwarp"):
        try:
            import cv2
            import numpy as np
            from weknora.docreader.parser.image_preprocess import preprocess as upstream_preprocess

            arr = np.frombuffer(raw, dtype=np.uint8)
            bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
            if bgr is not None:
                out = upstream_preprocess(bgr)
                if out.get("status") == "ok" and out.get("rect") is not None:
                    ok, buf = cv2.imencode(".png", out["rect"])
                    if ok:
                        return buf.tobytes()
        except Exception:
            pass
    try:
        from PIL import Image, ImageOps

        img = Image.open(io.BytesIO(raw))
        img = ImageOps.exif_transpose(img)
        if mode in ("auto", "always"):
            gray = img.convert("L")
            diff = ImageOps.autocontrast(gray)
            bbox = ImageOps.invert(diff).getbbox()
            if bbox:
                img = img.crop(bbox)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()
    except Exception:
        return raw


def _is_icon_image(data: bytes) -> bool:
    if len(data) < _MIN_IMAGE_BYTES:
        return True
    try:
        from PIL import Image

        img = Image.open(io.BytesIO(data))
        w, h = img.size
        if w < _MIN_IMAGE_DIM and h < _MIN_IMAGE_DIM:
            return True
    except Exception:
        return len(data) < _MIN_IMAGE_BYTES
    return False


def _run_ocr_caption(
    b64: str,
    *,
    pipeline: str,
    params: dict,
    scanned: bool,
) -> str:
    enable_caption = params.get("enable_caption", True)
    enable_ocr = params.get("enable_ocr", True)
    if pipeline == "smartocr":
        attrs = {"text_dense": scanned, "is_chart": False}
        enable_ocr = bool(attrs["text_dense"] or params.get("force_ocr"))
    from weknora.docparser.ocr_backends import ocr_image_b64, caption_image_b64

    parts = []
    if enable_caption:
        cap = caption_image_b64(b64, prompt=params.get("caption_prompt") or "")
        if cap:
            parts.append(cap)
    if enable_ocr:
        prompt = params.get("ocr_prompt") if scanned else None
        text = ocr_image_b64(
            b64,
            prompt=prompt or "",
            prefer_cloud=bool(params.get("prefer_cloud")),
        )
        if text:
            parts.append(text)
    return "\n".join(parts)


_IMG_SRC = re.compile(r"""<img[^>]+src=["']([^"']+)["']""", re.I)
_MD_IMG = re.compile(r"""!\[[^\]]*\]\(([^)]+)\)""")


def _resolve_remote_images(doc: Document) -> Document:
    """兜底：走 ImageResolver（Markdown + HTML，带 SSRF）。"""
    from weknora.docparser.image_resolver import ImageResolver

    images = dict(doc.images or {})

    def _save(data: bytes, filename: str) -> str:
        # 管线内尚未绑定知识库路径时，用内存引用名；字节进 images
        name = f"images/{filename}"
        images[name] = base64.b64encode(data).decode("ascii")
        return name

    resolver = ImageResolver(save_bytes=_save)
    md, _stored = resolver.resolve_remote_images(doc.content or "")
    # 相对路径：有 source_url 时再拼一次
    base_url = (doc.metadata or {}).get("source_url") or ""
    if base_url:
        import urllib.request

        content = md
        candidates: list[str] = []
        for m in _IMG_SRC.finditer(content):
            candidates.append(m.group(1))
        for m in _MD_IMG.finditer(content):
            candidates.append(m.group(1).strip())
        for url in candidates:
            if url.startswith(("http://", "https://", "data:", "#", "images/")):
                continue
            if "://" in url:
                continue
            abs_url = urljoin(base_url, url)
            safe, _ = is_ssrf_safe_url(abs_url)
            if not safe:
                continue
            try:
                req = urllib.request.Request(abs_url, method="GET")
                with urllib.request.urlopen(req, timeout=15) as resp:
                    data = resp.read(_MAX_REMOTE_IMAGE + 1)
                if len(data) > _MAX_REMOTE_IMAGE or _is_icon_image(data):
                    continue
                name = f"images/remote_rel{_ext_from_url(abs_url)}"
                images[name] = base64.b64encode(data).decode("ascii")
                content = content.replace(url, name)
            except Exception:
                continue
        md = content
    doc.images = images
    doc.content = md
    return doc


def _ext_from_url(url: str) -> str:
    path = urlparse(url).path
    suf = Path(path).suffix.lower()
    if suf in (".jpg", ".jpeg", ".png", ".gif", ".bmp", ".tiff", ".webp"):
        return suf
    return ".bin"
