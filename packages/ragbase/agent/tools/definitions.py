"""工具目录与能力声明，对齐 Ragbase tools/definitions.go + capabilities.go。"""

from __future__ import annotations

from typing import Any

from ragbase.agent.config import default_allowed_tools as _default_allowed_tools

# 重新导出，方便外部统一从 tools.definitions 取
default_allowed_tools = _default_allowed_tools


def switch_managed_tools() -> list[str]:
    """由其他开关决定是否注册；写入 allowed_tools 无效。"""
    return [
        "web_search",
        "web_fetch",
        "search_memory",
        "shell_exec",
        "shell_exec_async",
        "read_file",
        "list_sandbox_files",
        "write_sandbox_file",
        "edit_sandbox_file",
        "write_skill_file",
        "edit_skill_file",
        "discover_mcp_tools",
        "call_mcp_tool",
        "request_secure_form",
        "browser_fill_secret",
        # Scope A 额外声明：wiki 写/MCP 动态名在目录里用 requirement 表达
        "mcp_*",
        "wiki_write_page",
        "wiki_replace_text",
        "wiki_rename_page",
        "wiki_delete_page",
        "wiki_update_issue",
        "wiki_search",
        "wiki_read_page",
        "wiki_flag_issue",
        "wiki_read_issue",
    ]


def available_tool_definitions() -> list[dict[str, Any]]:
    """编辑器可选工具（按展示顺序）。"""
    return [
        {
            "name": "thinking",
            "label": "思考",
            "description": "动态和反思性的问题解决思考工具",
            "group": "base",
            "requirement": {},
        },
        {
            "name": "todo_write",
            "label": "制定计划",
            "description": "创建结构化的研究计划",
            "group": "base",
            "requirement": {},
        },
        {
            "name": "ask_user",
            "label": "向用户提问",
            "description": "需要用户补充信息或做选择时，弹出卡片等待回答",
            "group": "base",
            "requirement": {},
        },
        {
            "name": "search_conversations",
            "label": "回顾历史对话",
            "description": "在用户自己的历史会话中查找之前聊过的内容",
            "group": "base",
            "requirement": {},
        },
        {
            "name": "search_knowledge",
            "label": "检索知识库",
            "description": "语义、关键词或混合检索知识库分块",
            "group": "rag",
            "requirement": {"any_of": ["vector", "keyword"]},
        },
        {
            "name": "read_document",
            "label": "阅读文档",
            "description": "读取文档元数据与分块内容，支持分页和文内查找",
            "group": "rag",
            "requirement": {"any_of": ["vector", "keyword", "wiki"]},
        },
        {
            "name": "list_documents",
            "label": "浏览文档列表",
            "description": "分页列出知识库中的文档",
            "group": "rag",
            "requirement": {"any_of": ["vector", "keyword", "wiki"]},
        },
        {
            "name": "query_knowledge_graph",
            "label": "查询知识图谱",
            "description": "从知识图谱中查询关系",
            "group": "rag",
            "requirement": {"all_of": ["graph"]},
        },
        {
            "name": "database_query",
            "label": "查询数据库",
            "description": "查询数据库中的信息",
            "group": "rag",
            "requirement": {"any_of": ["vector", "keyword"]},
        },
        {
            "name": "wiki_search",
            "label": "搜索Wiki",
            "description": "在Wiki中搜索页面",
            "group": "wiki_read",
            "requirement": {"all_of": ["wiki"], "capability": "wiki"},
        },
        {
            "name": "wiki_read_page",
            "label": "读取Wiki页面",
            "description": "读取指定的Wiki页面内容",
            "group": "wiki_read",
            "requirement": {"all_of": ["wiki"], "capability": "wiki"},
        },
        {
            "name": "wiki_flag_issue",
            "label": "标记Wiki问题",
            "description": "标记页面中存在的事实错误或合并冲突问题",
            "group": "wiki_read",
            "requirement": {"all_of": ["wiki"], "capability": "wiki"},
        },
        {
            "name": "wiki_write_page",
            "label": "创建/覆盖Wiki",
            "description": "创建新页面或完全覆盖已有页面",
            "group": "wiki_edit",
            "danger": True,
            "requirement": {"all_of": ["wiki"], "capability": "wiki"},
        },
        {
            "name": "wiki_replace_text",
            "label": "局部替换Wiki",
            "description": "替换Wiki页面中的特定文本",
            "group": "wiki_edit",
            "danger": True,
            "requirement": {"all_of": ["wiki"], "capability": "wiki"},
        },
        {
            "name": "wiki_rename_page",
            "label": "重命名Wiki",
            "description": "重命名Wiki页面并自动更新关联链接",
            "group": "wiki_edit",
            "danger": True,
            "requirement": {"all_of": ["wiki"], "capability": "wiki"},
        },
        {
            "name": "wiki_delete_page",
            "label": "删除Wiki",
            "description": "删除Wiki页面并自动清理关联死链",
            "group": "wiki_edit",
            "danger": True,
            "requirement": {"all_of": ["wiki"], "capability": "wiki"},
        },
        {
            "name": "wiki_read_issue",
            "label": "查看Wiki问题",
            "description": "查看特定的Wiki页面问题详情",
            "group": "wiki_issue",
            "requirement": {"all_of": ["wiki"], "capability": "wiki"},
        },
        {
            "name": "wiki_update_issue",
            "label": "更新Wiki问题状态",
            "description": "更新特定的Wiki页面问题状态",
            "group": "wiki_issue",
            "requirement": {"all_of": ["wiki"], "capability": "wiki"},
        },
        {
            "name": "data_analysis",
            "label": "数据分析",
            "description": "理解数据文件并进行数据分析",
            "group": "data",
            "requirement": {"any_of": ["vector", "keyword"]},
        },
        {
            "name": "data_schema",
            "label": "查看数据元信息",
            "description": "获取表格文件的元信息",
            "group": "data",
            "requirement": {"any_of": ["vector", "keyword"]},
        },
        # 开关托管工具也列入目录，便于前端显示 requirements 并隐藏
        {
            "name": "web_search",
            "label": "联网搜索",
            "description": "搜索互联网（Scope A 未启用）",
            "group": "web",
            "requirement": {"capability": "web_search"},
        },
        {
            "name": "shell_exec",
            "label": "沙箱命令",
            "description": "在沙箱中执行命令（Scope A 未启用）",
            "group": "sandbox",
            "requirement": {"capability": "sandbox"},
        },
        {
            "name": "discover_mcp_tools",
            "label": "发现 MCP 工具",
            "description": "列出 MCP 服务工具（Scope A 未启用）",
            "group": "mcp",
            "requirement": {"capability": "mcp"},
        },
        {
            "name": "call_mcp_tool",
            "label": "调用 MCP 工具",
            "description": "调用 MCP 工具（Scope A 未启用）",
            "group": "mcp",
            "requirement": {"capability": "mcp"},
        },
        {
            "name": "search_memory",
            "label": "搜索长期记忆",
            "description": "检索跨会话记忆（Scope A 未启用）",
            "group": "memory",
            "requirement": {"capability": "memory"},
        },
    ]


def build_agent_tool_catalog() -> dict[str, Any]:
    tools = []
    for t in available_tool_definitions():
        tools.append(
            {
                "name": t["name"],
                "label": t["label"],
                "description": t["description"],
                "group": t["group"],
                "danger": bool(t.get("danger")),
                "requirement": dict(t.get("requirement") or {}),
            }
        )
    return {
        "tools": tools,
        "default_tools": default_allowed_tools(),
        "switch_managed_tools": switch_managed_tools(),
    }
