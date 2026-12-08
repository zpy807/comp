"""测试默认走 sqlite/memory 检索引擎，避免依赖本机 Postgres。"""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _retrieve_driver_for_tests(monkeypatch):
    # 产品默认是 postgres；单测用 memory（基于分块表，无需外部库）
    monkeypatch.setenv("RETRIEVE_DRIVER", "memory")
    monkeypatch.delenv("RAGBASE_RETRIEVE_DEV_FALLBACK", raising=False)
    from ragbase.retrieve.registry import reset_default_registry

    reset_default_registry()
    yield
    reset_default_registry()
