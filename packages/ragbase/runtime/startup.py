"""启动环境横幅（敏感值只打印长度）。"""

from __future__ import annotations

import os

from ragbase.logger import logger as wlog

_SENSITIVE_KEYS = (
    "KEY",
    "SECRET",
    "PASSWORD",
    "TOKEN",
    "API_KEY",
    "PRIVATE",
)


def _is_sensitive(name: str) -> bool:
    u = name.upper()
    return any(s in u for s in _SENSITIVE_KEYS)


def print_startup_env_banner(prefix: str = "RAGBASE_") -> None:
    lines = []
    for k, v in sorted(os.environ.items()):
        if not (k.startswith(prefix) or k.startswith("LANGFUSE_") or k in {"LOG_LEVEL", "LOG_PATH", "LLM_DEBUG_LOG"}):
            continue
        if _is_sensitive(k):
            lines.append(f"{k}=<{len(v or '')} chars>")
        else:
            lines.append(f"{k}={v}")
    wlog.info(None, "[startup-env] begin")
    for line in lines:
        wlog.info(None, f"[startup-env] {line}")
    wlog.info(None, "[startup-env] end")
