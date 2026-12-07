"""anydoc C ABI 与文档模型解码。对齐 third_party/anydoc-go 与 docparser/anydoc。

转换本身仍由 anydoc 原生库完成（和 Go 的 cgo 绑定是同一个库）。
这里负责：找库、按同样的错误分类、把文档模型里的图片按同样规则命名。
"""

from __future__ import annotations

import ctypes
import logging
import os
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger(__name__)

# 与 third_party/anydoc-go/version.go 对齐。库能加载时就报这个版本。
VERSION = "0.2.4"

UNAVAILABLE_REASON = (
    "anydoc engine not built into this binary "
    "(rebuild with `make build-anydoc` / `-tags anydoc`; "
    "Docker images need `--build-arg WITH_ANYDOC=1`)"
)

IMAGE_DIR = "images/"

# C ABI 错误码（anydoc.h ERR_*）
ERR_OK = 0
ERR_UNSUPPORTED = 1
ERR_MALFORMED = 2
ERR_ENCRYPTED = 3
ERR_RESOURCE_LIMIT = 4
ERR_MISSING_PART = 5
ERR_IO = 6
ERR_PDF_NO_MODEL = 7
ERR_INVALID_ARG = 8
ERR_UNKNOWN_FORMAT = 9
ERR_NEEDS_OCR = 10

FORMAT_NONE = -1
FORMAT_TAGS = {
    "doc": 0,
    "docx": 1,
    "odt": 2,
    "pdf": 3,
    "ppt": 4,
    "pptx": 5,
    "rtf": 6,
    "epub": 7,
    "xlsx": 8,
    "ods": 9,
    "odp": 10,
    "csv": 11,
}

BLOCK_HEADING = 0
BLOCK_PARAGRAPH = 1
BLOCK_LIST = 2
BLOCK_TABLE = 3
BLOCK_QUOTE = 4
BLOCK_CODE = 5
BLOCK_RULE = 6
BLOCK_MATH = 7

INLINE_TEXT = 0
INLINE_LINK = 1
INLINE_IMAGE = 2
INLINE_ANCHOR = 3
INLINE_NOTEREF = 4
INLINE_LINEBREAK = 5
INLINE_MATH = 6
INLINE_CHECKBOX = 7

LINK_EXTERNAL = 0
LINK_RELATIVE = 1
LINK_ANCHOR = 2

IMG_EXTERNAL = 0
IMG_ASSET = 1
IMG_UNAVAILABLE = 2

MARKER_BULLET = 0
MARKER_DECIMAL = 1
MARKER_LOWER_ALPHA = 2
MARKER_UPPER_ALPHA = 3
MARKER_LOWER_ROMAN = 4
MARKER_UPPER_ROMAN = 5

TABLE_LAYOUT = 1
SLOT_ORIGIN = 0
SLOT_COVERED = 1
NOTE_ENDNOTE = 1

# 文件扩展名 -> anydoc 格式名。和 Go supportedExtensions 同一张表。
SUPPORTED_EXTENSIONS = {
    "doc": "doc",
    "wps": "doc",
    "docx": "docx",
    "docm": "docx",
    "odt": "odt",
    "rtf": "rtf",
    "ppt": "ppt",
    "dps": "ppt",
    "pptx": "pptx",
    "pptm": "pptx",
    "odp": "odp",
    "xls": "xlsx",
    "et": "xlsx",
    "xlsx": "xlsx",
    "xlsm": "xlsx",
    "ods": "ods",
    "epub": "epub",
    "csv": "csv",
    "pdf": "pdf",
}

_LOCK = threading.Lock()
_LIB: ctypes.CDLL | None | bool = None  # False = 已经找过但没有
_LOAD_ERROR = ""


class AnyDocError(Exception):
    pass


class ErrUnavailable(AnyDocError):
    pass


class ErrEncrypted(AnyDocError):
    pass


class ErrResourceLimit(AnyDocError):
    """永久失败：同一份字节再试也不会过解析器的大小限制。"""


