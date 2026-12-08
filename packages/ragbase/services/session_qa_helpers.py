"""对照 Ragbase session_qa_helpers.applyAgentOverridesToChatManage。"""

from __future__ import annotations

from typing import Any

from ragbase.agent.types import CustomAgentConfig
from ragbase.chat_pipeline.types import ChatManage, SummaryConfig
from ragbase.config.conversation import ConversationConfig, load_conversation_config
from ragbase.config.prompt_templates import DEFAULT_CONTEXT_TEMPLATE


def chat_manage_from_conversation(
    *,
    query: str,
    knowledge_base_ids: list[str],
    knowledge_ids: list[str] | None = None,
    session_id: str = "",
    chat_model_id: str = "",
    conv: ConversationConfig | None = None,
) -> ChatManage:
    """先用 conversation 配置建 ChatManage（对照 KnowledgeQA 入口）。"""
    c = conv or load_conversation_config()
    strategy = (c.fallback_strategy or "").strip() or "fixed"
    return ChatManage(
        query=query,
        rewrite_query=query,
        session_id=session_id,
        knowledge_base_ids=[str(x) for x in knowledge_base_ids if x],
        knowledge_ids=[str(x) for x in (knowledge_ids or []) if x],
        vector_threshold=float(c.vector_threshold),
        keyword_threshold=float(c.keyword_threshold),
        embedding_top_k=int(c.embedding_top_k),
        rerank_top_k=int(c.rerank_top_k),
        rerank_threshold=float(c.rerank_threshold),
        chat_model_id=chat_model_id,
        summary_config=SummaryConfig(
            prompt=c.summary.prompt,
            context_template=c.summary.context_template or DEFAULT_CONTEXT_TEMPLATE,
            temperature=float(c.summary.temperature),
            no_match_prefix=c.summary.no_match_prefix,
            max_completion_tokens=int(c.summary.max_completion_tokens),
        ),
        context_template_id=getattr(c.summary, "context_template_id", "")
        or "default_context",
        fallback_strategy=strategy,
        fallback_response=c.fallback_response
        or "Sorry, I am unable to answer this question.",
        fallback_prompt=c.fallback_prompt or "",
        rewrite_prompt_system=c.rewrite_prompt_system or "",
        rewrite_prompt_user=c.rewrite_prompt_user or "",
        temperature=float(c.summary.temperature),
        max_completion_tokens=int(c.summary.max_completion_tokens),
        enable_query_expansion=bool(c.enable_query_expansion),
        enable_rewrite=bool(c.enable_rewrite),
        max_rounds=int(c.max_rounds),
    )


