"""提示词占位符定义（对齐前端 PlaceholdersResponse）。"""

from __future__ import annotations

from typing import Any

_PLACEHOLDERS = [
    {
        "name": "knowledge_base",
        "label": "知识库",
        "description": "当前选中的知识库名称与说明",
    },
    {
        "name": "web_search_status",
        "label": "联网状态",
        "description": "联网搜索是否开启的动态说明",
    },
    {
        "name": "current_time",
        "label": "当前时间",
        "description": "运行时当前时间",
    },
    {
        "name": "user_query",
        "label": "用户问题",
        "description": "本轮用户提问",
    },
    {
        "name": "context",
        "label": "检索上下文",
        "description": "检索到的文档片段",
    },
    {
        "name": "history",
        "label": "历史对话",
        "description": "多轮对话历史",
    },
]


def placeholders_response() -> dict[str, Any]:
    all_ph = list(_PLACEHOLDERS)
    return {
        "all": all_ph,
        "system_prompt": all_ph,
        "agent_system_prompt": all_ph,
        "context_template": [
            p for p in all_ph if p["name"] in ("knowledge_base", "context", "user_query")
        ],
        "rewrite_system_prompt": [
            p for p in all_ph if p["name"] in ("history", "user_query")
        ],
        "rewrite_prompt": [
            p for p in all_ph if p["name"] in ("history", "user_query")
        ],
        "fallback_prompt": [
            p for p in all_ph if p["name"] in ("user_query", "knowledge_base")
        ],
    }
