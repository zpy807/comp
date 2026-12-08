"""兼容入口：正式类型定义在 agent.types。"""

from ragbase.agent.types import (
    ACCESS_AUTO_WRITE,
    ACCESS_CONFIRM,
    ACCESS_READ_ONLY,
    AGENT_MODE_QUICK_ANSWER,
    AGENT_MODE_SMART_REASONING,
    DEFAULT_ALLOWED_TOOLS,
    SWITCH_MANAGED_TOOLS,
    UNLIMITED_MAX_ITERATIONS,
    CustomAgentConfig,
    effective_allowed_tools,
    ensure_defaults,
    normalize_allowed_tools,
    normalize_tool_name,
)

ACCESS_LEVEL_AUTO_WRITE = ACCESS_AUTO_WRITE
ACCESS_LEVEL_CONFIRM = ACCESS_CONFIRM
ACCESS_LEVEL_READ_ONLY = ACCESS_READ_ONLY


def default_allowed_tools() -> list[str]:
    return list(DEFAULT_ALLOWED_TOOLS)


def is_agent_mode(raw: dict | CustomAgentConfig | None) -> bool:
    if isinstance(raw, CustomAgentConfig):
        return raw.agent_mode == AGENT_MODE_SMART_REASONING
    return CustomAgentConfig.from_dict(raw).agent_mode == AGENT_MODE_SMART_REASONING


__all__ = [
    "ACCESS_AUTO_WRITE",
    "ACCESS_CONFIRM",
    "ACCESS_READ_ONLY",
    "ACCESS_LEVEL_AUTO_WRITE",
    "ACCESS_LEVEL_CONFIRM",
    "ACCESS_LEVEL_READ_ONLY",
    "AGENT_MODE_QUICK_ANSWER",
    "AGENT_MODE_SMART_REASONING",
    "CustomAgentConfig",
    "DEFAULT_ALLOWED_TOOLS",
    "SWITCH_MANAGED_TOOLS",
    "UNLIMITED_MAX_ITERATIONS",
    "default_allowed_tools",
    "effective_allowed_tools",
    "ensure_defaults",
    "is_agent_mode",
    "normalize_allowed_tools",
    "normalize_tool_name",
]