def apply_agent_overrides_to_chat_manage(
    cm: ChatManage,
    agent: CustomAgentConfig | None,
) -> ChatManage:
    """对照 applyAgentOverridesToChatManage：>0 / 非空才覆盖。"""
    if agent is None:
        return cm
    agent.ensure_defaults()

    if agent.system_prompt:
        cm.summary_config.prompt = agent.system_prompt
        cm.system_prompt = agent.system_prompt
    if agent.context_template:
        cm.summary_config.context_template = agent.context_template
    if getattr(agent, "context_template_id", None):
        cm.context_template_id = str(agent.context_template_id or "")
        if not agent.context_template:
            from ragbase.config.prompt_templates import resolve_context_template

            cm.summary_config.context_template = resolve_context_template(
                template_id=cm.context_template_id
            )
    cm.faq_priority_enabled = bool(agent.faq_priority_enabled)
    cm.faq_score_boost = float(getattr(agent, "faq_score_boost", 0) or 1.2)
    cm.faq_direct_answer_threshold = float(agent.faq_direct_answer_threshold or 0.9)
    if getattr(agent, "vlm_model_id", None):
        cm.vlm_model_id = str(agent.vlm_model_id or "")
    if getattr(agent, "query_understand_model_id", None):
        cm.query_understand_model_id = str(agent.query_understand_model_id or "")
    if getattr(agent, "image_upload_enabled", False) and cm.vlm_model_id:
        # 有 VLM 时，查询理解可走视觉路径；聊天是否原生看图仍看模型能力
        cm.chat_model_supports_vision = bool(cm.chat_model_supports_vision)
    if getattr(agent, "rewrite_prompt_system", None):
        cm.rewrite_prompt_system = str(agent.rewrite_prompt_system or "")
    if getattr(agent, "rewrite_prompt_user", None):
        cm.rewrite_prompt_user = str(agent.rewrite_prompt_user or "")
    # conversation 已回填的改写模板：智能体未覆盖时沿用
    if not cm.rewrite_prompt_system or not cm.rewrite_prompt_user:
        try:
            from ragbase.config.conversation import load_conversation_config

            conv = load_conversation_config()
            if not cm.rewrite_prompt_system:
                cm.rewrite_prompt_system = conv.rewrite_prompt_system or ""
            if not cm.rewrite_prompt_user:
                cm.rewrite_prompt_user = conv.rewrite_prompt_user or ""
        except Exception:
            pass
    if agent.temperature >= 0:
        cm.summary_config.temperature = agent.temperature
        cm.temperature = agent.temperature
    if agent.max_completion_tokens > 0:
        cm.summary_config.max_completion_tokens = agent.max_completion_tokens
        cm.max_completion_tokens = agent.max_completion_tokens

    # 官方：智能体 thinking / reasoning_effort 全量接管（EnsureDefaults 后非空）
    cm.summary_config.thinking = agent.thinking
    cm.summary_config.reasoning_effort = str(agent.reasoning_effort or "")
    cm.citation_enabled = agent.citation_enabled

    if agent.embedding_top_k > 0:
        cm.embedding_top_k = agent.embedding_top_k
    if agent.keyword_threshold > 0:
        cm.keyword_threshold = agent.keyword_threshold
    if agent.vector_threshold > 0:
        cm.vector_threshold = agent.vector_threshold
    if agent.rerank_top_k > 0:
        cm.rerank_top_k = agent.rerank_top_k
    # 官方：RerankThreshold 直接覆盖（含 0）
    cm.rerank_threshold = float(agent.rerank_threshold)
    if agent.rerank_model_id:
        cm.rerank_model_id = agent.rerank_model_id

    cm.enable_query_expansion = bool(agent.enable_query_expansion)
    cm.enable_rewrite = bool(agent.enable_rewrite)

    # 官方：WebSearchEnabled / WebFetch* 在入口 resolve，不在此处覆盖开关
    if int(agent.web_search_max_results or 0) > 0:
        cm.web_search_max_results = int(agent.web_search_max_results)
    cm.data_analysis_enabled = bool(agent.data_analysis_enabled)
    if getattr(agent, "intent_prompts", None):
        cm.intent_prompts = dict(agent.intent_prompts or {})
    if getattr(agent, "rewrite_prompt_system", None):
        pass  # 改写提示由 query_understand 后续接 conversation/agent 字段

    if agent.fallback_strategy:
        cm.fallback_strategy = agent.fallback_strategy
    if agent.fallback_response:
        cm.fallback_response = agent.fallback_response
    if agent.fallback_prompt:
        cm.fallback_prompt = agent.fallback_prompt

    if agent.history_turns > 0:
        cm.max_rounds = agent.history_turns
    if not agent.multi_turn_enabled:
        cm.max_rounds = 0

    mid = agent.resolved_model_id()
    if mid:
        cm.chat_model_id = mid
    return cm


BUILTIN_WIKI_FIXER_ID = "builtin-wiki-fixer"
BUILTIN_RAGBASE_ASSISTANT_ID = "builtin-ragbase-assistant"

_REASONING_LADDER = ("minimal", "low", "medium", "high", "xhigh", "max")
_ALL_REASONING_EFFORTS = ("off", "auto", *_REASONING_LADDER)


def parse_reasoning_effort(value: str | None) -> tuple[str, bool]:
    """对照 api.ParseReasoningEffort：空串表示未设置。"""
    s = str(value or "").strip()
    if not s:
        return "", True
    if s in _ALL_REASONING_EFFORTS:
        return s, True
    if s in ("none", "false", "disabled"):
        return "off", True
    if s in ("true", "enabled", "default", "on"):
        return "auto", True
    return "", False


