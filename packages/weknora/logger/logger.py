"""轻量结构化日志，对齐 Go internal/logger 的常用入口。"""

from __future__ import annotations

import logging
import os
import sys
from typing import Any

_LEVEL_MAP = {
    "debug": logging.DEBUG,
    "info": logging.INFO,
    "warn": logging.WARNING,
    "warning": logging.WARNING,
    "error": logging.ERROR,
    "fatal": logging.CRITICAL,
}

_configured = False


def _ensure_configured() -> logging.Logger:
    global _configured
    log = logging.getLogger("weknora")
    if not _configured:
        level_name = (os.getenv("LOG_LEVEL") or os.getenv("WEKNORA_LOG_LEVEL") or "info").lower()
        log.setLevel(_LEVEL_MAP.get(level_name, logging.INFO))
        if not log.handlers:
            handler = logging.StreamHandler(sys.stderr)
            handler.setFormatter(
                logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
            )
            log.addHandler(handler)
        log.propagate = False
        _configured = True
    return log


def get_logger(ctx: Any = None) -> logging.Logger:
    return _ensure_configured()


def with_fields(ctx: Any = None, **fields: Any) -> logging.LoggerAdapter:
    base = _ensure_configured()
    return logging.LoggerAdapter(base, {k: v for k, v in fields.items() if v is not None})


def _fmt(msg: str, fields: dict[str, Any] | None) -> str:
    if not fields:
        return msg
    extra = " ".join(f"{k}={v}" for k, v in fields.items())
    return f"{msg} | {extra}"


def info(ctx: Any, msg: str, **fields: Any) -> None:
    get_logger(ctx).info(_fmt(msg, fields))


def warn(ctx: Any, msg: str, **fields: Any) -> None:
    get_logger(ctx).warning(_fmt(msg, fields))


def error(ctx: Any, msg: str, **fields: Any) -> None:
    get_logger(ctx).error(_fmt(msg, fields))


def debug(ctx: Any, msg: str, **fields: Any) -> None:
    get_logger(ctx).debug(_fmt(msg, fields))
