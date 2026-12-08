"""对照 INTO_CHAT_MESSAGE：上下文模板、文档头、FAQ 分源、系统边界提示。"""

from __future__ import annotations

from ragbase.chat_pipeline.into_chat import (
    PluginIntoChatMessage,
    build_document_header,
    build_rendered_contexts,
    prepare_system_prompt,
    pre_boost_score,
)
from ragbase.chat_pipeline.types import INTENT_GREETING, ChatManage, SummaryConfig
from ragbase.config.prompt_templates import (
    DEFAULT_CONTEXT_TEMPLATE,
    SOURCE_DATA_BOUNDARY_PROMPT,
    resolve_context_template,
)
from ragbase.types.placeholders import render_prompt_placeholders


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
    text, order = build_rendered_contexts(chat)
    assert 'type="faq"' in text
    assert 'match="exact"' in text
    assert "FAQ-1" in text
    assert "DOC-1" in text or "正文A" in text
    assert len(order) == 2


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


def test_into_chat_rejects_xss_query():
    from ragbase.chat_pipeline.errors import ErrTemplateExecute

    chat = ChatManage(
        query='<script>alert(1)</script>',
        summary_config=SummaryConfig(context_template=DEFAULT_CONTEXT_TEMPLATE),
        merge_result=[{"id": "1", "knowledge_id": "k1", "content": "x"}],
    )
    err = PluginIntoChatMessage().on_event("into_chat_message", chat, lambda: None)
    assert err is ErrTemplateExecute


def test_attach_context_images_for_vision_model():
    from ragbase.chat_pipeline.into_chat import attach_context_images, prepare_chat_messages

    png = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\x0f\x00"
        b"\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82"
    )
    chat = ChatManage(chat_model_supports_vision=True, images=["data:image/png;base64,user"])
    contexts = [
        {
            "id": "chunk-img",
            "chunk_type": "image_vector",
            "knowledge_base_id": "kb1",
            "matched_images": [
                {"chunk_id": "chunk-img", "knowledge_base_id": "kb1", "url": "local://a.png"}
            ],
        }
    ]
    attach_context_images(chat, contexts, read_chunk_image=lambda _r: png)
    assert len(chat.context_images) == 1
    assert chat.context_images[0].startswith("data:image/png;base64,")
    assert chat.context_image_chunk_ids == ["chunk-img"]
    chat.user_content = "看图"
    msgs = prepare_chat_messages(chat)
    assert msgs[-1]["images"][0] == "data:image/png;base64,user"
    assert msgs[-1]["images"][1].startswith("data:image/png;base64,")


def test_persist_rendered_content(tmp_path):
    from ragbase.chat_pipeline.into_chat import persist_rendered_content
    from ragbase.services.session import SessionService
    from ragbase.services.util import new_id
    from ragbase.store.db import make_ragbase_session_factory

    factory = make_ragbase_session_factory(f"sqlite:///{tmp_path / 'm.db'}")
    session = factory()
    svc = SessionService(session)
    sid = new_id()
    mid = new_id()
    svc.Ensure(sid)
    svc.AppendMessage(
        sid,
        {
            "id": mid,
            "role": "user",
            "content": "原问题",
            "is_completed": True,
        },
    )
    session.commit()
    chat = ChatManage(
        query="原问题",
        session_id=sid,
        user_message_id=mid,
        user_content="RAG增强后的内容\n<context>资料</context>",
    )
    persist_rendered_content(session, chat)
    session.commit()
    got = svc.GetMessage(sid, mid)
    assert got["rendered_content"].startswith("RAG增强后的内容")
    session.close()
