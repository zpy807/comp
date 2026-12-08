"""Markdown/HTML 图片解析入库（对齐 Go image_resolver.go 的主路径）。

覆盖：data URI / HTML data URI / 远程 http(s)（含 HTML <img>）+ SSRF；
相对路径引用配合 ImageRefs 字节落盘。完整 inline base64 歧义边界与 SVG 校验
与上游同策略，但进程内以 dict 形态返回。
"""

from __future__ import annotations

import base64
import html as html_lib
import io
import logging
import os
import re
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from ragbase.docreader.utils.ssrf import is_ssrf_safe_url
from ragbase.docparser.image_resolver_bounds import (
    ErrAmbiguousInlineImage,
    has_inline_image_continuation,
    is_complete_inline_image,
    is_icon_image as _is_icon_image_bounds,
    oversized_inline_payload,
    sniff_image_mime as _sniff_image_mime_bounds,
    sniff_inline_image_mime,
    validate_inline_image_data,
    wrapped_base64_payload_end,
)

logger = logging.getLogger(__name__)

MIN_IMAGE_DIMENSION = 64
MIN_IMAGE_BYTES = 512
MAX_REMOTE_IMAGE_SIZE = 10 * 1024 * 1024
MAX_REMOTE_IMAGES = 30
MAX_INLINE_IMAGES_PER_DOCUMENT = 1000
MAX_INLINE_BYTES_PER_DOCUMENT = 100 * 1024 * 1024
MAX_INLINE_IMAGES_FOR_MULTIMODAL = 30
INLINE_IMAGE_OMITTED = "[image omitted]"
REMOTE_IMAGE_FETCH_TIMEOUT = 15
INLINE_IMAGE_ROLLBACK_TIMEOUT_SEC = 5

_RE_LINKED_IMAGE = re.compile(
    r"\[!\[([^\]]*)\]\(([^()\s]*(?:\([^)]*\)[^()\s]*)*)\)\]"
    r"\([^()\s]*(?:\([^)]*\)[^()\s]*)*\)"
)
_IMG_MARKDOWN = re.compile(r"!\[(.*?)\]\(([^()\s]*(?:\([^)]*\)[^()\s]*)*)\)")
_IMG_HTML_SRC = re.compile(
    r"""(?is)<img\b[^>]*?\bsrc\s*=\s*(["'])(.*?)\1""",
)
_IMG_HTML_DATA_URI = re.compile(
    r"""(?i)<img\s[^>]*?src\s*=\s*["'](data:image/[^;<>]+;base64,[^"'<>]+)["'][^>]*?/?\s*>""",
)
_BARE_DATA_URI = re.compile(
    r"""(?i)data:image/([^;\s"'<>)]*);base64,[ \t\r\n]*([A-Za-z0-9+/_=\- \t\r\n]{1,})""",
)
_BARE_BASE64_PREFIX = re.compile(r"(?i)(?<!;)base64,([A-Za-z0-9+/_=\-]{64,})")
_UNRESOLVED_DATA_URI = re.compile(r"""(?i)data:image/[^;\s"'<>)]*;base64,\s*[^\s"'<>)]{1,}""")
_UNRESOLVED_BARE = re.compile(r"(?i)base64,([A-Za-z0-9+/_=\-]{64,})")
_CODE_FENCE = re.compile(r"```.*?```|`[^`\n]+`", re.S)


@dataclass
class StoredImage:
    original_ref: str
    serving_url: str
    mime_type: str = ""
    inline: bool = False
    newly_stored: bool = False
    skip_multimodal: bool = False
    source_locators: list[dict] = field(default_factory=list)
    data: bytes | None = None


@dataclass
class _InlineQuota:
    count: int = 0
    bytes: int = 0

    def permits(self, size: int) -> bool:
        if self.count >= MAX_INLINE_IMAGES_PER_DOCUMENT:
            return False
        if size > MAX_INLINE_BYTES_PER_DOCUMENT - self.bytes:
            return False
        self.count += 1
        self.bytes += size
        return True


