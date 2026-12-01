"""开关托管能力的明确失败桩：执行时抛 ConfigError，不假装成功。"""

from __future__ import annotations

from typing import Any

from weknora.agent.errors import ConfigError

# 执行时必须失败的能力名（已实现的 web/wiki/graph/data/collab 已移出）
STUB_REASONS: dict[str, str] = {
    "search_memory": "long-term memory search is disabled in Scope A",
    "shell_exec": "sandbox/shell_exec is disabled in Scope A (settings.sandbox off)",
    "shell_exec_async": "sandbox/shell_exec_async is disabled in Scope A",
    "read_file": "sandbox/skills read_file is disabled in Scope A",
    "list_sandbox_files": "sandbox is disabled in Scope A",
    "write_sandbox_file": "sandbox is disabled in Scope A",
    "edit_sandbox_file": "sandbox is disabled in Scope A",
    "write_skill_file": "skills are disabled in Scope A",
    "edit_skill_file": "skills are disabled in Scope A",
    "discover_mcp_tools": "MCP is disabled in Scope A (settings.mcp off)",
    "call_mcp_tool": "MCP is disabled in Scope A (settings.mcp off)",
    "request_secure_form": "secure form / browser skill is disabled in Scope A",
    "browser_fill_secret": "browser skill is disabled in Scope A",
    "database_query": "database_query is not enabled in Scope A",
}

STUB_TOOL_NAMES = list(STUB_REASONS.keys()) + [
    "local_browser",
    "mcp_call",
]


def stub_tool_names() -> set[str]:
    return set(STUB_TOOL_NAMES) | set(STUB_REASONS)


def raise_if_switch_managed(name: str) -> None:
    if name.startswith("mcp_"):
        raise ConfigError("MCP dynamic tools are disabled in Scope A (settings.mcp off)")
    if name in STUB_REASONS:
        raise ConfigError(STUB_REASONS[name])


class ConfigErrorStubTool:
    """目录可列名，执行必失败。"""

    read_only = True

    def __init__(self, name: str, reason: str | None = None):
        self.name = name
        self.description = reason or STUB_REASONS.get(name, f"{name} unavailable")
        self.parameters = {"type": "object", "properties": {}}
        self._reason = self.description

    def execute(self, params: dict[str, Any], context: dict[str, Any] | None = None) -> Any:
        raise ConfigError(self._reason)


def make_stub(name: str) -> ConfigErrorStubTool:
    return ConfigErrorStubTool(name, STUB_REASONS.get(name))