class ConvertError(AnyDocError):
    def __init__(self, kind: str, detail: str = ""):
        self.kind = kind
        self.detail = detail
        super().__init__(self._message())

    def _message(self) -> str:
        if not self.detail:
            return "anydoc: " + self.kind
        return "anydoc: " + self.kind + ": " + self.detail

    def needs_ocr(self) -> bool:
        return self.kind == "needs_ocr"

    def resource_limit(self) -> bool:
        return self.kind == "resource_limit"

    def limit_detail(self) -> str:
        return self.detail or ""


class PermanentResourceLimit(ErrResourceLimit):
    def __init__(self, detail: str, cause: BaseException):
        self.detail = (detail or "").strip()
        msg = "document is too large for the parser"
        if self.detail:
            msg = msg + ": " + self.detail
        super().__init__(msg)
        self.__cause__ = cause


@dataclass
class RawAsset:
    id: int
    media_type: str
    origin_part: str
    data: bytes


@dataclass
class ImageSource:
    kind: str
    url: str | None = None
    asset_id: int | None = None


@dataclass
class Inline:
    kind: str
    text: str | None = None
    content: list = field(default_factory=list)
    alt: str | None = None
    source: ImageSource | None = None
    checked: bool | None = None


@dataclass
class Block:
    kind: str
    content: list = field(default_factory=list)
    blocks: list = field(default_factory=list)
    list_items: list = field(default_factory=list)
    table_grid: list = field(default_factory=list)


@dataclass
class DocumentModel:
    blocks: list
    assets: list


@dataclass
class Placement:
    alt: str = ""
    section: str = ""


@dataclass
class Asset:
    id: int
    name: str
    media_type: str
    data: bytes
    alt: str = ""
    section: str = ""


@dataclass
class Result:
    markdown: str
    assets: list = field(default_factory=list)
    assets_error: BaseException | None = None


def _chain(err: BaseException | None):
    seen: set[int] = set()
    cur = err
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        yield cur
        cur = cur.__cause__


def is_error(err: BaseException | None, cls: type) -> bool:
    return any(isinstance(item, cls) for item in _chain(err))


def _find_convert(err: BaseException | None) -> ConvertError | None:
    for item in _chain(err):
        if isinstance(item, ConvertError):
            return item
    return None


def mark_resource_limit(err: BaseException | None) -> BaseException | None:
    if err is None:
        return None
    limiter = _find_convert(err)
    if limiter is None or not limiter.resource_limit():
        return err
    return PermanentResourceLimit(limiter.limit_detail(), err)


def mark_encrypted(err: BaseException) -> BaseException:
    conv = _find_convert(err)
    if conv is not None and conv.kind == "encrypted":
        wrapped = ErrEncrypted(f"anydoc: document is encrypted: {err}")
        wrapped.__cause__ = err
        return wrapped
    return err


def pdf_needs_ocr(err: BaseException | None) -> bool:
    if err is None:
        return False
    for item in _chain(err):
        if isinstance(item, ConvertError) and item.needs_ocr():
            return True
    msg = str(err).lower()
    return "ocr is required" in msg or "no extractable text" in msg


def pdf_invalid_structure(err: BaseException | None) -> bool:
    if err is None or is_error(err, ErrUnavailable) or is_error(err, ErrResourceLimit):
        return False
    conv = _find_convert(err)
    if conv is not None:
        return conv.kind == "malformed"
    return "invalid pdf structure" in str(err).lower()


def format_for_file(file_type: str, file_name: str) -> tuple[str, bool]:
    ext = _normalize_ext(file_type)
    if not ext:
        ext = _normalize_ext(Path(file_name or "").suffix)
    fmt = SUPPORTED_EXTENSIONS.get(ext)
    if not fmt:
        return "", False
    return fmt, True


def _normalize_ext(value: str) -> str:
    return (value or "").strip().lower().lstrip(".")


def extension_for(media_type: str) -> str:
    """和 asset_links.rs / backend_cgo.go 的 extensionFor 同一张表。"""
    switch = {
        "image/jpeg": ".jpg",
        "image/jpg": ".jpg",
        "image/png": ".png",
        "image/gif": ".gif",
        "image/webp": ".webp",
        "image/bmp": ".bmp",
        "image/tiff": ".tiff",
        "image/svg+xml": ".svg",
        "image/emf": ".emf",
        "image/wmf": ".wmf",
    }
    return switch.get((media_type or "").strip().lower(), ".bin")