def apply_request_reasoning_effort(
    override: str | None,
    summary: SummaryConfig,
) -> SummaryConfig:
    """
    对照 applyRequestReasoningEffort：只改运行时，不改已存智能体。
    空请求保留分级默认与旧 Thinking 布尔。
    """
    level, ok = parse_reasoning_effort(override)
    if not ok or level == "":
        return summary
    summary.thinking = level != "off"
    summary.reasoning_effort = level
    return summary


def apply_agent_memory_preference(enabled: bool | None) -> None:
    """对照 ApplyAgentMemoryPreference：显式关闭时标记本请求禁用记忆。"""
    from ragbase.types.memory import apply_agent_memory_preference as _apply

    _apply(enabled)


DEFAULT_WEB_SEARCH_MAX_RESULTS = 10


def resolve_web_search_enabled(
    *,
    request_enabled: bool = False,
    agent: CustomAgentConfig | None = None,
) -> bool:
    """
    对照 resolveWebSearchEnabled：
    有智能体时必须智能体也开联网，请求开关不能单独打开。
    """
    if agent is not None:
        return bool(agent.web_search_enabled) and bool(request_enabled)
    return bool(request_enabled)


def resolve_web_fetch_enabled(agent: CustomAgentConfig | None = None) -> bool:
    """对照 resolveWebFetchEnabled：无智能体默认关。"""
    if agent is None:
        return False
    return bool(agent.web_fetch_enabled)


def resolve_web_fetch_top_n(agent: CustomAgentConfig | None = None) -> int:
    """对照 resolveWebFetchTopN：默认 3。"""
    if agent is not None and int(agent.web_fetch_top_n or 0) > 0:
        return int(agent.web_fetch_top_n)
    return 3


def resolve_web_search_max_results(
    *,
    agent: CustomAgentConfig | None = None,
    tenant_max_results: int | None = None,
) -> int:
    """对照 resolveWebSearchMaxResults：智能体 > 租户 > 默认 10。"""
    if agent is not None and int(agent.web_search_max_results or 0) > 0:
        return int(agent.web_search_max_results)
    if tenant_max_results is not None and int(tenant_max_results) > 0:
        return int(tenant_max_results)
    return DEFAULT_WEB_SEARCH_MAX_RESULTS


def resolve_web_search_provider_id(
    *,
    agent: CustomAgentConfig | None = None,
    tenant_default_provider_id: str = "",
) -> str:
    """对照 resolveWebSearchProviderID：智能体 > 租户默认。"""
    if agent is not None and str(agent.web_search_provider_id or "").strip():
        return str(agent.web_search_provider_id).strip()
    return str(tenant_default_provider_id or "").strip()


def resolve_retrieval_tenant_id(
    *,
    session_tenant_id: int = 1,
    agent_tenant_id: int = 0,
    context_tenant_id: int | None = None,
) -> int:
    """对照 resolveRetrievalTenantID：智能体租户 > 上下文租户 > 会话租户。"""
    if int(agent_tenant_id or 0) != 0:
        return int(agent_tenant_id)
    if context_tenant_id is not None and int(context_tenant_id) != 0:
        return int(context_tenant_id)
    return int(session_tenant_id or 1)


def resolve_chat_model_supports_vision(
    *,
    session=None,
    chat_model_id: str = "",
    chat_model_tenant_id: int | None = None,
) -> bool:
    """对照入口：从聊天模型 parameters.supports_vision 读取。"""
    if not chat_model_id or session is None:
        return False
    try:
        from ragbase.services.model import ModelService

        row = ModelService(session).GetModelByID(chat_model_id)
    except Exception:
        return False
    params = getattr(row, "parameters", None) or {}
    if isinstance(params, dict):
        return bool(params.get("supports_vision"))
    return False


def uses_workspace_model_fallback(
    *,
    agent_id: str = "",
    is_builtin: bool = False,
) -> bool:
    """对照 UsesWorkspaceModelFallback：内置智能体可回退到 KB/系统模型。"""
    return bool(is_builtin) and agent_id in {
        BUILTIN_WIKI_FIXER_ID,
        BUILTIN_RAGBASE_ASSISTANT_ID,
    }