class ImageResolver:
    def __init__(
        self,
        save_bytes: Callable[[bytes, str], str] | None = None,
        delete_bytes: Callable[[str], None] | None = None,
    ):
        """save_bytes(data, filename) -> serving_url；delete_bytes(url) 用于失败回滚。"""
        self.save_bytes = save_bytes
        self.delete_bytes = delete_bytes

    def resolve_and_store(
        self,
        markdown: str,
        *,
        image_refs: dict[str, bytes] | None = None,
        image_b64: dict[str, str] | None = None,
    ) -> tuple[str, list[StoredImage]]:
        """对齐 Go ResolveAndStore：失败时回滚本轮新建的内联图。"""
        quota = _InlineQuota()
        images: list[StoredImage] = []
        rollback: list[StoredImage] = []
        try:
            markdown = unwrap_linked_images(markdown)
            markdown, imgs = self.resolve_data_uri_images(markdown, quota)
            images.extend(imgs)
            rollback.extend(x for x in imgs if x.newly_stored and x.inline)

            markdown, imgs = self.resolve_html_data_uri_images(markdown, quota)
            images.extend(imgs)
            rollback.extend(x for x in imgs if x.newly_stored and x.inline)

            # 对齐 Go：Markdown/HTML 之后再扫裸 data URI / base64
            markdown, imgs = self.resolve_bare_base64_content(markdown, quota)
            images.extend(imgs)
            rollback.extend(x for x in imgs if x.newly_stored and x.inline)

            ref_map: dict[str, bytes] = {}
            for k, v in (image_refs or {}).items():
                if v:
                    ref_map[k] = v
            for k, b64 in (image_b64 or {}).items():
                if not b64 or k in ref_map:
                    continue
                try:
                    raw = b64
                    if "," in raw and raw.lower().startswith("data:"):
                        raw = raw.split(",", 1)[1]
                    ref_map[k] = base64.b64decode(raw)
                except Exception:
                    continue

            if ref_map:
                markdown, imgs = self._resolve_markdown_refs(markdown, ref_map)
                images.extend(imgs)
                rollback.extend(x for x in imgs if x.newly_stored)
                markdown, imgs = self.resolve_relative_html_images(markdown, ref_map)
                images.extend(imgs)
                rollback.extend(x for x in imgs if x.newly_stored)

            return markdown, sort_images_by_position(markdown, images)
        except Exception:
            self._rollback(rollback)
            raise

    def _rollback(self, images: list[StoredImage]) -> None:
        if not self.delete_bytes:
            return
        for img in images:
            if not (img.newly_stored and img.serving_url):
                continue
            try:
                self.delete_bytes(img.serving_url)
            except Exception as exc:
                logger.warning("failed to rollback inline image %s: %s", img.serving_url, exc)

    def resolve_remote_images(self, markdown: str) -> tuple[str, list[StoredImage]]:
        markdown = unwrap_linked_images(markdown)
        markdown, md_imgs = self._resolve_remote_pass(
            markdown, _IMG_MARKDOWN, url_group=2, syntax="markdown", src_of=lambda s: s
        )
        markdown, html_imgs = self._resolve_remote_pass(
            markdown, _IMG_HTML_SRC, url_group=2, syntax="html", src_of=html_attr_src
        )
        return markdown, md_imgs + html_imgs

    def resolve_data_uri_images(
        self, markdown: str, quota: _InlineQuota | None = None
    ) -> tuple[str, list[StoredImage]]:
        quota = quota or _InlineQuota()
        images: list[StoredImage] = []
        edits: list[tuple[int, int, str]] = []
        for m in _IMG_MARKDOWN.finditer(markdown):
            target = m.group(2)
            if not target.lower().startswith("data:image/") or "base64," not in target.lower():
                continue
            if "\n" in target or "\r" in target:
                continue
            mime, payload, ok = parse_image_data_uri(target)
            if not ok:
                edits.append((m.start(), m.end(), INLINE_IMAGE_OMITTED))
                continue
            payload = clean_base64_payload(payload)
            if oversized_inline_payload(payload):
                edits.append((m.start(), m.end(), INLINE_IMAGE_OMITTED))
                continue
            data = decode_base64_flexible(payload)
            if data is None or len(data) > MAX_REMOTE_IMAGE_SIZE:
                edits.append((m.start(), m.end(), INLINE_IMAGE_OMITTED))
                continue
            if is_icon_image(data):
                edits.append((m.start(), m.end(), ""))
                continue
            _, supported = validate_inline_image_data(data)
            if not supported and not is_complete_inline_image(data, mime):
                edits.append((m.start(), m.end(), INLINE_IMAGE_OMITTED))
                continue
            if not quota.permits(len(data)):
                edits.append((m.start(), m.end(), INLINE_IMAGE_OMITTED))
                continue
            url = self._store(data, mime)
            images.append(
                StoredImage(
                    original_ref=target,
                    serving_url=url,
                    mime_type=mime,
                    inline=True,
                    newly_stored=True,
                    data=data,
                )
            )
            edits.append((m.start(2), m.end(2), url))
        apply_multimodal_budget(images)
        return _apply_rewrites(markdown, edits), images

    def resolve_html_data_uri_images(
        self, markdown: str, quota: _InlineQuota | None = None
    ) -> tuple[str, list[StoredImage]]:
        quota = quota or _InlineQuota()
        images: list[StoredImage] = []
        edits: list[tuple[int, int, str]] = []
        for m in _IMG_HTML_DATA_URI.finditer(markdown):
            data_uri = m.group(1)
            mime, payload, ok = parse_image_data_uri(data_uri)
            if not ok:
                edits.append((m.start(), m.end(), INLINE_IMAGE_OMITTED))
                continue
            payload = clean_base64_payload(payload)
            if oversized_inline_payload(payload):
                edits.append((m.start(), m.end(), INLINE_IMAGE_OMITTED))
                continue
            data = decode_base64_flexible(payload)
            if data is None or len(data) > MAX_REMOTE_IMAGE_SIZE:
                edits.append((m.start(), m.end(), INLINE_IMAGE_OMITTED))
                continue
            if is_icon_image(data):
                edits.append((m.start(), m.end(), ""))
                continue
            _, supported = validate_inline_image_data(data)
            if not supported:
                edits.append((m.start(), m.end(), INLINE_IMAGE_OMITTED))
                continue
            if not quota.permits(len(data)):
                edits.append((m.start(), m.end(), INLINE_IMAGE_OMITTED))
                continue
            url = self._store(data, mime)
            images.append(
                StoredImage(
                    original_ref="html-img-data-uri",
                    serving_url=url,
                    mime_type=mime,
                    inline=True,
                    newly_stored=True,
                    data=data,
                )
            )
            edits.append((m.start(), m.end(), f"![image]({url})"))
        apply_multimodal_budget(images)
        return _apply_rewrites(markdown, edits), images

    def resolve_bare_base64_content(
        self, markdown: str, quota: _InlineQuota | None = None
    ) -> tuple[str, list[StoredImage]]:
        """对齐 Go ResolveBareBase64Content：扫剩余裸 data URI / base64, 前缀。"""
        quota = quota or _InlineQuota()
        code_ranges = markdown_code_literal_ranges(markdown)
        markdown, imgs1 = self._resolve_bare_data_uris(markdown, quota, code_ranges)
        markdown, imgs2 = self._resolve_bare_base64_prefix(markdown, quota, code_ranges)
        images = imgs1 + imgs2
        apply_multimodal_budget(images)
        return markdown, images

    def _resolve_bare_data_uris(
        self,
        markdown: str,
        quota: _InlineQuota,
        code_ranges: list[tuple[int, int]],
    ) -> tuple[str, list[StoredImage]]:
        images: list[StoredImage] = []
        edits: list[tuple[int, int, str]] = []
        for m in _BARE_DATA_URI.finditer(markdown):
            if in_code_literal(code_ranges, m.start()):
                continue
            prev = markdown[m.start() - 1] if m.start() > 0 else ""
            inside_wrapper = prev in ('"', "'", "(") or (
                prev == "<" and m.start() >= 2 and markdown[m.start() - 2] == "("
            )
            mime = "image/" + (m.group(1) or "png").lower()
            payload_start = m.start(2)
            payload_end = m.end(2)
            # 多行 base64：扩展到完整边界
            if looks_like_image_base64(markdown[payload_start:payload_end]) or ext_from_mime(mime):
                payload_end, complete, supported = wrapped_base64_payload_end(
                    markdown, payload_start, payload_end
                )
                if not complete:
                    if has_inline_image_continuation(markdown, payload_end):
                        raise ErrAmbiguousInlineImage()
                    edits.append((m.start(), payload_end, INLINE_IMAGE_OMITTED))
                    continue
                if not supported:
                    edits.append((m.start(), payload_end, INLINE_IMAGE_OMITTED))
                    continue
            payload = clean_base64_payload(markdown[payload_start:payload_end])
            if not payload:
                edits.append((m.start(), payload_end, INLINE_IMAGE_OMITTED))
                continue
            if oversized_inline_payload(payload):
                edits.append((m.start(), payload_end, INLINE_IMAGE_OMITTED))
                continue
            data = decode_base64_flexible(payload)
            if data is None:
                if len(payload) >= 64:
                    edits.append((m.start(), payload_end, INLINE_IMAGE_OMITTED))
                continue
            if len(data) > MAX_REMOTE_IMAGE_SIZE:
                edits.append((m.start(), payload_end, INLINE_IMAGE_OMITTED))
                continue
            if (
                not sniff_inline_image_mime(data)
                and mime != "image/svg+xml"
                and len(payload) < 100
            ):
                continue
            if is_icon_image(data):
                edits.append((m.start(), payload_end, ""))
                continue
            if not quota.permits(len(data)):
                edits.append((m.start(), payload_end, INLINE_IMAGE_OMITTED))
                continue
            url = self._store(data, mime)
            images.append(
                StoredImage(
                    original_ref="bare-data-uri",
                    serving_url=url,
                    mime_type=mime,
                    inline=True,
                    newly_stored=True,
                    data=data,
                )
            )
            replacement = url if inside_wrapper else f"![image]({url})"
            edits.append((m.start(), payload_end, replacement))
        return _apply_rewrites(markdown, edits), images

    def _resolve_bare_base64_prefix(
        self,
        markdown: str,
        quota: _InlineQuota,
        code_ranges: list[tuple[int, int]],
    ) -> tuple[str, list[StoredImage]]:
        images: list[StoredImage] = []
        edits: list[tuple[int, int, str]] = []
        for m in _BARE_BASE64_PREFIX.finditer(markdown):
            if in_code_literal(code_ranges, m.start()):
                continue
            payload_start, payload_end = m.start(1), m.end(1)
            payload_end, complete, supported = wrapped_base64_payload_end(
                markdown, payload_start, payload_end
            )
            if not complete and has_inline_image_continuation(markdown, payload_end):
                if looks_like_image_base64(markdown[payload_start:m.end(1)]):
                    raise ErrAmbiguousInlineImage()
            payload = clean_base64_payload(markdown[payload_start:payload_end])
            if not payload or oversized_inline_payload(payload):
                if payload:
                    edits.append((m.start(), payload_end, INLINE_IMAGE_OMITTED))
                continue
            data = decode_base64_flexible(payload)
            if data is None or len(data) > MAX_REMOTE_IMAGE_SIZE:
                edits.append((m.start(), payload_end, INLINE_IMAGE_OMITTED))
                continue
            mime = sniff_inline_image_mime(data)
            if not mime:
                continue
            if not supported:
                edits.append((m.start(), payload_end, INLINE_IMAGE_OMITTED))
                continue
            if is_icon_image(data):
                edits.append((m.start(), payload_end, ""))
                continue
            if not quota.permits(len(data)):
                edits.append((m.start(), payload_end, INLINE_IMAGE_OMITTED))
                continue
            url = self._store(data, mime)
            images.append(
                StoredImage(
                    original_ref="bare-base64",
                    serving_url=url,
                    mime_type=mime,
                    inline=True,
                    newly_stored=True,
                    data=data,
                )
            )
            edits.append((m.start(), payload_end, f"![image]({url})"))
        return _apply_rewrites(markdown, edits), images

    def resolve_relative_html_images(
        self, markdown: str, ref_map: dict[str, bytes]
    ) -> tuple[str, list[StoredImage]]:
        images: list[StoredImage] = []
        matches = list(_IMG_HTML_SRC.finditer(markdown))
        for m in reversed(matches):
            src = (m.group(2) or "").strip()
            if not src or src.startswith(("http://", "https://", "data:image/")):
                continue
            if is_provider_scheme(src):
                continue
            stored = self._save_ref(src, ref_map)
            if not stored:
                continue
            images.append(stored)
            markdown = markdown[: m.start(2)] + stored.serving_url + markdown[m.end(2) :]
        return markdown, images

    def _resolve_markdown_refs(
        self, markdown: str, ref_map: dict[str, bytes]
    ) -> tuple[str, list[StoredImage]]:
        images: list[StoredImage] = []
        matches = list(_IMG_MARKDOWN.finditer(markdown))
        for m in reversed(matches):
            ref = m.group(2)
            if ref.startswith(("http://", "https://")) or is_provider_scheme(ref):
                continue
            if ref.lower().startswith("data:image/"):
                continue
            stored = self._save_ref(ref, ref_map)
            if not stored:
                continue
            images.append(stored)
            markdown = markdown[: m.start(2)] + stored.serving_url + markdown[m.end(2) :]
        return markdown, images

    def _resolve_remote_pass(
        self,
        markdown: str,
        pattern: re.Pattern,
        *,
        url_group: int,
        syntax: str,
        src_of: Callable[[str], str],
    ) -> tuple[str, list[StoredImage]]:
        matches = list(pattern.finditer(markdown))
        if not matches:
            return markdown, []
        images: list[StoredImage] = []
        resolved = 0
        icon_skips = 0
        over_budget = 0
        for m in reversed(matches):
            raw = m.group(url_group)
            img_url = src_of(raw)
            if not is_remote_http_url(img_url):
                continue
            if resolved >= MAX_REMOTE_IMAGES:
                over_budget += 1
                continue
            try:
                res = fetch_and_store_remote_image(img_url, self._store)
            except _IconSkip:
                icon_skips += 1
                continue
            except Exception as exc:
                logger.warning("skipped %s remote image %s: %s", syntax, img_url, exc)
                continue
            resolved += 1
            serving = res.serving_url or img_url
            images.append(
                StoredImage(
                    original_ref=img_url,
                    serving_url=serving,
                    mime_type=res.mime_type,
                    data=res.data,
                )
            )
            markdown = markdown[: m.start(url_group)] + serving + markdown[m.end(url_group) :]
        if icon_skips:
            logger.info("skipped %d %s remote image(s) as icons", icon_skips, syntax)
        if over_budget:
            logger.warning(
                "remote image limit of %d reached for %s images; %d left unresolved",
                MAX_REMOTE_IMAGES,
                syntax,
                over_budget,
            )
        return markdown, images

    def _save_ref(self, ref_path: str, ref_map: dict[str, bytes]) -> StoredImage | None:
        data = ref_map.get(ref_path)
        if not data:
            # 尝试 basename
            base = ref_path.replace("\\", "/").split("/")[-1]
            for k, v in ref_map.items():
                if k.replace("\\", "/").endswith(base):
                    data = v
                    break
        if not data:
            return None
        if is_icon_image(data):
            return None
        mime = sniff_image_mime(data) or "image/png"
        url = self._store(data, mime)
        return StoredImage(
            original_ref=ref_path,
            serving_url=url,
            mime_type=mime,
            newly_stored=True,
            data=data,
        )

    def _store(self, data: bytes, mime: str) -> str:
        ext = ext_from_mime(mime) or ".png"
        name = f"{uuid.uuid4().hex}{ext}"
        if self.save_bytes:
            return self.save_bytes(data, name)
        return f"memory://{name}"


