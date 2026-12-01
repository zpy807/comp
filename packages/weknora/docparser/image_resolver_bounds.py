"""对齐 Go image_resolver.go：metafile 尺寸、内联完整性、GIF/像素预算、换行 base64。"""

from __future__ import annotations

import re
import struct
import xml.etree.ElementTree as ET
from io import BytesIO

MIN_IMAGE_DIMENSION = 64
MIN_IMAGE_BYTES = 512
MAX_REMOTE_IMAGE_SIZE = 10 * 1024 * 1024
MAX_INLINE_IMAGE_PIXELS = 16 * 1024 * 1024
MAX_INLINE_GIF_PIXELS = 32 * 1024 * 1024
MAX_INLINE_GIF_FRAMES = 256
WRAPPED_BASE64_LINE_LENGTH = 76

_ATX_HEADING = re.compile(r"^#{1,6}(?:\s|$)")


class ErrAmbiguousInlineImage(RuntimeError):
    """无法在不猜测的情况下确定畸形多行内联图结束位置。"""

    def __init__(self) -> None:
        super().__init__(
            "cannot determine the end of a malformed multiline inline image; "
            "repair or remove the image"
        )


def sniff_image_mime(data: bytes) -> str:
    if len(data) < 4:
        return ""
    if data[:4] == b"\x89PNG":
        return "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:3] == b"GIF":
        return "image/gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:2] == b"BM":
        return "image/bmp"
    return ""


def sniff_inline_image_mime(data: bytes) -> str:
    mime = sniff_image_mime(data)
    if mime:
        return mime
    # 跳过声明/注释，找 svg 根
    try:
        text = data.decode("utf-8", errors="ignore")
    except Exception:
        return ""
    stripped = text.lstrip()
    if stripped.startswith("<svg") or stripped.startswith("<?xml"):
        try:
            # 粗检：根元素是否为 svg
            root = ET.fromstring(data)
            tag = root.tag.rsplit("}", 1)[-1].lower()
            if tag == "svg":
                return "image/svg+xml"
        except Exception:
            if "<svg" in stripped[:200].lower():
                return "image/svg+xml"
    return ""


def has_large_metafile_bounds(data: bytes) -> bool:
    """EMF/WMF 头里声明的逻辑尺寸是否达到最小边长（不渲染）。"""
    if len(data) >= 88:
        # EMR_HEADER: type==1, signature at 40 == ' EMF'
        typ, header_size = struct.unpack_from("<II", data, 0)
        if typ == 1 and struct.unpack_from("<I", data, 40)[0] == 0x464D4520:
            if header_size < 88 or header_size > len(data):
                return False
            if struct.unpack_from("<I", data, 48)[0] != len(data):
                return False
            left, top, right, bottom = struct.unpack_from("<iiii", data, 8)
            width = right - left + 1
            height = bottom - top + 1
            return width > 0 and height > 0 and max(width, height) >= MIN_IMAGE_DIMENSION

    if len(data) >= 46:
        # Placeable WMF: key 0x9AC6CDD7, handle type at 24 == 9
        key = struct.unpack_from("<I", data, 0)[0]
        handle_type = struct.unpack_from("<H", data, 24)[0]
        if key == 0x9AC6CDD7 and handle_type == 9:
            wmf_bytes = len(data) - 22
            if wmf_bytes % 2 != 0:
                return False
            if struct.unpack_from("<I", data, 28)[0] != wmf_bytes // 2:
                return False
            checksum = 0
            for i in range(0, 20, 2):
                checksum ^= struct.unpack_from("<H", data, i)[0]
            if checksum != struct.unpack_from("<H", data, 20)[0]:
                return False
            units = struct.unpack_from("<H", data, 14)[0]
            if units == 0:
                return False
            left = struct.unpack_from("<h", data, 6)[0]
            top = struct.unpack_from("<h", data, 8)[0]
            right = struct.unpack_from("<h", data, 10)[0]
            bottom = struct.unpack_from("<h", data, 12)[0]
            width = right - left
            height = bottom - top
            return (
                width > 0
                and height > 0
                and max(width, height) * 96 >= MIN_IMAGE_DIMENSION * units
            )
    return False


def is_icon_image(data: bytes) -> bool:
    try:
        from PIL import Image

        img = Image.open(BytesIO(data))
        w, h = img.size
        if w < MIN_IMAGE_DIMENSION and h < MIN_IMAGE_DIMENSION:
            return True
        return False
    except Exception:
        # 紧凑 metafile 可能字节很少但声明了大尺寸
        return len(data) < MIN_IMAGE_BYTES and not has_large_metafile_bounds(data)


def gif_decode_budget(data: bytes) -> tuple[bool, bool]:
    """返回 (结构合法, 帧/像素预算内)。"""
    if len(data) < 13:
        return False, False
    offset = 13
    if data[10] & 0x80:
        offset += 3 << (1 + (data[10] & 7))
    frames = 0
    pixels = 0

    def skip_blocks() -> bool:
        nonlocal offset
        while offset < len(data):
            size = data[offset]
            offset += 1
            if size == 0:
                return True
            if size > len(data) - offset:
                return False
            offset += size
        return False

    while offset < len(data):
        block = data[offset]
        offset += 1
        if block == 0x3B:
            return frames > 0 and offset == len(data), (
                frames <= MAX_INLINE_GIF_FRAMES and pixels <= MAX_INLINE_GIF_PIXELS
            )
        if block == 0x21:
            if offset >= len(data):
                return False, False
            offset += 1
            if not skip_blocks():
                return False, False
            continue
        if block == 0x2C:
            if len(data) - offset < 9:
                return False, False
            descriptor = data[offset : offset + 9]
            width = struct.unpack_from("<H", descriptor, 4)[0]
            height = struct.unpack_from("<H", descriptor, 6)[0]
            pixels += width * height
            frames += 1
            if width == 0 or height == 0:
                return False, False
            offset += 9
            if descriptor[8] & 0x80:
                offset += 3 << (1 + (descriptor[8] & 7))
            if offset >= len(data):
                return False, False
            offset += 1  # LZW min code size
            if not skip_blocks():
                return False, False
            continue
        return False, False
    return False, False