def _error_kind(code: int) -> str:
    return {
        ERR_NEEDS_OCR: "needs_ocr",
        ERR_UNSUPPORTED: "unsupported",
        ERR_MALFORMED: "malformed",
        ERR_ENCRYPTED: "encrypted",
        ERR_RESOURCE_LIMIT: "resource_limit",
        ERR_MISSING_PART: "missing_part",
        ERR_IO: "io",
        ERR_PDF_NO_MODEL: "pdf_no_model",
        ERR_INVALID_ARG: "invalid_argument",
        ERR_UNKNOWN_FORMAT: "unknown_format",
    }.get(code, f"unknown_error({code})")


def _lib_candidates() -> list[Path]:
    found: list[Path] = []
    env = os.environ.get("ANYDOC_LIB")
    if env:
        found.append(Path(env))
    names = ("anydoc_go.dll", "libanydoc_go.so", "libanydoc_go.dylib")
    here = Path(__file__).resolve()
    roots = [
        here.parents[3].parent / "weknora" / "third_party" / "anydoc-go" / "lib",
        Path("third_party") / "anydoc-go" / "lib",
    ]
    subs = ("", "windows_amd64", "linux_amd64_gnu", "linux_amd64_musl", "darwin_amd64", "darwin_arm64")
    for root in roots:
        for sub in subs:
            for name in names:
                found.append(root / sub / name)
    for name in names:
        found.append(Path(name))
    return found


def _load_lib() -> ctypes.CDLL | None:
    global _LIB, _LOAD_ERROR
    if _LIB is False:
        return None
    if _LIB is not None:
        return _LIB
    last = ""
    for path in _lib_candidates():
        if not path.is_file():
            continue
        try:
            if sys.platform == "win32" and hasattr(os, "add_dll_directory"):
                os.add_dll_directory(str(path.parent))
            lib = ctypes.CDLL(str(path))
            _bind(lib)
            _LIB = lib
            logger.info("loaded anydoc library %s", path)
            return lib
        except OSError as exc:
            last = str(exc)
            logger.warning("anydoc library %s failed to load: %s", path, exc)
    _LIB = False
    _LOAD_ERROR = last
    return None


def _bind(lib: ctypes.CDLL) -> None:
    u8p = ctypes.POINTER(ctypes.c_uint8)
    void_p = ctypes.c_void_p
    size = ctypes.c_size_t
    lib.anydoc_to_markdown_bytes.argtypes = [
        u8p,
        size,
        ctypes.c_int,
        ctypes.POINTER(void_p),
        ctypes.POINTER(size),
    ]
    lib.anydoc_to_markdown_bytes.restype = ctypes.c_int
    lib.anydoc_to_document_with_asset_links.argtypes = [
        u8p,
        size,
        ctypes.c_int,
        ctypes.POINTER(void_p),
        ctypes.POINTER(size),
    ]
    lib.anydoc_to_document_with_asset_links.restype = ctypes.c_int
    lib.anydoc_string_free.argtypes = [void_p]
    lib.anydoc_string_free.restype = None
    lib.anydoc_buffer_free.argtypes = [void_p, size]
    lib.anydoc_buffer_free.restype = None
    lib.anydoc_last_error.argtypes = []
    lib.anydoc_last_error.restype = void_p


def available() -> bool:
    return _load_lib() is not None


def unavailable_reason() -> str:
    if available():
        return ""
    if _LOAD_ERROR:
        return UNAVAILABLE_REASON + f" ({_LOAD_ERROR})"
    return UNAVAILABLE_REASON


def version() -> str:
    return VERSION if available() else ""


def _ptr_bytes(data: bytes):
    buf = ctypes.create_string_buffer(data, len(data))
    return ctypes.cast(buf, ctypes.POINTER(ctypes.c_uint8)), buf


def _take_error(lib: ctypes.CDLL, code: int) -> ConvertError:
    detail = ""
    ptr = lib.anydoc_last_error()
    if ptr:
        try:
            detail = ctypes.cast(ptr, ctypes.c_char_p).value.decode("utf-8", "replace")
        except Exception:
            detail = ""
        finally:
            lib.anydoc_string_free(ptr)
    return ConvertError(_error_kind(code), detail)


