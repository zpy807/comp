"""对齐 WeKnora CustomAgentConfig / AgentStep / AgentState。"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any

AGENT_MODE_QUICK_ANSWER = "quick-answer"
AGENT_MODE_SMART_REASONING = "smart-reasoning"

ACCESS_READ_ONLY = "read_only"
ACCESS_CONFIRM = "confirm"
ACCESS_AUTO_WRITE = "auto_write"

UNLIMITED_MAX_ITERATIONS = -1

# 历史工具名 → 现行名
TOOL_ALIASES = {
    "knowledge_search": "search_knowledge",
    "grep_chunks": "search_knowledge",
    "list_knowledge": "list_documents",
    "list_knowledge_chunks": "read_document",
    "get_document_info": "read_document",
    "wiki_read_source_doc": "read_document",
}

DEFAULT_ALLOWED_TOOLS = (
    "search_knowledge",
    "read_document",
    "list_documents",
    "search_conversations",
    "ask_user",
)

SWITCH_MANAGED_TOOLS = (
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
)


def normalize_tool_name(name: str) -> str:
    return TOOL_ALIASES.get(name, name)


def normalize_allowed_tools(allowed: list[str] | None) -> list[str] | None:
    """重写旧工具名并去重；None 原样返回。"""
    if allowed is None:
        return None
    seen: set[str] = set()
    out: list[str] = []
    for raw in allowed:
        name = normalize_tool_name(str(raw or "").strip())
        if not name or name in seen:
            continue
        seen.add(name)
        out.append(name)
    return out


def effective_allowed_tools(allowed: list[str] | None) -> list[str]:
    """null/未设置 → 默认工具；[] → 不使用内置工具。"""
    if allowed is None:
        return list(DEFAULT_ALLOWED_TOOLS)
    if len(allowed) == 0:
        return []
    return normalize_allowed_tools(allowed) or []


def _reasoning_effort_enables_thinking(level: str) -> tuple[bool, bool]:
    if level == "off":
        return False, True
    if level in ("auto", "minimal", "low", "medium", "high", "xhigh", "max"):
        return True, True
    if level in ("none", "false", "disabled"):
        return False, True
    if level in ("true", "enabled", "default", "on"):
        return True, True
    return False, False


@dataclass
class StarterSuggestionConfig:
    enabled: bool = True
    mode: str = "hybrid"
    items: list[str] = field(default_factory=list)
    count: int = 6


@dataclass
class FollowUpSuggestionConfig:
    enabled: bool = False
    mode: str = "hybrid"
    count: int = 3
    model_id: str = ""
    additional_instruction: str = ""
    categories: list[str] = field(
        default_factory=lambda: ["clarify", "deepen", "action"]
    )
    max_context_turns: int = 2
    suppress_on_fallback: bool = True
    suppress_when_answer_asks_question: bool = True
    knowledge_fallback: bool = True
    allow_regenerate: bool = False


@dataclass
class QuestionSuggestionConfig:
    starters: StarterSuggestionConfig = field(default_factory=StarterSuggestionConfig)
    follow_ups: FollowUpSuggestionConfig = field(default_factory=FollowUpSuggestionConfig)

    def ensure_defaults(self) -> None:
        if not self.starters.mode:
            self.starters.mode = "hybrid"
        if self.starters.count <= 0:
            self.starters.count = 6
        if self.starters.items is None:
            self.starters.items = []
        if not self.follow_ups.mode:
            self.follow_ups.mode = "hybrid"
        if self.follow_ups.count <= 0:
            self.follow_ups.count = 3
        if self.follow_ups.max_context_turns <= 0:
            self.follow_ups.max_context_turns = 2
        if not self.follow_ups.categories:
            self.follow_ups.categories = ["clarify", "deepen", "action"]


@dataclass
class CustomAgentConfig:
    agent_mode: str = AGENT_MODE_QUICK_ANSWER
    agent_type: str = "custom"
    system_prompt: str = ""
    system_prompt_id: str = ""
    context_template: str = ""
    context_template_id: str = ""

    model_id: str = ""
    chat_model: str = ""  # 兼容旧字段
    rerank_model_id: str = ""
    temperature: float = 0.7
    max_completion_tokens: int = 0
    thinking: bool | None = None
    reasoning_effort: str = ""
    citation_enabled: bool | None = None

    max_iterations: int = 10
    llm_call_timeout: int = 0
    # None = 默认工具；[] = 不用内置工具
    allowed_tools: list[str] | None = None
    reflection_enabled: bool = False
    mcp_selection_mode: str = "none"
    mcp_services: list[str] = field(default_factory=list)
    mcp_auth_wait_timeout: int = 0
    access_level: str = ACCESS_AUTO_WRITE

    skills_selection_mode: str = "none"
    selected_skills: list[str] = field(default_factory=list)
    sandbox_config_id: str = ""

    kb_selection_mode: str = "all"
    knowledge_bases: list[str] = field(default_factory=list)
    retrieve_kb_only_when_mentioned: bool = False
    retain_retrieval_history: bool = False

    image_upload_enabled: bool = False
    vlm_model_id: str = ""
    image_storage_provider: str = ""
    audio_upload_enabled: bool = False
    asr_model_id: str = ""
    attachment_image_understanding: bool = False
    attachment_ocr_max_pages: int = 0
    attachment_parse_wait_timeout_sec: int = 0
    chat_parser_engine_rules: list[dict[str, Any]] = field(default_factory=list)
    supported_file_types: list[str] = field(default_factory=list)

    faq_priority_enabled: bool = False
    faq_direct_answer_threshold: float = 0.9
    faq_score_boost: float = 1.2

    web_search_enabled: bool = False
    web_search_provider_id: str = ""
    web_search_max_results: int = 5
    web_fetch_enabled: bool = False
    web_fetch_top_n: int = 3
    data_analysis_enabled: bool = False

    multi_turn_enabled: bool = False
    history_turns: int = 5
    memory_enabled: bool | None = None

    embedding_top_k: int = 10
    keyword_threshold: float = 0.3
    vector_threshold: float = 0.5
    rerank_top_k: int = 5
    rerank_threshold: float = 0.3  # 对齐官方 config.yaml / builtin_agents 默认 0.3

    enable_query_expansion: bool = False
    enable_rewrite: bool = False
    rewrite_prompt_system: str = ""
    rewrite_prompt_user: str = ""
    query_understand_model_id: str = ""
    fallback_strategy: str = "model"
    fallback_response: str = ""
    fallback_prompt: str = ""
    intent_prompts: dict[str, str] = field(default_factory=dict)

    question_suggestions: QuestionSuggestionConfig | None = None
    welcome_message: str = ""

    def ensure_defaults(self) -> "CustomAgentConfig":
        if self.question_suggestions is None:
            self.question_suggestions = QuestionSuggestionConfig()
        else:
            self.question_suggestions.ensure_defaults()
        if self.temperature < 0:
            self.temperature = 0.7
        if self.max_iterations == 0:
            self.max_iterations = 10
        if self.max_iterations < 0:
            self.max_iterations = UNLIMITED_MAX_ITERATIONS
        if self.web_search_max_results == 0:
            self.web_search_max_results = 5
        if self.history_turns == 0:
            self.history_turns = 5
        if self.embedding_top_k == 0:
            self.embedding_top_k = 10
        if self.keyword_threshold == 0:
            self.keyword_threshold = 0.3
        if self.vector_threshold == 0:
            self.vector_threshold = 0.5
        if self.rerank_top_k == 0:
            self.rerank_top_k = 5
        if not self.fallback_strategy:
            self.fallback_strategy = "model"
        # 官方 EnsureDefaults：仅 smart-reasoning 强制多轮；quick-answer 由 YAML/调用方设置
        if self.agent_mode == AGENT_MODE_SMART_REASONING:
            self.multi_turn_enabled = True
        if self.reasoning_effort:
            enabled, known = _reasoning_effort_enables_thinking(self.reasoning_effort)
            if known:
                self.thinking = enabled
        if self.thinking is None:
            self.thinking = False
        if self.citation_enabled is None:
            self.citation_enabled = True
        if self.allowed_tools is not None:
            self.allowed_tools = normalize_allowed_tools(self.allowed_tools)
        if not self.access_level:
            self.access_level = ACCESS_AUTO_WRITE
        if not self.mcp_selection_mode:
            self.mcp_selection_mode = "none"
        if not self.skills_selection_mode:
            self.skills_selection_mode = "none"
        if not self.kb_selection_mode:
            self.kb_selection_mode = "all"
        if not self.agent_mode:
            self.agent_mode = AGENT_MODE_QUICK_ANSWER
        return self

    def resolved_model_id(self) -> str:
        return (self.model_id or self.chat_model or "").strip()

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        # 保留 allowed_tools=null 语义
        if self.allowed_tools is None:
            d["allowed_tools"] = None
        return d

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> "CustomAgentConfig":
        data = dict(raw or {})
        # 区分「缺省/null」与「空列表」
        if "allowed_tools" not in data:
            allowed: list[str] | None = None
        elif data["allowed_tools"] is None:
            allowed = None
        else:
            allowed = list(data["allowed_tools"] or [])

        qs_raw = data.get("question_suggestions")
        qs = None
        if isinstance(qs_raw, dict):
            starters = qs_raw.get("starters") or {}
            follow = qs_raw.get("follow_ups") or {}
            qs = QuestionSuggestionConfig(
                starters=StarterSuggestionConfig(
                    enabled=bool(starters.get("enabled", True)),
                    mode=str(starters.get("mode") or "hybrid"),
                    items=list(starters.get("items") or []),
                    count=int(starters.get("count") or 6),
                ),
                follow_ups=FollowUpSuggestionConfig(
                    enabled=bool(follow.get("enabled", False)),
                    mode=str(follow.get("mode") or "hybrid"),
                    count=int(follow.get("count") or 3),
                    model_id=str(follow.get("model_id") or ""),
                    additional_instruction=str(follow.get("additional_instruction") or ""),
                    categories=list(follow.get("categories") or ["clarify", "deepen", "action"]),
                    max_context_turns=int(follow.get("max_context_turns") or 2),
                    suppress_on_fallback=bool(follow.get("suppress_on_fallback", True)),
                    suppress_when_answer_asks_question=bool(
                        follow.get("suppress_when_answer_asks_question", True)
                    ),
                    knowledge_fallback=bool(follow.get("knowledge_fallback", True)),
                    allow_regenerate=bool(follow.get("allow_regenerate", False)),
                ),
            )

        thinking = data.get("thinking")
        if thinking is not None:
            thinking = bool(thinking)
        citation = data.get("citation_enabled")
        if citation is not None:
            citation = bool(citation)
        memory = data.get("memory_enabled")
        if memory is not None:
            memory = bool(memory)

        cfg = cls(
            agent_mode=str(data.get("agent_mode") or AGENT_MODE_QUICK_ANSWER),
            agent_type=str(data.get("agent_type") or "custom"),
            system_prompt=str(data.get("system_prompt") or ""),
            system_prompt_id=str(data.get("system_prompt_id") or ""),
            context_template=str(data.get("context_template") or ""),
            context_template_id=str(data.get("context_template_id") or ""),
            model_id=str(data.get("model_id") or ""),
            chat_model=str(data.get("chat_model") or ""),
            rerank_model_id=str(data.get("rerank_model_id") or data.get("rerank_model") or ""),
            temperature=float(data.get("temperature") if data.get("temperature") is not None else 0.7),
            max_completion_tokens=int(data.get("max_completion_tokens") or 0),
            thinking=thinking,
            reasoning_effort=str(data.get("reasoning_effort") or ""),
            citation_enabled=citation,
            max_iterations=int(data.get("max_iterations") or 0),
            llm_call_timeout=int(data.get("llm_call_timeout") or 0),
            allowed_tools=allowed,
            reflection_enabled=bool(data.get("reflection_enabled") or False),
            mcp_selection_mode=str(data.get("mcp_selection_mode") or "none"),
            mcp_services=list(data.get("mcp_services") or []),
            mcp_auth_wait_timeout=int(data.get("mcp_auth_wait_timeout") or 0),
            access_level=str(data.get("access_level") or ACCESS_AUTO_WRITE),
            skills_selection_mode=str(data.get("skills_selection_mode") or "none"),
            selected_skills=list(data.get("selected_skills") or []),
            sandbox_config_id=str(data.get("sandbox_config_id") or ""),
            kb_selection_mode=str(data.get("kb_selection_mode") or "all"),
            knowledge_bases=list(data.get("knowledge_bases") or []),
            retrieve_kb_only_when_mentioned=bool(data.get("retrieve_kb_only_when_mentioned") or False),
            retain_retrieval_history=bool(data.get("retain_retrieval_history") or False),
            image_upload_enabled=bool(data.get("image_upload_enabled") or False),
            vlm_model_id=str(data.get("vlm_model_id") or ""),
            image_storage_provider=str(data.get("image_storage_provider") or ""),
            audio_upload_enabled=bool(data.get("audio_upload_enabled") or False),
            asr_model_id=str(data.get("asr_model_id") or ""),
            attachment_image_understanding=bool(data.get("attachment_image_understanding") or False),
            attachment_ocr_max_pages=int(data.get("attachment_ocr_max_pages") or 0),
            attachment_parse_wait_timeout_sec=int(data.get("attachment_parse_wait_timeout_sec") or 0),
            chat_parser_engine_rules=list(data.get("chat_parser_engine_rules") or []),
            supported_file_types=list(data.get("supported_file_types") or []),
            faq_priority_enabled=bool(data.get("faq_priority_enabled") or False),
            faq_direct_answer_threshold=float(data.get("faq_direct_answer_threshold") or 0.9),
            faq_score_boost=float(data.get("faq_score_boost") or 1.2),
            web_search_enabled=bool(data.get("web_search_enabled") or False),
            web_search_provider_id=str(data.get("web_search_provider_id") or ""),
            web_search_max_results=int(data.get("web_search_max_results") or 5),
            web_fetch_enabled=bool(data.get("web_fetch_enabled") or False),
            web_fetch_top_n=int(data.get("web_fetch_top_n") or 3),
            data_analysis_enabled=bool(data.get("data_analysis_enabled") or False),
            multi_turn_enabled=bool(data.get("multi_turn_enabled") or False),
            history_turns=int(data.get("history_turns") or 5),
            memory_enabled=memory,
            embedding_top_k=int(data.get("embedding_top_k") or 10),
            keyword_threshold=float(data.get("keyword_threshold") or 0.3),
            vector_threshold=float(data.get("vector_threshold") or 0.5),
            rerank_top_k=int(data.get("rerank_top_k") or 5),
            rerank_threshold=float(
                data["rerank_threshold"]
                if data.get("rerank_threshold") is not None
                else 0.3
            ),
            enable_query_expansion=bool(data.get("enable_query_expansion") or False),
            enable_rewrite=bool(data.get("enable_rewrite") or False),
            rewrite_prompt_system=str(data.get("rewrite_prompt_system") or ""),
            rewrite_prompt_user=str(data.get("rewrite_prompt_user") or ""),
            query_understand_model_id=str(data.get("query_understand_model_id") or ""),
            fallback_strategy=str(data.get("fallback_strategy") or "model"),
            fallback_response=str(data.get("fallback_response") or ""),
            fallback_prompt=str(data.get("fallback_prompt") or ""),
            intent_prompts=dict(data.get("intent_prompts") or {}),
            question_suggestions=qs,
            welcome_message=str(data.get("welcome_message") or ""),
        )
        return cfg.ensure_defaults()


def ensure_defaults(config: dict[str, Any] | CustomAgentConfig | None) -> dict[str, Any]:
    """对 dict/对象做 EnsureDefaults，返回可落库的 dict。"""
    if isinstance(config, CustomAgentConfig):
        return config.ensure_defaults().to_dict()
    return CustomAgentConfig.from_dict(config).to_dict()


@dataclass
class ToolSpec:
    name: str
    label: str = ""
    description: str = ""
    group: str = "rag"
    danger: bool = False
    requirement: dict[str, Any] = field(default_factory=dict)
    kind: str = "read"  # read | write

    def to_catalog_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "label": self.label or self.name,
            "description": self.description,
            "group": self.group,
            "danger": self.danger,
            "requirement": self.requirement or {},
        }


@dataclass
class ToolResult:
    success: bool = True
    output: str = ""
    data: Any = None
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "success": self.success,
            "output": self.output,
            "data": self.data,
            "error": self.error,
        }


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict[str, Any] = field(default_factory=dict)
    result: ToolResult | None = None
    duration: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "args": self.args,
            "result": self.result.to_dict() if self.result else None,
            "duration": self.duration,
        }


@dataclass
class AgentStep:
    iteration: int = 0
    thought: str = ""
    progress: str = ""
    progress_event_id: str = ""
    reasoning_content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    intermediate_answer: bool = False
    truncated: bool = False
    timestamp: str = ""

    def __post_init__(self) -> None:
        if not self.timestamp:
            self.timestamp = datetime.now(timezone.utc).isoformat()

    def to_dict(self) -> dict[str, Any]:
        return {
            "iteration": self.iteration,
            "thought": self.thought,
            "progress": self.progress,
            "progress_event_id": self.progress_event_id,
            "reasoning_content": self.reasoning_content,
            "tool_calls": [tc.to_dict() for tc in self.tool_calls],
            "intermediate_answer": self.intermediate_answer,
            "truncated": self.truncated,
            "timestamp": self.timestamp,
        }


@dataclass
class AgentState:
    current_round: int = 0
    round_steps: list[AgentStep] = field(default_factory=list)
    is_complete: bool = False
    final_answer: str = ""
    knowledge_refs: list[dict[str, Any]] = field(default_factory=list)
    suspended: bool = False
    pending_prompt_id: str = ""
    pending_action_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "current_round": self.current_round,
            "round_steps": [s.to_dict() for s in self.round_steps],
            "is_complete": self.is_complete,
            "final_answer": self.final_answer,
            "knowledge_refs": list(self.knowledge_refs),
            "suspended": self.suspended,
            "pending_prompt_id": self.pending_prompt_id,
            "pending_action_id": self.pending_action_id,
        }


def merge_config(base: dict[str, Any], patch: dict[str, Any] | None) -> dict[str, Any]:
    out = deepcopy(base or {})
    for k, v in (patch or {}).items():
        out[k] = v
    return ensure_defaults(out)
