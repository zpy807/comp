"""对照官方 storageurl/mode.go：resource_urls 模式解析。"""

from __future__ import annotations

import os
import threading
from contextvars import ContextVar
from typing import Literal

Mode = Literal["handle", "public"]

QUERY_PARAM = "resource_urls"
ENV_VAR = "RESOURCE_URL_MODE"
MODE_HANDLE: Mode = "handle"
MODE_PUBLIC: Mode = "public"

class ErrPublicModeForbidden(PermissionError):
    """对照官方：KB 受限 API Key 不得拿 public 直链。"""

    def __init__(self) -> None:
        super().__init__(
            "resource_urls=public is not available for a knowledge-base-restricted API key"
        )

_forced_handle: ContextVar[bool] = ContextVar("storageurl_forced_handle", default=False)

_bad_default_lock = threading.Lock()
_bad_default_warned: set[str] = set()


class ParseModeError(ValueError):
    pass


def ParseMode(raw: str | None) -> Mode:
    text = (raw or "").strip().lower()
    if text == "":
        return MODE_HANDLE
    if text == MODE_HANDLE:
        return MODE_HANDLE
    if text == MODE_PUBLIC:
        return MODE_PUBLIC
    raise ParseModeError(
        f'invalid {QUERY_PARAM} value "{raw}": expected "{MODE_HANDLE}" or "{MODE_PUBLIC}"'
    )


def WithForcedHandleMode() -> None:
    _forced_handle.set(True)


def HandleModeForced() -> bool:
    return bool(_forced_handle.get())


def DefaultMode() -> Mode:
    raw = (os.environ.get(ENV_VAR) or "").strip()
    if not raw:
        return MODE_HANDLE
    try:
        return ParseMode(raw)
    except ParseModeError:
        with _bad_default_lock:
            if raw not in _bad_default_warned:
                _bad_default_warned.add(raw)
        return MODE_HANDLE


def ResolveMode(
    query_value: str | None = None,
    *,
    kb_restricted: bool = False,
) -> Mode:
    """对照 ResolveMode：强制 handle → 查询/默认 → KB 受限禁 public。"""
    if HandleModeForced():
        return MODE_HANDLE
    text = (query_value or "").strip()
    if text:
        mode = ParseMode(text)
    else:
        mode = DefaultMode()
    if mode == MODE_PUBLIC and kb_restricted:
        raise ErrPublicModeForbidden()
    return mode