def _read_bytes(ptr, n: int) -> bytes:
    if not ptr or n <= 0:
        return b""
    if n > 2**31 - 1:
        raise ConvertError("resource_limit", f"FFI output is too large: {n} bytes")
    return ctypes.string_at(ptr, n)


def _format_tag(fmt: str) -> int:
    if not fmt:
        return FORMAT_NONE
    tag = FORMAT_TAGS.get(fmt)
    if tag is None:
        raise ConvertError("unknown_format", "unknown format: " + fmt)
    return tag


def to_markdown_bytes(data: bytes, fmt: str) -> str:
    if not data:
        raise ConvertError("unsupported", "empty input")
    lib = _load_lib()
    if lib is None:
        raise ErrUnavailable(UNAVAILABLE_REASON)
    tag = _format_tag(fmt)
    out = ctypes.c_void_p()
    out_len = ctypes.c_size_t()
    raw, holder = _ptr_bytes(data)
    with _LOCK:
        code = lib.anydoc_to_markdown_bytes(raw, len(data), tag, ctypes.byref(out), ctypes.byref(out_len))
        if code != ERR_OK:
            err = _take_error(lib, code)
            raise err
        text = _read_bytes(out, int(out_len.value)).decode("utf-8", "surrogateescape")
        if out:
            lib.anydoc_string_free(out)
    del holder
    return text


def to_document_with_asset_links(data: bytes, fmt: str) -> tuple[DocumentModel, str]:
    if not data:
        raise ConvertError("unsupported", "empty input")
    lib = _load_lib()
    if lib is None:
        raise ErrUnavailable(UNAVAILABLE_REASON)
    tag = _format_tag(fmt)
    out = ctypes.c_void_p()
    out_len = ctypes.c_size_t()
    raw, holder = _ptr_bytes(data)
    with _LOCK:
        code = lib.anydoc_to_document_with_asset_links(
            raw, len(data), tag, ctypes.byref(out), ctypes.byref(out_len)
        )
        if code != ERR_OK:
            raise _take_error(lib, code)
        blob = _read_bytes(out, int(out_len.value))
        if out:
            lib.anydoc_buffer_free(out, int(out_len.value))
    del holder
    dec = _Decoder(blob)
    document = dec.document()
    markdown = dec.string()
    return document, markdown


def convert(data: bytes, fmt: str, *, with_assets: bool) -> Result:
    if not data:
        raise AnyDocError("anydoc: empty document")
    if not available():
        raise ErrUnavailable(f"{UNAVAILABLE_REASON}: {unavailable_reason() or UNAVAILABLE_REASON}")
    if fmt == "pdf":
        with_assets = False
    try:
        result = _backend_convert(data, fmt, with_assets=with_assets)
    except Exception as exc:
        limited = mark_resource_limit(exc)
        if limited is not exc:
            raise limited from exc
        raise
    return result


def _backend_convert(data: bytes, fmt: str, *, with_assets: bool) -> Result:
    if not with_assets:
        try:
            markdown = to_markdown_bytes(data, fmt)
        except Exception as exc:
            marked = mark_encrypted(exc)
            raise AnyDocError(f"anydoc: markdown conversion failed: {marked}") from marked
        return Result(markdown=markdown)
    try:
        document, markdown = to_document_with_asset_links(data, fmt)
    except Exception as exc:
        try:
            markdown = to_markdown_bytes(data, fmt)
        except Exception as md_exc:
            marked = mark_encrypted(md_exc)
            raise AnyDocError(f"anydoc: markdown conversion failed: {marked}") from marked
        return Result(
            markdown=markdown,
            assets_error=AnyDocError(f"anydoc: image extraction failed: {exc}"),
        )
    return Result(markdown=markdown, assets=collect_assets(document))


def collect_assets(document: DocumentModel | None) -> list[Asset]:
    if document is None or not document.assets:
        return []
    placements = place_assets(document.blocks)
    assets: list[Asset] = []
    for i, asset in enumerate(document.assets):
        if not asset.data:
            continue
        placement = placements.get(i, Placement())
        assets.append(
            Asset(
                id=i,
                name=f"image-{i + 1}{extension_for(asset.media_type)}",
                media_type=asset.media_type,
                data=asset.data,
                alt=placement.alt,
                section=placement.section,
            )
        )
    return assets