def restrict_tag_scopes_to_agent_scope(
    agent: CustomAgentConfig | None,
    *,
    session_tenant_id: int = 0,
    agent_tenant_id: int = 0,
    tag_scopes: list[dict[str, Any]] | None,
    session=None,
    list_own_kb_ids=None,
    list_shared_kb_ids=None,
) -> list[dict[str, Any]]:
    """对照 restrictTagScopesToAgentScope：共享智能体时过滤 @ 标签范围。"""
    scopes = list(tag_scopes or [])
    if not scopes:
        return []
    is_shared = (
        agent is not None
        and int(session_tenant_id or 0) != 0
        and int(agent_tenant_id or 0) != 0
        and int(session_tenant_id) != int(agent_tenant_id)
    )
    if not is_shared:
        return scopes
    allowed = set(
        resolve_knowledge_bases_from_agent(
            agent,
            session=session,
            agent_tenant_id=agent_tenant_id,
            session_tenant_id=session_tenant_id,
            list_own_kb_ids=list_own_kb_ids,
            list_shared_kb_ids=list_shared_kb_ids,
        )
    )
    out: list[dict[str, Any]] = []
    for scope in scopes:
        kb_id = str((scope or {}).get("knowledge_base_id") or "")
        if kb_id in allowed:
            out.append(scope)
    return out


def resolve_knowledge_bases_from_agent(
    agent: CustomAgentConfig | None,
    *,
    session=None,
    agent_tenant_id: int = 0,
    session_tenant_id: int = 0,
    list_own_kb_ids=None,
    list_shared_kb_ids=None,
) -> list[str]:
    """对照 resolveKnowledgeBasesFromAgent。"""
    if agent is None:
        return []
    agent.ensure_defaults()
    mode = (agent.kb_selection_mode or "").strip() or "all"
    if mode == "none":
        return []
    if mode == "selected" or (mode != "all" and agent.knowledge_bases):
        return [str(x) for x in (agent.knowledge_bases or []) if x]
    if mode != "all":
        return [str(x) for x in (agent.knowledge_bases or []) if x]

    # KBSelectionMode=all
    if list_own_kb_ids is not None:
        own = [str(x) for x in list_own_kb_ids() if x]
    elif session is not None:
        from ragbase.services.knowledge_base import KnowledgeBaseService

        tid = int(agent_tenant_id or session_tenant_id or 1)
        own = [kb.id for kb in KnowledgeBaseService(session).ListKnowledgeBases(tid)]
    else:
        own = []

    seen = set(own)
    out = list(own)
    is_shared_agent = (
        int(session_tenant_id or 0) != 0
        and int(agent_tenant_id or 0) != 0
        and int(session_tenant_id) != int(agent_tenant_id)
    )
    if not is_shared_agent:
        shared: list[str] = []
        if list_shared_kb_ids is not None:
            shared = [str(x) for x in list_shared_kb_ids() if x]
        elif session is not None:
            from ragbase.services.kb_share import KBShareService
            from ragbase.types.caller_context import caller_from_context
            from ragbase.types.tenant_roles import TENANT_ROLE_OWNER

            caller = caller_from_context()
            role = caller.role or TENANT_ROLE_OWNER
            tid = int(session_tenant_id or caller.tenant_id or 1)
            shared = [
                info.knowledge_base.id
                for info in KBShareService(session).ListSharedKnowledgeBases(tid, role)
                if info.knowledge_base is not None
            ]
        for kid in shared:
            if kid not in seen:
                seen.add(kid)
                out.append(kid)
    return out


