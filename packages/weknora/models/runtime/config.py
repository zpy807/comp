"""从模型行构造运行时配置。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from weknora.models.crypto import decrypt_secret


@dataclass
class RuntimeConfig:
    model_id: str = ""
    model_name: str = ""
    model_type: str = ""
    source: str = "remote"
    base_url: str = ""
    api_key: str = ""
    provider: str = ""
    interface_type: str = ""
    extra_config: dict[str, str] = field(default_factory=dict)
    custom_headers: dict[str, str] = field(default_factory=dict)
    embedding_parameters: dict[str, Any] = field(default_factory=dict)
    supports_vision: bool = False
    context_window: int = 0
    max_output_tokens: int = 0
    max_concurrency: int = 0
    app_id: str = ""
    app_secret: str = ""
    spec: dict[str, Any] | None = None


def ConfigFromModel(row: Any) -> RuntimeConfig:
    """对齐各 runtime 包的 ConfigFromModel。"""
    params = dict(getattr(row, "parameters", None) or {})
    return RuntimeConfig(
        model_id=str(getattr(row, "id", "") or ""),
        model_name=str(getattr(row, "name", "") or ""),
        model_type=str(getattr(row, "type", "") or ""),
        source=str(getattr(row, "source", "") or "remote"),
        base_url=str(params.get("base_url") or "").rstrip("/"),
        api_key=decrypt_secret(str(params.get("api_key") or "")),
        provider=str(params.get("provider") or ""),
        interface_type=str(params.get("interface_type") or ""),
        extra_config={str(k): str(v) for k, v in dict(params.get("extra_config") or {}).items()},
        custom_headers={
            str(k): str(v) for k, v in dict(params.get("custom_headers") or {}).items()
        },
        embedding_parameters=dict(params.get("embedding_parameters") or {}),
        supports_vision=bool(params.get("supports_vision")),
        context_window=int(params.get("context_window") or 0),
        max_output_tokens=int(params.get("max_output_tokens") or 0),
        max_concurrency=int(params.get("max_concurrency") or 0),
        app_id=str(params.get("app_id") or ""),
        app_secret=decrypt_secret(str(params.get("app_secret") or "")),
        spec=params.get("spec") if isinstance(params.get("spec"), dict) else None,
    )
