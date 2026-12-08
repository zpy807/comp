"""Agent 多轮历史：最小加载 + 历史 KB 大结果脱敏。"""

from __future__ import annotations

from typing import Any

# 历史中这类工具结果替换为一行占位，强制重新检索
_KB_TOOL_NAMES = {
    "search_knowledge",
    "read_document",
    "list_documents",
    "query_knowledge_graph",
    "wiki_search",
    "wiki_read_page",
    "knowledge_search",
    "grep_chunks",
    "list_knowledge_chunks",
    "get_document_info",
    "wiki_read_source_doc",
}

_REDACT_PLACEHOLDER = (
    "[Previous retrieval result omitted — knowledge base may have changed. Please perform a fresh search.]"
)


def sanitize_tool_output_for_history(tool_name: str, output: str, *, retain: bool = False) -> str:
    if retain:
        return output
    if tool_name in _KB_TOOL_NAMES:
        return _REDACT_PLACEHOLDER
    # 过长正文截断
    if len(output) > 4000:
        return output[:2000] + "\n...[history truncated]...\n" + output[-500:]
    return output


def load_agent_history(
    messages: list[dict[str, Any]] | None,
    *,
    max_turns: int = 8,
    retain_retrieval_history: bool = False,
) -> list[dict[str, Any]]:
    """从会话消息重建 LLM 上下文（最小实现）。

    期望 messages 按时间升序；只取最近 max_turns 完整轮。
    """
    rows = list(messages or [])
    if not rows:
        return []

    # 按 request_id / 相邻 user+assistant 配对
    turns: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    for m in rows:
        role = m.get("role")
        if role == "user":
            if current:
                turns.append(current)
            current = [m]
        else:
            current.append(m)
    if current:
        turns.append(current)

    selected = turns[-max_turns:] if max_turns > 0 else turns
    out: list[dict[str, Any]] = []
    for turn in selected:
        for m in turn:
            role = m.get("role") or "user"
            content = str(m.get("content") or "")
            if role == "assistant":
                steps = m.get("agent_steps") or []
                for step in steps:
                    thought = str(step.get("thought") or step.get("reasoning_content") or "")
                    tool_calls = step.get("tool_calls") or []
                    if tool_calls:
                        tc_payload = []
                        for tc in tool_calls:
                            tc_payload.append(
                                {
                                    "id": tc.get("id") or tc.get("tool_call_id"),
                                    "type": "function",
                                    "function": {
                                        "name": tc.get("name") or tc.get("tool_name"),
                                        "arguments": tc.get("arguments")
                                        if isinstance(tc.get("arguments"), str)
                                        else __import__("json").dumps(
                                            tc.get("arguments") or {}, ensure_ascii=False
                                        ),
                                    },
                                }
                            )
                        asst: dict[str, Any] = {"role": "assistant", "content": thought or None}
                        if tc_payload:
                            asst["tool_calls"] = tc_payload
                        out.append(asst)
                        for tc in tool_calls:
                            raw_out = str(tc.get("result") or tc.get("output") or "")
                            name = tc.get("name") or tc.get("tool_name") or ""
                            out.append(
                                {
                                    "role": "tool",
                                    "tool_call_id": tc.get("id") or tc.get("tool_call_id"),
                                    "content": sanitize_tool_output_for_history(
                                        name, raw_out, retain=retain_retrieval_history
                                    ),
                                }
                            )
                # 最终答案
                if content:
                    out.append({"role": "assistant", "content": content})
            else:
                out.append({"role": role, "content": content})
    return out