@dataclass
class _RemoteResult:
    serving_url: str = ""
    mime_type: str = ""
    keep_original_url: bool = False
    data: bytes | None = None


class _IconSkip(Exception):
    pass


def fetch_and_store_remote_image(
    img_url: str, store: Callable[[bytes, str], str]
) -> _RemoteResult:
    whitelisted = is_whitelisted_image_host(img_url)
    if not whitelisted:
        safe, reason = is_ssrf_safe_url(img_url)
        if not safe:
            raise RuntimeError(f"blocked by SSRF policy: {reason}")
    data, mime = download_image(img_url)
    if is_icon_image(data):
        raise _IconSkip()
    if whitelisted:
        return _RemoteResult(mime_type=mime, keep_original_url=True, data=data)
    ext = ext_from_mime(mime) or ext_from_url_path(img_url) or ".png"
    url = store(data, mime or "image/png")
    if not url.endswith(ext) and "://" in url:
        pass
    return _RemoteResult(serving_url=url, mime_type=mime, data=data)


def download_image(remote_url: str) -> tuple[bytes, str]:
    req = Request(remote_url, method="GET", headers={"User-Agent": "Mozilla/5.0 (compatible; Ragbase/1.0)"})
    with urlopen(req, timeout=REMOTE_IMAGE_FETCH_TIMEOUT) as resp:
        if getattr(resp, "status", 200) not in (200, None):
            raise RuntimeError(f"unexpected status {resp.status}")
        ct = (resp.headers.get("Content-Type") or "").split(";")[0].strip()
        mime = ct or "application/octet-stream"
        if not mime.startswith("image/") and mime != "application/octet-stream":
            raise RuntimeError(f"non-image content type: {mime}")
        body = resp.read(MAX_REMOTE_IMAGE_SIZE + 1)
    if len(body) > MAX_REMOTE_IMAGE_SIZE:
        raise RuntimeError(f"image exceeds {MAX_REMOTE_IMAGE_SIZE} bytes limit")
    if mime == "application/octet-stream":
        sniffed = sniff_image_mime(body)
        if not sniffed:
            raise RuntimeError("downloaded data is not an image")
        mime = sniffed
    return body, mime


