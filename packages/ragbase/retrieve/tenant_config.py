"""租户 RetrievalConfig 进程内存储（软兼容 GET/PUT）。"""

from __future__ import annotations

from ragbase.retrieve.types import RetrievalConfig

_CONFIGS: dict[int, RetrievalConfig] = {}


def get_retrieval_config(tenant_id: int = 1) -> RetrievalConfig:
    cfg = _CONFIGS.get(int(tenant_id))
    if cfg is None:
        return RetrievalConfig()
    return cfg


def set_retrieval_config(tenant_id: int, data: dict | RetrievalConfig | None) -> RetrievalConfig:
    if isinstance(data, RetrievalConfig):
        cfg = data
    else:
        cfg = RetrievalConfig.from_dict(data or {})
    _CONFIGS[int(tenant_id)] = cfg
    return cfg


def reset_retrieval_config(tenant_id: int | None = None) -> None:
    if tenant_id is None:
        _CONFIGS.clear()
    else:
        _CONFIGS.pop(int(tenant_id), None)