def place_assets(blocks: list) -> dict[int, Placement]:
    placements: dict[int, Placement] = {}
    section = [""]
    _walk_blocks(blocks, section, placements)
    return placements


def _walk_blocks(blocks: list, section: list[str], placements: dict[int, Placement]) -> None:
    for block in blocks or []:
        kind = block.kind
        if kind == "heading":
            section[0] = _inline_text(block.content)
            _walk_inlines(block.content, section[0], placements)
        elif kind == "paragraph":
            _walk_inlines(block.content, section[0], placements)
        elif kind == "block_quote":
            _walk_blocks(block.blocks, section, placements)
        elif kind == "list":
            for item_blocks in block.list_items:
                _walk_blocks(item_blocks, section, placements)
        elif kind == "table":
            for row in block.table_grid:
                for slot in row:
                    if slot is not None:
                        _walk_blocks(slot, section, placements)


def _walk_inlines(inlines: list, section: str, placements: dict[int, Placement]) -> None:
    for inline in inlines or []:
        if inline.kind == "image":
            src = inline.source
            if src is None or src.kind != "asset" or src.asset_id is None:
                continue
            alt = (inline.alt or "").strip()
            if src.asset_id not in placements:
                placements[src.asset_id] = Placement(alt=alt, section=section)
        elif inline.kind == "link":
            _walk_inlines(inline.content, section, placements)


def _inline_text(inlines: list) -> str:
    parts: list[str] = []
    for inline in inlines or []:
        if inline.kind in ("text", "math") and inline.text:
            parts.append(inline.text)
        elif inline.kind == "checkbox":
            parts.append("[x]" if inline.checked else "[ ]")
        elif inline.kind == "link":
            parts.append(_inline_text(inline.content))
    return "".join(parts).strip()


