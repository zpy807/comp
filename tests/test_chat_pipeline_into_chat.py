"""对照 INTO_CHAT_MESSAGE：上下文模板、文档头、FAQ 分源、系统边界提示。"""

from __future__ import annotations

from weknora.chat_pipeline.into_chat import (
    PluginIntoChatMessage,
    build_document_header,
    build_rendered_contexts,
    prepare_system_prompt,
    pre_boost_score,
)
from weknora.chat_pipeline.types import INTENT_GREETING, ChatManage, SummaryConfig
from weknora.config.prompt_templates import (
    DEFAULT_CONTEXT_TEMPLATE,
    SOURCE_DATA_BOUNDARY_PROMPT,
    resolve_context_template,
)
from weknora.types.placeholders import render_prompt_placeholders


def test_render_placeholders_autofill_time():
    out = render_prompt_placeholders(
        "q={{query}} t={{current_time}} w={{current_week}}",
        {"query": "你好"},
    )
    assert "q=你好" in out
    assert "t=20" in out  # YYYY-MM-DD
    assert "{{current_time}}" not in out


def test_default_context_template_resolves():
    tpl = resolve_context_template(template_id="default_context")
    assert "{{contexts}}" in tpl
    assert "{{query}}" in tpl
    assert "{{current_time}}" in tpl


def test_build_document_header_unique_by_knowledge():
    header = build_document_header(
        [
            {
                "knowledge_id": "k1",
                "knowledge_title": "装备手册",
                "knowledge_description": "职责说明",
            },
            {
                "knowledge_id": "k1",
                "knowledge_title": "装备手册",
                "knowledge_description": "重复",
            },
            {"knowledge_id": "k2", "knowledge_filename": "b.md"},
        ]
    )
    assert "<documents>" in header
    assert header.count("<document>") == 2
    assert "装备手册" in header
    assert "职责说明" in header


def test_rendered_contexts_standard_and_faq():
    chat = ChatManage(
        merge_result=[
            {
                "id": "1",
                "knowledge_id": "k1",
                "knowledge_title": "Doc",
                "content": "正文A",
                "chunk_type": "text",
            },
            {
                "id": "2",
                "knowledge_id": "k1",
                "content": "问答B",
                "chunk_type": "faq",
                "score": 0.95,
            },
        ],
        faq_priority_enabled=True,
        faq_direct_answer_threshold=0.9,
    )
    text = build_rendered_contexts(chat)
    assert 'type="faq"' in text
    assert 'match="exact"' in text
    assert "FAQ-1" in text
    assert "DOC-1" in text or "正文A" in text


def test_into_chat_applies_default_template():
    chat = ChatManage(
        query="装备保障部职责是什么",
        summary_config=SummaryConfig(context_template=DEFAULT_CONTEXT_TEMPLATE),
        merge_result=[
            {
                "id": "1",
                "knowledge_id": "k1",
                "knowledge_title": "职责",
                "content": "负责装备保障",
            }
        ],
    )
    PluginIntoChatMessage().on_event("into_chat_message", chat, lambda: None)
    assert "Reference materials" in chat.user_content
    assert "<context id=\"1\">" in chat.user_content
    assert "负责装备保障" in chat.user_content
    assert "装备保障部职责是什么" in chat.user_content
    assert SOURCE_DATA_BOUNDARY_PROMPT in chat.chat_messages[0]["content"]
    assert chat.chat_messages[-1]["role"] == "user"
    assert chat.rendered_contexts


def test_into_chat_no_retrieval_still_uses_template():
    chat = ChatManage(
        query="你好",
        rewrite_query="你好",
        intent=INTENT_GREETING,
        summary_config=SummaryConfig(context_template=DEFAULT_CONTEXT_TEMPLATE),
    )
    assert chat.needs_retrieval() is False
    PluginIntoChatMessage().on_event("into_chat_message", chat, lambda: None)
    assert "User request" in chat.user_content
    assert "你好" in chat.user_content
    assert chat.rendered_contexts == ""


def test_pre_boost_score_prefers_metadata():
    assert pre_boost_score({"score": 0.9, "metadata": {"composite_score": "0.55"}}) == 0.55
    assert pre_boost_score({"score": 0.42}) == 0.42


def test_system_prompt_appends_memory_after_boundary():
    chat = ChatManage(
        query="q",
        system_prompt="系统提示",
        memory_prompt="\n记忆：偏好简答",
        rendered_contexts="<context id=\"1\">x</context>",
    )
    sys = prepare_system_prompt(chat)
    assert sys.index(SOURCE_DATA_BOUNDARY_PROMPT) < sys.index("记忆：偏好简答")
