"""对照 WeKnora internal/types/chat_manage.go + EventType。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from weknora.types.search_scope import SearchTarget


class EventType:
    LOAD_HISTORY = "load_history"
    MEMORY_RECALL = "memory_recall"
    QUERY_UNDERSTAND = "query_understand"
    CHUNK_SEARCH = "chunk_search"
    CHUNK_SEARCH_PARALLEL = "chunk_search_parallel"
    ENTITY_SEARCH = "entity_search"
    CHUNK_RERANK = "chunk_rerank"
    WEB_FETCH = "web_fetch"
    CHUNK_MERGE = "chunk_merge"
    FILTER_TOP_K = "filter_top_k"
    DATA_ANALYSIS = "data_analysis"
    INTO_CHAT_MESSAGE = "into_chat_message"
    CHAT_COMPLETION_STREAM = "chat_completion_stream"


# 对照 types.QueryIntent
INTENT_KB_SEARCH = "kb_search"
INTENT_WEB_SEARCH = "web_search"
INTENT_GREETING = "greeting"
INTENT_CHITCHAT = "chitchat"
INTENT_FOLLOW_UP = "follow_up"
INTENT_IMAGE_ONLY = "image_only"
INTENT_DOC_ONLY = "doc_only"
INTENT_SUMMARIZE = "summarize"
INTENT_CLARIFICATION = "clarification"

_KNOWN_INTENTS = {
    INTENT_KB_SEARCH,
    INTENT_WEB_SEARCH,
    INTENT_GREETING,
    INTENT_CHITCHAT,
    INTENT_FOLLOW_UP,
    INTENT_IMAGE_ONLY,
    INTENT_DOC_ONLY,
    INTENT_SUMMARIZE,
    INTENT_CLARIFICATION,
}


def normalize_query_intent(raw: str) -> str:
    """对照 NormalizeQueryIntent：未知标签变空串（空串仍会检索）。"""
    label = (raw or "").strip().lower().replace("-", "_").replace(" ", "_")
    if label in _KNOWN_INTENTS:
        return label
    return ""


def intent_needs_kb_retrieval(intent: str) -> bool:
    """对照 QueryIntent.NeedsKBRetrieval：空意图默认要检索。"""
    if intent in (INTENT_KB_SEARCH, INTENT_CLARIFICATION, ""):
        return True
    return False


@dataclass
class SummaryConfig:
    prompt: str = ""
    context_template: str = ""
    temperature: float = 0.7
    no_match_prefix: str = ""
    max_completion_tokens: int = 0
    thinking: bool | None = None
    reasoning_effort: str = ""


@dataclass
class ChatManage:
    """流水线状态：对照 PipelineRequest + PipelineState。"""

    query: str = ""
    rewrite_query: str = ""
    session_id: str = ""
    knowledge_base_ids: list[str] = field(default_factory=list)
    knowledge_ids: list[str] = field(default_factory=list)
    search_targets: list[SearchTarget] = field(default_factory=list)
    vector_threshold: float = 0.5
    keyword_threshold: float = 0.3
    embedding_top_k: int = 10
    rerank_model_id: str = ""
    rerank_top_k: int = 5
    rerank_threshold: float = 0.3
    chat_model_id: str = ""
    summary_config: SummaryConfig = field(default_factory=SummaryConfig)
    fallback_strategy: str = "model"
    fallback_response: str = "Sorry, I am unable to answer this question."
    fallback_prompt: str = ""
    system_prompt: str = ""
    temperature: float = 0.7
    max_completion_tokens: int = 0
    enable_query_expansion: bool = False
    enable_rewrite: bool = True
    web_search_enabled: bool = False
    web_search_provider_id: str = ""
    web_search_max_results: int = 0
    web_fetch_enabled: bool = False
    web_fetch_top_n: int = 3
    data_analysis_enabled: bool = False
    max_rounds: int = 0
    parent_slot_aggregation: bool = False
    disable_keywords_match: bool = False
    disable_vector_match: bool = False
    query_image: bytes | None = None
    query_image_media_type: str = ""
    cancelled: bool = False
    cancel_check: Any = None
    assistant_message_id: str = ""
    user_message_id: str = ""
    retrieval_cuts: list[dict[str, Any]] = field(default_factory=list)

    search_result: list[dict[str, Any]] = field(default_factory=list)
    rerank_result: list[dict[str, Any]] = field(default_factory=list)
    merge_result: list[dict[str, Any]] = field(default_factory=list)
    entity: list[str] = field(default_factory=list)
    entity_kb_ids: list[str] = field(default_factory=list)
    graph_result: dict[str, Any] | None = None
    history: list[dict[str, Any]] = field(default_factory=list)
    history_loaded: bool = False
    memory_prompt: str = ""
    used_memories: list[Any] = field(default_factory=list)
    user_content: str = ""
    chat_messages: list[dict[str, str]] = field(default_factory=list)
    chat_response: str = ""
    is_fallback: bool = False
    final_refs: list[dict[str, Any]] = field(default_factory=list)
    intent: str = ""
    system_prompt_override: str = ""
    intent_prompts: dict[str, str] = field(default_factory=dict)
    data_analysis_failure: dict[str, str] | None = None
    rendered_contexts: str = ""
    language: str = ""
    image_description: str = ""
    images: list[Any] = field(default_factory=list)
    context_images: list[Any] = field(default_factory=list)
    context_image_chunk_ids: list[str] = field(default_factory=list)
    quoted_context: str = ""
    attachments: list[Any] = field(default_factory=list)
    chat_model_supports_vision: bool = False
    vlm_model_id: str = ""
    query_understand_model_id: str = ""
    rewrite_prompt_system: str = ""
    rewrite_prompt_user: str = ""
    faq_priority_enabled: bool = False
    faq_score_boost: float = 1.2
    faq_direct_answer_threshold: float = 0.9
    rerank_diagnostics: dict[str, Any] | None = None
    context_template_id: str = ""
    citation_enabled: bool | None = None
    # 流式：EventBus 或回调；对照官方 EventBus 发 answer
    event_bus: Any = None
    token_sink: Any = None

    def clone(self) -> "ChatManage":
        """对照 ChatManage.Clone：深拷贝可变列表，避免并行检索互相踩。"""
        from copy import deepcopy

        return ChatManage(
            query=self.query,
            rewrite_query=self.rewrite_query,
            session_id=self.session_id,
            knowledge_base_ids=list(self.knowledge_base_ids),
            knowledge_ids=list(self.knowledge_ids),
            search_targets=list(self.search_targets),
            vector_threshold=self.vector_threshold,
            keyword_threshold=self.keyword_threshold,
            embedding_top_k=self.embedding_top_k,
            rerank_model_id=self.rerank_model_id,
            rerank_top_k=self.rerank_top_k,
            rerank_threshold=self.rerank_threshold,
            chat_model_id=self.chat_model_id,
            summary_config=SummaryConfig(
                prompt=self.summary_config.prompt,
                context_template=self.summary_config.context_template,
                temperature=self.summary_config.temperature,
                no_match_prefix=self.summary_config.no_match_prefix,
                max_completion_tokens=self.summary_config.max_completion_tokens,
                thinking=self.summary_config.thinking,
                reasoning_effort=self.summary_config.reasoning_effort,
            ),
            fallback_strategy=self.fallback_strategy,
            fallback_response=self.fallback_response,
            fallback_prompt=self.fallback_prompt,
            system_prompt=self.system_prompt,
            temperature=self.temperature,
            max_completion_tokens=self.max_completion_tokens,
            enable_query_expansion=self.enable_query_expansion,
            enable_rewrite=self.enable_rewrite,
            web_search_enabled=self.web_search_enabled,
            web_search_provider_id=self.web_search_provider_id,
            web_search_max_results=self.web_search_max_results,
            web_fetch_enabled=self.web_fetch_enabled,
            web_fetch_top_n=self.web_fetch_top_n,
            data_analysis_enabled=self.data_analysis_enabled,
            max_rounds=self.max_rounds,
            parent_slot_aggregation=self.parent_slot_aggregation,
            disable_keywords_match=self.disable_keywords_match,
            disable_vector_match=self.disable_vector_match,
            query_image=self.query_image,
            query_image_media_type=self.query_image_media_type,
            cancelled=self.cancelled,
            cancel_check=self.cancel_check,
            assistant_message_id=self.assistant_message_id,
            user_message_id=self.user_message_id,
            retrieval_cuts=list(self.retrieval_cuts),
            search_result=deepcopy(self.search_result),
            rerank_result=deepcopy(self.rerank_result),
            merge_result=deepcopy(self.merge_result),
            entity=list(self.entity),
            entity_kb_ids=list(self.entity_kb_ids),
            graph_result=deepcopy(self.graph_result) if self.graph_result else None,
            history=deepcopy(self.history),
            history_loaded=self.history_loaded,
            memory_prompt=self.memory_prompt,
            used_memories=list(self.used_memories),
            user_content=self.user_content,
            chat_messages=deepcopy(self.chat_messages),
            chat_response=self.chat_response,
            is_fallback=self.is_fallback,
            final_refs=deepcopy(self.final_refs),
            intent=self.intent,
            system_prompt_override=self.system_prompt_override,
            intent_prompts=dict(self.intent_prompts),
            data_analysis_failure=dict(self.data_analysis_failure)
            if self.data_analysis_failure
            else None,
            rendered_contexts=self.rendered_contexts,
            language=self.language,
            image_description=self.image_description,
            images=list(self.images),
            context_images=list(self.context_images),
            context_image_chunk_ids=list(self.context_image_chunk_ids),
            quoted_context=self.quoted_context,
            attachments=list(self.attachments),
            chat_model_supports_vision=self.chat_model_supports_vision,
            vlm_model_id=self.vlm_model_id,
            query_understand_model_id=self.query_understand_model_id,
            rewrite_prompt_system=self.rewrite_prompt_system,
            rewrite_prompt_user=self.rewrite_prompt_user,
            faq_priority_enabled=self.faq_priority_enabled,
            faq_score_boost=self.faq_score_boost,
            faq_direct_answer_threshold=self.faq_direct_answer_threshold,
            rerank_diagnostics=dict(self.rerank_diagnostics) if self.rerank_diagnostics else None,
            context_template_id=self.context_template_id,
            citation_enabled=self.citation_enabled,
        )

    def CitationsEnabled(self) -> bool:
        """对照 PipelineRequest.CitationsEnabled：未设置时默认开。"""
        return self.citation_enabled is None or bool(self.citation_enabled)

    def needs_retrieval(self) -> bool:
        """对照 ChatManage.NeedsRetrieval：按意图决定是否跑检索阶段。"""
        if self.intent == INTENT_WEB_SEARCH:
            return bool(self.web_search_enabled)
        return intent_needs_kb_retrieval(self.intent)

    def record_retrieval_cut(self, stage: str, candidates: int) -> None:
        """对照 ChatManage.RecordRetrievalCut：只记第一次截断。"""
        if candidates <= 0:
            return
        if self.retrieval_cuts:
            return
        self.retrieval_cuts.append({"stage": stage, "candidates": candidates, "before": candidates})

    def effective_refs(self) -> list[dict[str, Any]]:
        if self.merge_result:
            return list(self.merge_result)
        if self.rerank_result:
            return list(self.rerank_result)
        return list(self.search_result)
