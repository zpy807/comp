"""Go App 侧解析超时/限制（对齐 WeKnora internal/config，不在 docreader 容器内）。"""

from __future__ import annotations

import os
from dataclasses import dataclass


def _duration_sec(key: str, default: int) -> int:
    raw = os.environ.get(key, "").strip().lower()
    if not raw:
        return default
    try:
        if raw.endswith("h"):
            return int(float(raw[:-1]) * 3600)
        if raw.endswith("m"):
            return int(float(raw[:-1]) * 60)
        if raw.endswith("s"):
            return int(float(raw[:-1]))
        return int(float(raw))
    except ValueError:
        return default


@dataclass(frozen=True)
class AppParseEnv:
    document_process_timeout_sec: int
    docreader_call_timeout_sec: int
    mineru_timeout_sec: int
    mineru_cloud_timeout_sec: int
    paddleocr_vl_timeout_sec: int
    paddleocr_vl_cloud_timeout_sec: int
    mineru_max_image_bytes: int
    weknoracloud_timeout_sec: int


def load_app_env() -> AppParseEnv:
    return AppParseEnv(
        document_process_timeout_sec=_duration_sec("WEKNORA_DOCUMENT_PROCESS_TIMEOUT", 7200),
        docreader_call_timeout_sec=_duration_sec("WEKNORA_DOCREADER_CALL_TIMEOUT", 1800),
        mineru_timeout_sec=_duration_sec("WEKNORA_MINERU_TIMEOUT", 1000),
        mineru_cloud_timeout_sec=_duration_sec("WEKNORA_MINERU_CLOUD_TIMEOUT", 1800),
        paddleocr_vl_timeout_sec=_duration_sec("WEKNORA_PADDLEOCR_VL_TIMEOUT", 1000),
        paddleocr_vl_cloud_timeout_sec=_duration_sec("WEKNORA_PADDLEOCR_VL_CLOUD_TIMEOUT", 600),
        mineru_max_image_bytes=int(os.environ.get("WEKNORA_MINERU_MAX_IMAGE_BYTES") or (512 * 1024 * 1024)),
        weknoracloud_timeout_sec=_duration_sec("WEKNORA_WEKNORACLOUD_TIMEOUT", 1200),
    )


APP_ENV = load_app_env()
