"""Scope A 能力边界：MCP / 沙箱 / 技能超出范围时显式报错。"""

from __future__ import annotations

from typing import Any

from ragbase.agent.errors import ConfigError
from ragbase.agent.types import CustomAgentConfig


def validate_scope_a_config(config: CustomAgentConfig | dict[str, Any]) -> None:
    """硬性超出 Scope A 的配置项：保存或运行前检查。

    联网搜索已实现：允许配置 provider / 开关；不再因 provider_id 直接拒绝。
    """
    cfg = config if isinstance(config, CustomAgentConfig) else CustomAgentConfig.from_dict(config)

    if (cfg.sandbox_config_id or "").strip():
        raise ConfigError(
            "沙箱执行不在 Enterprise Scope A 内：请清空 sandbox_config_id"
        )

    mcp_mode = (cfg.mcp_selection_mode or "none").strip().lower()
    if mcp_mode not in ("", "none") or list(cfg.mcp_services or []):
        raise ConfigError(
            "MCP 集成不在 Enterprise Scope A 内：请将 mcp_selection_mode 设为 none"
        )

    skills_mode = (cfg.skills_selection_mode or "none").strip().lower()
    if skills_mode not in ("", "none") or list(cfg.selected_skills or []):
        raise ConfigError(
            "技能目录不在 Enterprise Scope A 内：请将 skills_selection_mode 设为 none"
        )


def scope_a_tool_error(tool_name: str) -> ConfigError:
    return ConfigError(
        f"工具 {tool_name} 不在 Enterprise Scope A 内，当前部署未启用该能力"
    )