def unwrap_linked_images(markdown: str) -> str:
    edits: list[tuple[int, int, str]] = []
    for m in _RE_LINKED_IMAGE.finditer(markdown):
        # [![alt](url)](link) → ![alt](url)
        inner = f"![{m.group(1)}]({m.group(2)})"
        edits.append((m.start(), m.end(), inner))
    return _apply_rewrites(markdown, edits)


def sort_images_by_position(markdown: str, images: list[StoredImage]) -> list[StoredImage]:
    def pos(img: StoredImage) -> int:
        if img.serving_url:
            i = markdown.find(img.serving_url)
            if i >= 0:
                return i
        return len(markdown)

    return sorted(images, key=pos)


def apply_multimodal_budget(images: list[StoredImage]) -> None:
    for i, img in enumerate(images):
        img.skip_multimodal = i >= MAX_INLINE_IMAGES_FOR_MULTIMODAL


def is_icon_image(data: bytes) -> bool:
    return _is_icon_image_bounds(data)


def is_whitelisted_image_host(raw_url: str) -> bool:
    whitelist = (os.environ.get("IMAGE_HOST_KEEP_URL") or "").strip()
    if not whitelist:
        return False
    try:
        u = urlparse(raw_url)
    except Exception:
        return False
    host = (u.netloc or "").lower()
    hostname = (u.hostname or "").lower()
    for h in whitelist.split(","):
        h = h.strip().lower()
        if h and (host == h or hostname == h):
            return True
    return False


