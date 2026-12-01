"""MinerU 结果包体积上限（对齐 Go zip_limits / mineru_image_budget）。"""

from __future__ import annotations

import io
import os
import zipfile

# 与 mineruV1MaxZipBytes 一致：1 GiB
MAX_RESULT_PACKAGE_BYTES = 1 << 30
# 单条目解压上限 64 MiB
MAX_ZIP_ENTRY_BYTES = 64 << 20
# 默认图片累计上限 512 MiB；可用 WEKNORA_MINERU_MAX_IMAGE_BYTES 覆盖
MAX_ZIP_IMAGES_TOTAL_BYTES = 512 << 20

MINERU_MAX_IMAGE_BYTES_ENV = "WEKNORA_MINERU_MAX_IMAGE_BYTES"


class ResultPackageTooLarge(RuntimeError):
    """结果包或其中图片超过上限。"""


def mineru_max_image_bytes() -> int:
    raw = (os.environ.get(MINERU_MAX_IMAGE_BYTES_ENV) or "").strip()
    if not raw:
        return MAX_ZIP_IMAGES_TOTAL_BYTES
    try:
        limit = int(raw)
    except ValueError:
        return MAX_ZIP_IMAGES_TOTAL_BYTES
    if limit <= 0:
        return MAX_ZIP_IMAGES_TOTAL_BYTES
    return limit


def read_capped(data: bytes | memoryview, limit: int) -> bytes:
    if limit <= 0:
        limit = MAX_RESULT_PACKAGE_BYTES
    if len(data) > limit:
        raise ResultPackageTooLarge(f"result package exceeds maximum size ({limit} bytes)")
    return bytes(data)


def read_stream_capped(stream, limit: int) -> bytes:
    if limit <= 0:
        limit = MAX_RESULT_PACKAGE_BYTES
    chunk = stream.read(limit + 1)
    if chunk is None:
        return b""
    if len(chunk) > limit:
        raise ResultPackageTooLarge(f"result package exceeds maximum size ({limit} bytes)")
    return chunk


def read_zip_entry_capped(zf: zipfile.ZipFile, info: zipfile.ZipInfo, limit: int = 0) -> bytes:
    if limit <= 0:
        limit = MAX_ZIP_ENTRY_BYTES
    if info.file_size > limit:
        raise ResultPackageTooLarge(
            f'result package exceeds maximum size: entry "{info.filename}" declares {info.file_size} bytes'
        )
    with zf.open(info, "r") as fh:
        data = fh.read(limit + 1)
    if len(data) > limit:
        raise ResultPackageTooLarge(
            f'result package exceeds maximum size: entry "{info.filename}" expands past {limit} bytes'
        )
    return data


def open_zip_bytes(data: bytes) -> zipfile.ZipFile:
    return zipfile.ZipFile(io.BytesIO(data))
