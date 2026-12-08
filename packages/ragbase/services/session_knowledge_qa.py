"""对照 Ragbase sessionService.KnowledgeQA 入口（SSE 由 runner 产出）。"""

from __future__ import annotations

from typing import Any, Iterator

from ragbase.agent.types import CustomAgentConfig
from ragbase.chat_pipeline.runner import run_knowledge_qa_pipeline
from ragbase.config.conversation import load_conversation_config
from ragbase.services.session_busy_gate import ErrSessionRewindLocked
from ragbase.services.session_qa_helpers import (
    apply_agent_memory_preference,
    apply_agent_overrides_to_chat_manage,
    apply_request_reasoning_effort,
    chat_manage_from_conversation,
    resolve_chat_model_id,
    resolve_chat_model_supports_vision,
    resolve_knowledge_bases,
    resolve_knowledge_qa_rerank_model,
    resolve_retrieval_tenant_id,
    resolve_web_fetch_enabled,
    resolve_web_fetch_top_n,
    resolve_web_search_enabled,
    resolve_web_search_max_results,
    resolve_web_search_provider_id,
)
from ragbase.services.session_turn import hold_session_turn, reject_send_if_rewinding


def knowledge_qa(
    *,
    session: Any,
    retrieve: Any,
    query: str,
    knowledge_base_ids: list[str],
    knowledge_ids: list[str] | None = None,
    agent: CustomAgentConfig | None = None,
    req_id: str | None = None,
    assistant_message_id: str | None = None,
    session_id: str = "",
    turn_lease_held: bool = False,
    sandbox_config_id: str = "",
    summary_model_id: str = "",
    session_tenant_id: int = 1,
    agent_tenant_id: int = 0,
    agent_id: str = "",
    is_builtin: bool = False,
    shared_agent_read_only: bool = False,
    tag_scopes: list[dict] | None = None,
    question_origin_kb_id: str = "",
    image_description: str = "",
    quoted_context: str = "",
    attachments: list | None = None,
    images: list | None = None,
    chat_model_supports_vision: bool | None = None,
    reasoning_effort: str = "",
    web_search_enabled: bool = False,
    language: str = "",
    user_message_id: str = "",
) -> Iterator[str]:
    """
    KnowledgeQA 主入口：回合租约 → KB/模型/联网解析 → conversation 默认 →
    智能体覆盖 → 一次组装 ChatManage → 阶段链。

    HTTP 发送路径若已持有发送租约，应传 turn_lease_held=True，避免二次占用。
    """
    release_turn = lambda: None  # noqa: E731
    if not turn_lease_held:
        reject_send_if_rewinding(session_id)
        release_turn, hold_err = hold_session_turn(
            session_id, config_id=sandbox_config_id
        )
        if hold_err is not None:
            raise hold_err

    try:
        conv = load_conversation_config()
        provided_agent = agent
        cfg = agent or CustomAgentConfig.from_dict({"agent_mode": "quick-answer"})

        # 1) 联网开关：有智能体时必须智能体也开
        web_on = resolve_web_search_enabled(
            request_enabled=web_search_enabled,
            agent=provided_agent,
        )

        # 2) KB 解析
        kb_ids, kn_ids = resolve_knowledge_bases(
            knowledge_base_ids=knowledge_base_ids,
            knowledge_ids=knowledge_ids,
            tag_scopes=tag_scopes,
            agent=provided_agent,
            session=session,
            agent_tenant_id=agent_tenant_id,
            session_tenant_id=session_tenant_id,
            question_origin_kb_id=question_origin_kb_id,
        )

        # 3) 聊天模型
        chat_model_id, model_tenant = resolve_chat_model_id(
            session=session,
            agent=provided_agent,
            summary_model_id=summary_model_id,
            knowledge_base_ids=kb_ids,
            knowledge_ids=kn_ids,
            tenant_id=session_tenant_id,
            agent_id=agent_id,
            is_builtin=is_builtin,
            shared_agent_read_only=shared_agent_read_only,
        )
        if chat_model_id and provided_agent is not None:
            cfg.model_id = chat_model_id

        # 4) 视觉能力：未显式传入时从模型 parameters 读
        if chat_model_supports_vision is None:
            vision = resolve_chat_model_supports_vision(
                session=session,
                chat_model_id=chat_model_id,
                chat_model_tenant_id=model_tenant,
            )
        else:
            vision = bool(chat_model_supports_vision)

        vlm_model_id = ""
        if provided_agent is not None:
            vlm_model_id = str(getattr(provided_agent, "vlm_model_id", "") or "")

        # 5) 检索租户 + SearchTargets（入口一次算好）
        retrieval_tenant_id = resolve_retrieval_tenant_id(
            session_tenant_id=session_tenant_id,
            agent_tenant_id=agent_tenant_id,
        )
        if session is not None:
            from ragbase.services.search_targets import build_search_targets_for_session

            try:
                search_targets = build_search_targets_for_session(
                    session,
                    knowledge_base_ids=kb_ids,
                    knowledge_ids=kn_ids,
                    tag_scopes=tag_scopes,
                    retrieval_tenant_id=retrieval_tenant_id,
                )
            except Exception as exc:
                raise RuntimeError(
                    f"build search targets failed: {exc}"
                ) from exc
        else:
            from ragbase.types.search_scope import build_search_targets

            search_targets = build_search_targets(
                knowledge_base_ids=kb_ids,
                knowledge_ids=kn_ids,
                tag_scopes=tag_scopes,
                tenant_id=retrieval_tenant_id,
            )

        # 6) conversation 默认 → ChatManage
        cm = chat_manage_from_conversation(
            query=query,
            knowledge_base_ids=kb_ids,
            knowledge_ids=kn_ids,
            session_id=session_id,
            chat_model_id=chat_model_id or (
                provided_agent.resolved_model_id() if provided_agent else ""
            ),
            conv=conv,
        )
        cm.search_targets = list(search_targets)
        cm.web_search_enabled = web_on
        cm.web_search_provider_id = resolve_web_search_provider_id(agent=provided_agent)
        cm.web_search_max_results = resolve_web_search_max_results(agent=provided_agent)
        cm.web_fetch_enabled = resolve_web_fetch_enabled(provided_agent)
        cm.web_fetch_top_n = resolve_web_fetch_top_n(provided_agent)
        cm.image_description = image_description or ""
        cm.quoted_context = quoted_context or ""
        cm.attachments = list(attachments or [])
        cm.images = list(images or [])
        cm.chat_model_supports_vision = vision
        cm.vlm_model_id = vlm_model_id
        cm.language = language or ""
        cm.user_message_id = user_message_id or ""

        # 7) 智能体覆盖 + 请求级推理强度 + 记忆开关 + 重排模型
        if provided_agent is not None:
            apply_agent_overrides_to_chat_manage(cm, provided_agent)
        apply_request_reasoning_effort(
            reasoning_effort
            or (getattr(provided_agent, "reasoning_effort", "") if provided_agent else ""),
            cm.summary_config,
        )
        from ragbase.types.memory import clear_memory_disabled

        clear_memory_disabled()
        apply_agent_memory_preference(
            getattr(provided_agent, "memory_enabled", None) if provided_agent else None
        )
        cm.rerank_model_id = resolve_knowledge_qa_rerank_model(
            session=session,
            current=cm.rerank_model_id,
            tenant_id=session_tenant_id,
        )

        yield from run_knowledge_qa_pipeline(
            session=session,
            retrieve=retrieve,
            config=cfg,
            query=query,
            knowledge_base_ids=list(cm.knowledge_base_ids),
            knowledge_ids=list(cm.knowledge_ids),
            req_id=req_id,
            assistant_message_id=assistant_message_id,
            session_id=session_id or cm.session_id,
            chat=cm,
            user_message_id=user_message_id,
        )
    finally:
        release_turn()
        try:
            from ragbase.types.memory import clear_memory_disabled

            clear_memory_disabled()
        except Exception:
            pass


# 供路由层映射冲突错误
__all__ = ["knowledge_qa", "ErrSessionRewindLocked"]