def is_remote_http_url(raw: str) -> bool:
    return raw.startswith("http://") or raw.startswith("https://")


def is_provider_scheme(p: str) -> bool:
    return any(
        p.startswith(prefix)
        for prefix in ("local://", "minio://", "cos://", "tos://", "s3://", "obs://", "memory://")
    )


def html_attr_src(raw: str) -> str:
    src = html_lib.unescape((raw or "").strip()).strip()
    i = src.find("://")
    if i > 0:
        src = src[:i].lower() + src[i:]
    return src


def parse_image_data_uri(data_uri: str) -> tuple[str, str, bool]:
    lower = data_uri.lower()
    sep = ";base64,"
    idx = lower.find(sep)
    if idx < 0:
        return "", "", False
    meta = data_uri[:idx].strip()
    prefix = "data:image/"
    if len(meta) < len(prefix) or not meta.lower().startswith(prefix):
        return "", "", False
    sub = meta[len(prefix) :].strip()
    mime = "image/" + sub.lower()
    payload = data_uri[idx + len(sep) :].strip()
    if not payload:
        return "", "", False
    return mime, payload, True


def clean_base64_payload(payload: str) -> str:
    return (
        payload.replace("\n", "")
        .replace("\r", "")
        .replace("\t", "")
        .replace(" ", "")
    )