def resolve_knowledge_bases(
    *,
    knowledge_base_ids: list[str] | None = None,
    knowledge_ids: list[str] | None = None,
    tag_scopes: list[dict] | None = None,
    agent: CustomAgentConfig | None = None,
    session=None,
    agent_tenant_id: int = 0,
    session_tenant_id: int = 0,
    question_origin_kb_id: str = "",
    list_own_kb_ids=None,
    list_shared_kb_ids=None,
) -> tuple[list[str], list[str]]:
    """
    对照 resolveKnowledgeBases：
    显式 @mention > RetrieveKBOnlyWhenMentioned > 智能体 KBSelectionMode。
    """
    kb_ids = [str(x) for x in (knowledge_base_ids or []) if x]
    kn_ids = [str(x) for x in (knowledge_ids or []) if x]
    requested = list(kb_ids)
    has_explicit = bool(kb_ids or kn_ids or tag_scopes)

    if has_explicit:
        # 共享智能体时限制 mention 范围
        if (
            agent is not None
            and int(session_tenant_id or 0) != 0
            and int(agent_tenant_id or 0) != 0
            and int(session_tenant_id) != int(agent_tenant_id)
        ):
            allowed = set(
                resolve_knowledge_bases_from_agent(
                    agent,
                    session=session,
                    agent_tenant_id=agent_tenant_id,
                    session_tenant_id=session_tenant_id,
                    list_own_kb_ids=list_own_kb_ids,
                    list_shared_kb_ids=list_shared_kb_ids,
                )
            )
            kb_ids = [x for x in kb_ids if x in allowed]
            if isinstance(tag_scopes, list):
                filtered = restrict_tag_scopes_to_agent_scope(
                    agent,
                    session_tenant_id=session_tenant_id,
                    agent_tenant_id=agent_tenant_id,
                    tag_scopes=tag_scopes,
                    session=session,
                    list_own_kb_ids=list_own_kb_ids,
                    list_shared_kb_ids=list_shared_kb_ids,
                )
                tag_scopes.clear()
                tag_scopes.extend(filtered)
            # knowledge_ids 无 KB 绑定信息时暂不过滤（后续按文档归属补）
    elif agent is not None and agent.retrieve_kb_only_when_mentioned:
        kb_ids = []
        kn_ids = []
        anchor = (question_origin_kb_id or "").strip()
        if anchor:
            allowed = resolve_knowledge_bases_from_agent(
                agent,
                session=session,
                agent_tenant_id=agent_tenant_id,
                session_tenant_id=session_tenant_id,
                list_own_kb_ids=list_own_kb_ids,
                list_shared_kb_ids=list_shared_kb_ids,
            )
            if anchor in allowed:
                kb_ids = [anchor]
    elif agent is not None:
        kb_ids = resolve_knowledge_bases_from_agent(
            agent,
            session=session,
            agent_tenant_id=agent_tenant_id,
            session_tenant_id=session_tenant_id,
            list_own_kb_ids=list_own_kb_ids,
            list_shared_kb_ids=list_shared_kb_ids,
        )

    from ragbase.types.caller_context import (
        authorize_tenant_api_key_knowledge_targets,
        filter_knowledge_bases_for_tenant_api_key_scope,
    )

    authorize_tenant_api_key_knowledge_targets(requested, knowledge_ids)
    kb_ids = filter_knowledge_bases_for_tenant_api_key_scope(requested, kb_ids)
    return kb_ids, kn_ids


