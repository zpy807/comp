"""对照 models/imageprep：把检索图压成视觉模型可用的 data URI。"""

from __future__ import annotations

import base64
from dataclasses import dataclass


@dataclass
class Limits:
    max_bytes: int = 5_000_000
    mime_types: tuple[str, ...] = ("image/png", "image/jpeg", "image/webp", "image/gif")


VISION_IMAGE_LIMITS = Limits()


@dataclass
class PreparedImage:
    data: bytes
    mime_type: str

    def DataURI(self) -> str:
        b64 = base64.b64encode(self.data).decode("ascii")
        return f"data:{self.mime_type};base64,{b64}"


def _sniff_mime(data: bytes) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    return ""


def Prepare(data: bytes, limits: Limits | None = None) -> PreparedImage:
    """对照 imageprep.Prepare：校验体积与 MIME（本仓不做重编码）。"""
    lim = limits or VISION_IMAGE_LIMITS
    raw = data or b""
    if not raw:
        raise ValueError("empty image")
    if len(raw) > int(lim.max_bytes):
        raise ValueError(f"image larger than {lim.max_bytes} bytes")
    mime = _sniff_mime(raw)
    if not mime or mime not in lim.mime_types:
        raise ValueError(f"unsupported image type: {mime or 'unknown'}")
    return PreparedImage(data=raw, mime_type=mime)
