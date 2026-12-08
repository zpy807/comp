"""工具目录：对齐 GET /agents/tools。"""

from __future__ import annotations

from typing import Any

from ragbase.agent.types import (
    DEFAULT_ALLOWED_TOOLS,
    SWITCH_MANAGED_TOOLS,
    ToolSpec,
)


def available_tool_specs() -> list[ToolSpec]:
    return [
        ToolSpec("thinking", "思考", "动态和反思性的问题解决思考工具", "base"),
        ToolSpec("todo_write", "制定计划", "创建结构化的研究计划", "base"),
        ToolSpec("ask_user", "向用户提问", "需要用户补充信息或做选择时，弹出卡片等待回答", "base"),
        ToolSpec(
            "search_conversations",
            "回顾历史对话",
            "在用户自己的历史会话中查找之前聊过的内容",
            "base",
        ),
        ToolSpec(
            "search_knowledge",
            "检索知识库",
            "语义、关键词或混合检索知识库分块",
            "rag",
            requirement={"any_of": ["vector", "keyword"]},
        ),
        ToolSpec(
            "read_document",
            "阅读文档",
            "读取文档元数据与分块内容，支持分页和文内查找",
            "rag",
        ),
        ToolSpec("list_documents", "浏览文档列表", "分页列出知识库中的文档", "rag"),
        ToolSpec(
            "query_knowledge_graph",
            "查询知识图谱",
            "从知识图谱中查询关系",
            "rag",
            requirement={"any_of": ["graph"]},
        ),
        ToolSpec("database_query", "查询数据库", "查询数据库中的信息", "rag"),
        ToolSpec(
            "wiki_search",
            "搜索Wiki",
            "在Wiki中搜索页面",
            "wiki_read",
            requirement={"any_of": ["wiki"]},
        ),
        ToolSpec(
            "wiki_read_page",
            "读取Wiki页面",
            "读取指定的Wiki页面内容",
            "wiki_read",
            requirement={"any_of": ["wiki"]},
        ),
        ToolSpec(
            "wiki_flag_issue",
            "标记Wiki问题",
            "标记页面中存在的事实错误或合并冲突问题",
            "wiki_read",
            requirement={"any_of": ["wiki"]},
        ),
        ToolSpec(
            "wiki_write_page",
            "创建/覆盖Wiki",
            "创建新页面或完全覆盖已有页面",
            "wiki_edit",
            danger=True,
            requirement={"any_of": ["wiki"]},
            kind="write",
        ),
        ToolSpec(
            "wiki_replace_text",
            "局部替换Wiki",
            "替换Wiki页面中的特定文本",
            "wiki_edit",
            danger=True,
            requirement={"any_of": ["wiki"]},
            kind="write",
        ),
        ToolSpec(
            "wiki_rename_page",
            "重命名Wiki",
            "重命名Wiki页面并自动更新关联链接",
            "wiki_edit",
            danger=True,
            requirement={"any_of": ["wiki"]},
            kind="write",
        ),
        ToolSpec(
            "wiki_delete_page",
            "删除Wiki",
            "删除Wiki页面并自动清理关联死链",
            "wiki_edit",
            danger=True,
            requirement={"any_of": ["wiki"]},
            kind="write",
        ),
        ToolSpec(
            "wiki_read_issue",
            "查看Wiki问题",
            "查看特定的Wiki页面问题详情",
            "wiki_issue",
            requirement={"any_of": ["wiki"]},
        ),
        ToolSpec(
            "wiki_update_issue",
            "更新Wiki问题状态",
            "更新特定的Wiki页面问题状态",
            "wiki_issue",
            requirement={"any_of": ["wiki"]},
            kind="write",
        ),
        ToolSpec("data_analysis", "数据分析", "理解数据文件并进行数据分析", "data"),
        ToolSpec("data_schema", "查看数据元信息", "获取表格文件的元信息", "data"),
        ToolSpec(
            "web_search",
            "联网搜索",
            "搜索公开网页获取最新信息",
            "web",
            requirement={"capability": "web_search"},
        ),
        ToolSpec(
            "web_fetch",
            "抓取网页",
            "读取指定 URL 的页面正文",
            "web",
            requirement={"capability": "web_search"},
        ),
        ToolSpec("spawn_agent", "派生子 Agent", "启动协作子任务", "collaboration"),
        ToolSpec("list_agents", "列出子 Agent", "查看当前协作组任务", "collaboration"),
        ToolSpec("wait_agent", "等待子 Agent", "等待子任务完成", "collaboration"),
        ToolSpec("send_message", "发送协作消息", "向子任务投递消息", "collaboration"),
        ToolSpec("followup_task", "追加子任务", "对已有子任务追加跟进", "collaboration"),
        ToolSpec("interrupt_agent", "中断子 Agent", "中断正在运行的子任务", "collaboration"),
        # HITL 写操作（Scope A 可用）
        ToolSpec(
            "propose_reparse",
            "提议重新解析",
            "提议对文档重新解析，需确认后执行",
            "hitl",
            danger=True,
            kind="write",
        ),
        ToolSpec(
            "propose_chunk_edit",
            "提议编辑分块",
            "提议修改分块内容，需确认后执行",
            "hitl",
            danger=True,
            kind="write",
        ),
    ]


def tool_catalog() -> dict[str, Any]:
    specs = available_tool_specs()
    defaults = list(DEFAULT_ALLOWED_TOOLS)
    return {
        "tools": [s.to_catalog_dict() for s in specs],
        "default_tools": defaults,
        "default_allowed_tools": defaults,
        "switch_managed_tools": list(SWITCH_MANAGED_TOOLS),
    }