def resolve_chat_model_id(
    *,
    session=None,
    agent: CustomAgentConfig | None = None,
    summary_model_id: str = "",
    knowledge_base_ids: list[str] | None = None,
    knowledge_ids: list[str] | None = None,
    tenant_id: int = 1,
    agent_id: str = "",
    is_builtin: bool = False,
    shared_agent_read_only: bool = False,
) -> tuple[str, int]:
    """
    对照 resolveChatModelID：请求覆盖 → 智能体 model_id → KB/系统回退。
    返回 (model_id, execution_tenant_id)。
    """
    from ragbase.services.model import ModelService

    def _is_chat_model(row) -> bool:
        if row is None:
            return False
        mtype = str(getattr(row, "type", "") or "").lower()
        return mtype in ("knowledgeqa", "chat", "")

    if session is not None:
        # 对话入口可能未先打 /models；按 id 补齐 local-*，避免内置智能体找不到模型
        ModelService(session).EnsureSeedBuiltins(int(tenant_id))

    if shared_agent_read_only:
        summary_model_id = ""

    configured = ""
    if agent is not None:
        configured = agent.resolved_model_id()
        if not configured and not uses_workspace_model_fallback(
            agent_id=agent_id, is_builtin=is_builtin
        ):
            raise ValueError(
                f"chat model is not configured: please set model_id on agent {agent_id or 'unknown'}"
            )
        if configured and session is not None:
            try:
                row = ModelService(session).GetModelByID(configured)
            except ValueError as exc:
                raise ValueError(
                    f"configured chat model {configured} is unavailable for agent {agent_id or 'unknown'}"
                ) from exc
            if not _is_chat_model(row):
                raise ValueError(
                    f"configured chat model {configured} is unavailable for agent {agent_id or 'unknown'}"
                )

    override = (summary_model_id or "").strip()
    if override and session is not None:
        try:
            row = ModelService(session).GetModelByID(override)
        except ValueError:
            row = None
        if _is_chat_model(row):
            return override, int(tenant_id)
    elif override:
        return override, int(tenant_id)

    if configured:
        return configured, int(tenant_id)

    # KB / 系统回退
    kb_ids = [str(x) for x in (knowledge_base_ids or []) if x]
    if session is None:
        return "", int(tenant_id)

    from ragbase.services.knowledge_base import KnowledgeBaseService

    kb_svc = KnowledgeBaseService(session)
    first_summary = ""
    first_tenant = int(tenant_id)
    for kid in kb_ids:
        try:
            kb = kb_svc.GetKnowledgeBase(kid)
        except Exception:
            continue
        sum_id = str(getattr(kb, "summary_model_id", "") or "").strip()
        kb_tenant = int(getattr(kb, "tenant_id", tenant_id) or tenant_id)
        if not first_summary and sum_id:
            first_summary = sum_id
            first_tenant = kb_tenant
        if not sum_id:
            continue
        try:
            row = ModelService(session).GetModelByID(sum_id)
        except ValueError:
            continue
        if str(getattr(row, "source", "") or "") == "remote":
            return sum_id, kb_tenant
    if first_summary:
        return first_summary, first_tenant

    models = ModelService(session).ListModels(int(tenant_id), model_type="KnowledgeQA")
    if not models:
        models = ModelService(session).ListModels(int(tenant_id))
    for m in models:
        mtype = str(getattr(m, "type", "") or "").lower()
        if mtype in ("knowledgeqa", "chat"):
            return str(m.id), int(tenant_id)
    if models:
        return str(models[0].id), int(tenant_id)
    raise ValueError(
        "no chat model ID available: no accessible knowledge base model or available models"
    )


def resolve_rerank_model_id(
    *,
    session=None,
    requested: str = "",
    tenant_id: int = 1,
    retrieval_config=None,
) -> tuple[str, str]:
    """
    对照 resolveRerankModelID：请求 ID → 租户 RetrievalConfig → 默认 Rerank 模型。
    返回 (model_id, source)；source 为 request / tenant / auto / ""。
    """
    from ragbase.services.model import ModelService

    req = (requested or "").strip()
    if req:
        if session is None:
            return req, "request"
        try:
            row = ModelService(session).GetModelByID(req)
        except ValueError as exc:
            raise ValueError(f"rerank model {req!r} not found or not active") from exc
        mtype = str(getattr(row, "type", "") or "")
        if mtype != "Rerank":
            raise ValueError(f"model {req!r} is a {mtype} model, not a rerank model")
        return str(row.id), "request"

    rc = retrieval_config
    if rc is None:
        try:
            from ragbase.retrieve.tenant_config import get_retrieval_config

            rc = get_retrieval_config(int(tenant_id))
        except Exception:
            rc = None
    cfg_id = ""
    if rc is not None:
        cfg_id = str(getattr(rc, "rerank_model_id", "") or "").strip()
        if not cfg_id and isinstance(rc, dict):
            cfg_id = str(rc.get("rerank_model_id") or "").strip()
    if cfg_id:
        return cfg_id, "tenant"

    if session is None:
        return "", ""
    try:
        models = ModelService(session).ListModels(int(tenant_id), model_type="Rerank")
    except Exception:
        return "", ""
    for m in models:
        if bool(getattr(m, "is_default", False)):
            return str(m.id), "auto"
    if models:
        return str(models[0].id), "auto"
    return "", ""


def resolve_knowledge_qa_rerank_model(
    *,
    session=None,
    current: str = "",
    tenant_id: int = 1,
    retrieval_config=None,
) -> str:
    """对照 resolveKnowledgeQARerankModel：覆盖非空则保留，否则回退租户/默认。"""
    if (current or "").strip():
        return current.strip()
    try:
        mid, _ = resolve_rerank_model_id(
            session=session,
            requested="",
            tenant_id=tenant_id,
            retrieval_config=retrieval_config,
        )
        return mid
    except Exception:
        return ""
