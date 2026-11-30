from __future__ import annotations

from pathlib import Path

import yaml


class ConfigFrameworkStore:
    """从本地配置加载已生效对照框架；未配置则视为未挂载。"""

    def __init__(self, config_path: Path | None = None):
        self.config_path = config_path
        self._data = {}
        if config_path and config_path.exists():
            self._data = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}

    def is_mounted(self, scene_code: str) -> bool:
        scene = self._data.get("scenes", {}).get(scene_code, {})
        return bool(scene.get("mounted"))

    def get_effective_version(self, scene_code: str) -> str | None:
        scene = self._data.get("scenes", {}).get(scene_code, {})
        if not scene.get("mounted"):
            return None
        return scene.get("version")

    def list_easy_cross_matters(self, scene_code: str) -> list[str]:
        scene = self._data.get("scenes", {}).get(scene_code, {})
        if not scene.get("mounted"):
            return []
        return list(scene.get("easy_cross_matters") or [])
