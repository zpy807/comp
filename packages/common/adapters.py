"""可替换适配器协议。实现可换成 Postgres / WeKnora / 内网对象存储等。"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol, runtime_checkable


@runtime_checkable
class FileStore(Protocol):
    def save(self, relative_path: str, data: bytes) -> str: ...
    def read(self, relative_path: str) -> bytes: ...


@runtime_checkable
class Parser(Protocol):
    """把材料拆成职责条目字典列表。"""

    def parse(self, path: Path, department_hint: str = "") -> list[dict]: ...


@runtime_checkable
class FrameworkStore(Protocol):
    def is_mounted(self, scene_code: str) -> bool: ...
    def get_effective_version(self, scene_code: str) -> str | None: ...
    def list_easy_cross_matters(self, scene_code: str) -> list[str]: ...


@runtime_checkable
class KnowledgeStore(Protocol):
    def search(self, scene_code: str, query: str, limit: int = 5) -> list[dict]: ...


@runtime_checkable
class LlmClient(Protocol):
    def suggest(self, prompt: str) -> str: ...


@runtime_checkable
class VectorIndex(Protocol):
    def upsert(self, ids: list[str], texts: list[str]) -> None: ...
    def similar(self, text: str, limit: int = 10) -> list[tuple[str, float]]: ...


class LocalFileStore:
    def __init__(self, root: Path):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)

    def save(self, relative_path: str, data: bytes) -> str:
        target = self.root / relative_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return str(target)

    def read(self, relative_path: str) -> bytes:
        return (self.root / relative_path).read_bytes()


class NullFrameworkStore:
    """未挂载对照框架时的默认实现。"""

    def is_mounted(self, scene_code: str) -> bool:
        return False

    def get_effective_version(self, scene_code: str) -> str | None:
        return None

    def list_easy_cross_matters(self, scene_code: str) -> list[str]:
        return []


class NullKnowledgeStore:
    def search(self, scene_code: str, query: str, limit: int = 5) -> list[dict]:
        return []


class NullLlmClient:
    def suggest(self, prompt: str) -> str:
        return ""


class NullVectorIndex:
    def upsert(self, ids: list[str], texts: list[str]) -> None:
        return None

    def similar(self, text: str, limit: int = 10) -> list[tuple[str, float]]:
        return []
