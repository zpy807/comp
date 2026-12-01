"""已废弃：不再注册假引擎。保留模块以免旧导入报错。"""

from __future__ import annotations

from weknora.retrieve.engines.base import ConfigError

__all__ = ["ConfigError", "StubRetrieveEngine"]


class StubRetrieveEngine:
    """历史占位；构造即失败，避免误注册成「已支持」。"""

    def __init__(self, engine_type: str):
        raise ConfigError(
            f"stub engines removed; configure real adapter for {engine_type} "
            f"via RETRIEVE_DRIVER + SDK/env"
        )