def decode_base64_flexible(payload: str) -> bytes | None:
    for decoder in (
        base64.b64decode,
        lambda s: base64.b64decode(s + "==="),
        base64.urlsafe_b64decode,
        lambda s: base64.urlsafe_b64decode(s + "==="),
    ):
        try:
            return decoder(payload)
        except Exception:
            continue
    return None


def sniff_image_mime(data: bytes) -> str:
    return _sniff_image_mime_bounds(data)


def ext_from_mime(mime: str) -> str:
    return {
        "image/png": ".png",
        "image/jpeg": ".jpg",
        "image/gif": ".gif",
        "image/webp": ".webp",
        "image/bmp": ".bmp",
        "image/svg+xml": ".svg",
    }.get(mime or "", "")


def ext_from_url_path(raw_url: str) -> str:
    path = urlparse(raw_url).path
    ext = ("." + path.rsplit(".", 1)[-1].lower()) if "." in path else ""
    if ext in (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".svg"):
        return ext
    return ""


def HasUnresolvedInlineImagePayload(markdown: str) -> bool:
    """对齐 Go：分块前仍残留可识别的内联图片 payload 则失败。"""
    if "base64," not in markdown.lower():
        return False
    cleaned = without_markdown_code_literals(markdown)
    for match in _UNRESOLVED_DATA_URI.findall(cleaned):
        idx = match.lower().find("base64,")
        if idx >= 0 and looks_like_image_base64(match[idx + 7 :].strip()):
            return True
    for payload in _UNRESOLVED_BARE.findall(cleaned):
        if looks_like_image_base64(payload):
            return True
    return False