def validate_inline_image_data(data: bytes) -> tuple[bool, bool]:
    """返回 (容器边界完整, 允许入库)。超预算但完整 → (True, False)。"""
    mime = sniff_image_mime(data)
    complete = False
    if mime == "image/png":
        complete = data.endswith(b"\x00\x00\x00\x00IEND\xaeB`\x82")
    elif mime == "image/jpeg":
        complete = data.endswith(b"\xff\xd9")
    elif mime == "image/gif":
        complete = bool(data) and data[-1:] == b";"
    elif mime == "image/webp":
        complete = len(data) >= 12 and struct.unpack_from("<I", data, 4)[0] + 8 == len(data)
    elif mime == "image/bmp":
        complete = len(data) >= 6 and struct.unpack_from("<I", data, 2)[0] == len(data)

    if mime:
        if not complete:
            return False, False
        try:
            from PIL import Image

            with Image.open(BytesIO(data)) as img:
                w, h = img.size
            if w <= 0 or h <= 0:
                return False, False
            within = w <= MAX_INLINE_IMAGE_PIXELS // h
            if mime == "image/gif":
                valid, frames_ok = gif_decode_budget(data)
                if not valid:
                    return False, False
                within = within and frames_ok
            if not within:
                return True, False
            # 再做一次完整解码
            if mime == "image/gif":
                from PIL import ImageSequence

                with Image.open(BytesIO(data)) as img:
                    for _ in ImageSequence.Iterator(img):
                        pass
            else:
                with Image.open(BytesIO(data)) as img:
                    img.load()
            return True, True
        except Exception:
            return False, False

    # SVG：单根 svg
    try:
        root = ET.fromstring(data)
        tag = root.tag.rsplit("}", 1)[-1].lower()
        ok = tag == "svg"
        return ok, ok
    except Exception:
        return False, False


_EXT_FROM_MIME = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/gif": ".gif",
    "image/webp": ".webp",
    "image/bmp": ".bmp",
    "image/svg+xml": ".svg",
}


def is_complete_inline_image(data: bytes, mime_type: str) -> bool:
    if not _EXT_FROM_MIME.get(mime_type or "") and not sniff_inline_image_mime(data):
        return False
    _, supported = validate_inline_image_data(data)
    return supported


def is_strict_base64_line(line: str) -> bool:
    if not line:
        return False
    for c in line:
        o = ord(c)
        if (
            (65 <= o <= 90)
            or (97 <= o <= 122)
            or (48 <= o <= 57)
            or c in "+/_-="
        ):
            continue
        return False
    return True


def oversized_inline_payload(payload: str) -> bool:
    return len(payload) > ((MAX_REMOTE_IMAGE_SIZE + 2) // 3) * 4


def has_inline_image_continuation(markdown: str, end: int) -> bool:
    rest = markdown[end:].lstrip(" \t\r")
    if not rest.startswith("\n"):
        return False
    line, _, _ = rest[1:].partition("\n")
    line = line.strip()
    if not line or _ATX_HEADING.match(line):
        return False
    first = line[0]
    # 非 ASCII 字母开头视为正文；ASCII/损坏前缀仍歧义
    return ord(first) < 128 or not first.isalpha()


def _clean_b64(payload: str) -> str:
    return payload.replace("\n", "").replace("\r", "").replace("\t", "").replace(" ", "")


def _decode_b64(payload: str) -> bytes | None:
    import base64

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


def wrapped_base64_payload_end(
    markdown: str, payload_start: int, payload_end: int
) -> tuple[int, bool, bool]:
    """扩展换行分隔的 base64 片段。返回 (end, complete, supported)。"""
    first_line = markdown[payload_start:payload_end]
    if "\n" in first_line or "\r" in first_line:
        first_line = first_line.splitlines()[0]
        payload_end = payload_start + len(first_line)
    if not is_strict_base64_line(first_line) or oversized_inline_payload(first_line):
        return payload_end, False, False

    data = _decode_b64(_clean_b64(first_line))
    if data is None:
        return payload_end, False, False
    if len(data) > MAX_REMOTE_IMAGE_SIZE:
        return payload_end, False, False

    complete, supported = validate_inline_image_data(data)
    if complete:
        return payload_end, True, supported

    current_end = payload_end
    image_data = bytearray(data)
    while True:
        rest = markdown[current_end:]
        nl = 0
        while nl < len(rest) and rest[nl] in "\r\n":
            nl += 1
        if nl == 0:
            break
        line_start = current_end + nl
        line_end = line_start
        while line_end < len(markdown) and markdown[line_end] not in "\r\n":
            line_end += 1
        line = markdown[line_start:line_end].strip()
        if not line or not is_strict_base64_line(line):
            break
        if oversized_inline_payload(line):
            break
        line_data = _decode_b64(_clean_b64(line))
        if line_data is None:
            break
        if len(line_data) > MAX_REMOTE_IMAGE_SIZE - len(image_data):
            break
        image_data.extend(line_data)
        current_end = line_end
        complete, supported = validate_inline_image_data(bytes(image_data))
        if complete:
            return current_end, True, supported
        if len(line) > WRAPPED_BASE64_LINE_LENGTH * 2:
            break
    return current_end, False, False