class _Decoder:
    def __init__(self, buf: bytes):
        self.buf = buf
        self.pos = 0

    def document(self) -> DocumentModel:
        blocks = self.blocks()
        self.notes()
        assets = self.assets()
        return DocumentModel(blocks=blocks, assets=assets)

    def need(self, n: int) -> None:
        if n < 0 or self.pos + n > len(self.buf):
            raise AnyDocError(
                f"anydoc: truncated document buffer at offset {self.pos} "
                f"(need {n} bytes, have {len(self.buf) - self.pos})"
            )

    def u8(self) -> int:
        self.need(1)
        v = self.buf[self.pos]
        self.pos += 1
        return v

    def boolean(self) -> bool:
        return self.u8() != 0

    def u32(self) -> int:
        self.need(4)
        b = self.buf
        p = self.pos
        v = b[p] | (b[p + 1] << 8) | (b[p + 2] << 16) | (b[p + 3] << 24)
        self.pos += 4
        return v

    def u64(self) -> int:
        self.need(8)
        b = self.buf
        p = self.pos
        v = 0
        for i in range(8):
            v |= b[p + i] << (8 * i)
        self.pos += 8
        return v

    def i32(self) -> int:
        u = self.u32()
        if u >= 2**31:
            return u - 2**32
        return u

    def opt_str(self) -> str | None:
        length = self.i32()
        if length < 0:
            return None
        return self.str_n(length)

    def string(self) -> str:
        return self.str_n(self.u32())

    def str_n(self, n: int) -> str:
        self.need(n)
        raw = self.buf[self.pos : self.pos + n]
        self.pos += n
        return raw.decode("utf-8", "surrogateescape")

    def bytes(self) -> bytes:
        n = self.u32()
        self.need(n)
        raw = bytes(self.buf[self.pos : self.pos + n])
        self.pos += n
        return raw

    def blocks(self) -> list:
        n = self.u32()
        return [self.block() for _ in range(n)]

    def block(self) -> Block:
        tag = self.i32()
        if tag == BLOCK_HEADING:
            self.u8()
            self.opt_str()
            return Block(kind="heading", content=self.inlines())
        if tag == BLOCK_PARAGRAPH:
            return Block(kind="paragraph", content=self.inlines())
        if tag == BLOCK_LIST:
            return self.list_block()
        if tag == BLOCK_TABLE:
            return self.table_block()
        if tag == BLOCK_QUOTE:
            return Block(kind="block_quote", blocks=self.blocks())
        if tag == BLOCK_CODE:
            self.opt_str()
            self.string()
            return Block(kind="code_block")
        if tag == BLOCK_MATH:
            self.string()
            return Block(kind="math")
        if tag == BLOCK_RULE:
            return Block(kind="rule")
        raise AnyDocError(f"anydoc: unknown block kind tag {tag}")

    def inlines(self) -> list:
        n = self.u32()
        return [self.inline() for _ in range(n)]

    def inline(self) -> Inline:
        tag = self.i32()
        if tag == INLINE_TEXT:
            text = self.string()
            self.style()
            return Inline(kind="text", text=text)
        if tag == INLINE_LINK:
            content = self.inlines()
            self.link_target()
            return Inline(kind="link", content=content)
        if tag == INLINE_IMAGE:
            alt = self.string()
            src = self.image_source()
            return Inline(kind="image", alt=alt, source=src)
        if tag == INLINE_ANCHOR:
            self.string()
            return Inline(kind="anchor")
        if tag == INLINE_NOTEREF:
            self.string()
            return Inline(kind="note_ref")
        if tag == INLINE_MATH:
            return Inline(kind="math", text=self.string())
        if tag == INLINE_CHECKBOX:
            return Inline(kind="checkbox", checked=self.boolean())
        if tag == INLINE_LINEBREAK:
            return Inline(kind="line_break")
        raise AnyDocError(f"anydoc: unknown inline kind tag {tag}")

    def style(self) -> None:
        self.boolean()
        self.boolean()
        self.boolean()
        self.boolean()

    def link_target(self) -> None:
        tag = self.i32()
        self.string()
        if tag not in (LINK_EXTERNAL, LINK_RELATIVE, LINK_ANCHOR):
            raise AnyDocError(f"anydoc: unknown link target tag {tag}")

    def image_source(self) -> ImageSource:
        tag = self.i32()
        if tag == IMG_EXTERNAL:
            return ImageSource(kind="external", url=self.string())
        if tag == IMG_ASSET:
            return ImageSource(kind="asset", asset_id=self.u64())
        if tag == IMG_UNAVAILABLE:
            return ImageSource(kind="unavailable")
        raise AnyDocError(f"anydoc: unknown image source tag {tag}")

    def list_block(self) -> Block:
        marker = self.i32()
        self.u64()
        n = self.u32()
        items = []
        for _ in range(n):
            inner = self.blocks()
            checked = self.i32()
            if checked not in (-1, 0, 1):
                raise AnyDocError(f"anydoc: unknown checked tag {checked}")
            self.opt_str()
            items.append(inner)
        if marker not in (
            MARKER_BULLET,
            MARKER_DECIMAL,
            MARKER_LOWER_ALPHA,
            MARKER_UPPER_ALPHA,
            MARKER_LOWER_ROMAN,
            MARKER_UPPER_ROMAN,
        ):
            raise AnyDocError(f"anydoc: unknown list marker tag {marker}")
        return Block(kind="list", list_items=items)

    def table_block(self) -> Block:
        self.u32()
        self.i32()  # 0=data, 1=layout；未知值按 data，和 Go 一样
        rows = self.u32()
        grid = []
        for _ in range(rows):
            cols = self.u32()
            row = []
            for _c in range(cols):
                row.append(self.slot())
            grid.append(row)
        return Block(kind="table", table_grid=grid)

    def slot(self):
        tag = self.i32()
        if tag == SLOT_ORIGIN:
            self.u32()
            self.u32()
            return self.blocks()
        if tag == SLOT_COVERED:
            self.u32()
            self.u32()
            return None
        raise AnyDocError(f"anydoc: unknown cell slot tag {tag}")

    def notes(self) -> None:
        n = self.u32()
        for _ in range(n):
            self.string()
            self.i32()
            self.blocks()

    def assets(self) -> list:
        n = self.u32()
        out = []
        for _ in range(n):
            out.append(self.asset())
        return out

    def asset(self) -> RawAsset:
        return RawAsset(
            id=self.u64(),
            media_type=self.string(),
            origin_part=self.string(),
            data=self.bytes(),
        )