def without_markdown_code_literals(markdown: str) -> str:
    ranges = markdown_code_literal_ranges(markdown)
    if not ranges:
        return markdown
    out: list[str] = []
    cursor = 0
    for a, b in ranges:
        out.append(markdown[cursor:a])
        out.append(" " * (b - a))
        cursor = b
    out.append(markdown[cursor:])
    return "".join(out)


def looks_like_image_base64(payload: str) -> bool:
    raw = clean_base64_payload(payload or "")
    if not raw:
        return False
    header = decode_base64_flexible(raw[: min(len(raw), 64)])
    if header and sniff_image_mime(header):
        return True
    limit = (MAX_REMOTE_IMAGE_SIZE // 3) * 4
    data = decode_base64_flexible(raw[: min(len(raw), limit)])
    if data is None:
        return False
    if sniff_inline_image_mime(data):
        return True
    trimmed = data.lstrip()
    return trimmed.startswith(b"<svg ") or trimmed.startswith(b"<svg>")


_HTML_CODE = re.compile(r"(?is)<code\b[^>]*>.*?</code>")
_INDENTED_CODE = re.compile(r"(?m)^( {4,}|\t).*(?:\n(?: {4,}|\t).*)*")


def markdown_code_literal_ranges(markdown: str) -> list[tuple[int, int]]:
    """对齐 Go：围栏 + HTML <code> + 缩进代码 + 行内 `code`。"""
    text = markdown or ""
    ranges: list[tuple[int, int]] = []
    # 围栏
    ranges.extend(_fenced_code_ranges(text))
    for m in _HTML_CODE.finditer(text):
        ranges.append((m.start(), m.end()))
    ranges = _merge_ranges(ranges)
    for m in _INDENTED_CODE.finditer(text):
        if not in_code_literal(ranges, m.start()):
            ranges.append((m.start(), m.end()))
    ranges = _merge_ranges(ranges)
    # 行内 code
    i = 0
    inline: list[tuple[int, int]] = []
    while i < len(text):
        end_at = _range_end_at(ranges, i)
        if end_at is not None:
            i = end_at
            continue
        if text[i] != "`":
            i += 1
            continue
        run = 1
        while i + run < len(text) and text[i + run] == "`":
            run += 1
        close = _find_inline_close(text, ranges, i + run, run)
        if close < 0:
            i += run
            continue
        inline.append((i, close + run))
        i = close + run
    return _merge_ranges(ranges + inline)


def _fenced_code_ranges(markdown: str) -> list[tuple[int, int]]:
    ranges: list[tuple[int, int]] = []
    fence = ""
    fence_len = 0
    fence_start = 0
    line_start = 0
    while line_start <= len(markdown):
        nl = markdown.find("\n", line_start)
        line_end = len(markdown) if nl < 0 else nl
        line = markdown[line_start:line_end]
        trimmed = line.lstrip(" \t")
        marker, length = _code_fence(trimmed)
        if not fence:
            if length >= 3:
                fence, fence_len, fence_start = marker, length, line_start
        elif marker == fence and length >= fence_len and not trimmed[length:].strip():
            end = line_end + (0 if nl < 0 else 1)
            ranges.append((fence_start, end))
            fence, fence_len = "", 0
        if nl < 0:
            break
        line_start = nl + 1
    if fence:
        ranges.append((fence_start, len(markdown)))
    return ranges


def _code_fence(line: str) -> tuple[str, int]:
    if not line or line[0] not in "`~":
        return "", 0
    marker = line[0]
    n = 0
    while n < len(line) and line[n] == marker:
        n += 1
    return (marker, n) if n >= 3 else ("", 0)


def _merge_ranges(ranges: list[tuple[int, int]]) -> list[tuple[int, int]]:
    if not ranges:
        return []
    ranges = sorted(ranges)
    out = [ranges[0]]
    for a, b in ranges[1:]:
        la, lb = out[-1]
        if a <= lb:
            out[-1] = (la, max(lb, b))
        else:
            out.append((a, b))
    return out


def _range_end_at(ranges: list[tuple[int, int]], pos: int) -> int | None:
    for a, b in ranges:
        if a <= pos < b:
            return b
    return None


def _find_inline_close(
    markdown: str, ranges: list[tuple[int, int]], start: int, run_length: int
) -> int:
    i = start
    while i < len(markdown):
        end_at = _range_end_at(ranges, i)
        if end_at is not None:
            if markdown[i : i + 5].lower().startswith("<code"):
                i = end_at
                continue
            return -1
        if markdown[i] == "\n":
            nxt = i + 1
            while nxt < len(markdown) and markdown[nxt] in " \t\r":
                nxt += 1
            if nxt < len(markdown) and markdown[nxt] == "\n":
                return -1
        if markdown[i] != "`":
            i += 1
            continue
        end = i
        while end < len(markdown) and markdown[end] == "`":
            end += 1
        if end - i == run_length:
            return i
        i = end
    return -1


def in_code_literal(ranges: list[tuple[int, int]], pos: int) -> bool:
    return _range_end_at(ranges, pos) is not None


def _apply_rewrites(markdown: str, edits: list[tuple[int, int, str]]) -> str:
    if not edits:
        return markdown
    edits = sorted(edits, key=lambda e: e[0])
    out: list[str] = []
    cursor = 0
    for start, end, value in edits:
        if start < cursor:
            continue
        out.append(markdown[cursor:start])
        out.append(value)
        cursor = end
    out.append(markdown[cursor:])
    return "".join(out)
