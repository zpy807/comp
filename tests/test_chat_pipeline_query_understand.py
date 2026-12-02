"""对照官方 QUERY_UNDERSTAND：跳过、改写、意图、图像描述。"""

from __future__ import annotations

from weknora.chat_pipeline.manager import EventManager
from weknora.chat_pipeline.progress import should_emit_query_understand_progress
from weknora.chat_pipeline.query_understand import (
    PluginQueryUnderstand,
    merge_image_desc_and_ocr,
    parse_structured_query_output,
)
from weknora.chat_pipeline.search_parallel import PluginSearchParallel
from weknora.chat_pipeline.types import (
    INTENT_GREETING,
    INTENT_KB_SEARCH,
    INTENT_WEB_SEARCH,
    ChatManage,
    EventType,
    intent_needs_kb_retrieval,
    normalize_query_intent,
)
from weknora.types.search_scope import build_search_targets


def test_parse_rewrite_intent_and_image():
    rq, intent, desc, ok = parse_structured_query_output(
        '{"rewrite_query":"图中设备型号","intent":"kb_search",'
        '"image_description":"一台交换机","ocr_text":"S5700"}',
        "原",
    )
    assert ok is True
    assert rq == "图中设备型号"
    assert intent == INTENT_KB_SEARCH
    assert "交换机" in desc
    assert "[OCR]" in desc
    assert "S5700" in desc


def test_parse_failure_keeps_original_query():
    rq, intent, desc, ok = parse_structured_query_output(
        "[local-summary] not json at all", "原问题"
    )
    assert ok is False
    assert rq == "原问题"
    assert intent == ""
    assert desc == ""


def test_merge_image_desc_contains_ocr():
    text, ok = merge_image_desc_and_ocr("面板含 S5700", "S5700")
    assert ok and text == "面板含 S5700"


def test_normalize_query_intent():
    assert normalize_query_intent("KB-Search") == INTENT_KB_SEARCH
    assert normalize_query_intent("greeting") == INTENT_GREETING
    assert normalize_query_intent("weird_label") == ""


def test_needs_retrieval_by_intent():
    chat = ChatManage(knowledge_base_ids=["kb"], intent="")
    assert chat.needs_retrieval() is True
    chat.intent = INTENT_GREETING
    assert chat.needs_retrieval() is False
    chat.intent = INTENT_WEB_SEARCH
    chat.web_search_enabled = False
    assert chat.needs_retrieval() is False
    chat.web_search_enabled = True
    assert chat.needs_retrieval() is True
    assert intent_needs_kb_retrieval("") is True
    assert intent_needs_kb_retrieval(INTENT_GREETING) is False


def test_greeting_skips_parallel_search():
    mgr = EventManager()
    calls = {"chunk": 0}

    class _Chunk:
        def activation_events(self):
            return [EventType.CHUNK_SEARCH]

        def on_event(self, event_type, chat, next_fn, *, session=None, retrieve=None):
            _ = event_type, session, retrieve
            calls["chunk"] += 1
            chat.search_result = [{"id": "x"}]
            return next_fn()

    mgr.register(_Chunk())
    mgr.register(PluginSearchParallel(mgr))
    chat = ChatManage(
        query="你好",
        intent=INTENT_GREETING,
        knowledge_base_ids=["kb"],
        search_targets=build_search_targets(knowledge_base_ids=["kb"]),
    )
    err = mgr.trigger(EventType.CHUNK_SEARCH_PARALLEL, chat)
    assert err is None
    assert calls["chunk"] == 0
    assert chat.search_result == []


def test_skip_when_rewrite_disabled_and_no_images():
    chat = ChatManage(query="原问题", enable_rewrite=False)
    PluginQueryUnderstand().on_event(
        "query_understand", chat, lambda: None, session=object()
    )
    assert chat.rewrite_query == "原问题"


def test_images_force_run_even_if_rewrite_disabled():
    """有图时官方仍跑 QUERY_UNDERSTAND。"""
    chat = ChatManage(
        query="这是什么",
        enable_rewrite=False,
        images=[{"url": "https://example.com/a.png"}],
        chat_model_id="local-summary",
    )
    assert should_emit_query_understand_progress(chat) is True
    PluginQueryUnderstand().on_event(
        "query_understand", chat, lambda: None, session=object()
    )
    # local-summary 无可靠结构化输出时保持原问；关键是不因 rewrite=false 直接跳过
    assert chat.rewrite_query == "这是什么"


def test_local_summary_keeps_original_query():
    chat = ChatManage(
        query="装备保障部的职责是什么",
        enable_rewrite=True,
        chat_model_id="local-summary",
        history=[{"query": "hi", "answer": "hello"}],
    )
    PluginQueryUnderstand().on_event(
        "query_understand", chat, lambda: None, session=object()
    )
    assert chat.rewrite_query == "装备保障部的职责是什么"


def test_parse_sets_image_description_on_chat():
    import weknora.chat_pipeline.query_understand as qu

    class _Fake:
        def chat(self, messages, **kwargs):
            _ = messages, kwargs
            return {
                "choices": [
                    {
                        "message": {
                            "content": (
                                '{"rewrite_query":"识别图中铭牌",'
                                '"intent":"kb_search",'
                                '"image_description":"铭牌照片"}'
                            )
                        }
                    }
                ]
            }

    orig = qu.select_understand_model
    qu.select_understand_model = lambda session, chat, has_images: (_Fake(), True)
    try:
        chat = ChatManage(
            query="看图",
            enable_rewrite=True,
            images=["data:image/png;base64,xxx"],
            chat_model_id="remote-model",
            vlm_model_id="vlm-1",
        )
        PluginQueryUnderstand().on_event(
            "query_understand", chat, lambda: None, session=object()
        )
        assert chat.rewrite_query == "识别图中铭牌"
        assert chat.intent == INTENT_KB_SEARCH
        assert chat.image_description == "铭牌照片"
    finally:
        qu.select_understand_model = orig


def test_vlm_path_sends_multimodal_messages():
    """有图 + vlm_model_id：走视觉模型，user content 带 image_url。"""
    import weknora.chat_pipeline.query_understand as qu

    captured: dict = {}

    class _VLM:
        def chat(self, messages, **kwargs):
            captured["messages"] = messages
            captured["max_tokens"] = kwargs.get("max_tokens")
            return {
                "choices": [
                    {
                        "message": {
                            "content": (
                                '{"rewrite_query":"图中设备故障码",'
                                '"intent":"image_only",'
                                '"image_description":"屏幕显示 ERR_4012"}'
                            )
                        }
                    }
                ]
            }

    orig = qu.select_understand_model
    qu.select_understand_model = lambda session, chat, has_images: (_VLM(), True)
    try:
        chat = ChatManage(
            query="这是什么错",
            enable_rewrite=True,
            images=[{"url": "https://cdn.example/err.png"}],
            vlm_model_id="vision-model",
        )
        PluginQueryUnderstand().on_event(
            "query_understand", chat, lambda: None, session=object()
        )
        assert captured["max_tokens"] == 2048
        msgs = captured["messages"]
        assert msgs[0]["role"] == "system"
        assert msgs[1]["role"] == "user"
        content = msgs[1]["content"]
        assert isinstance(content, list)
        assert any(p.get("type") == "text" for p in content)
        assert any(
            p.get("type") == "image_url"
            and (p.get("image_url") or {}).get("url") == "https://cdn.example/err.png"
            for p in content
        )
        assert chat.image_description == "屏幕显示 ERR_4012"
        assert chat.rewrite_query == "图中设备故障码"
    finally:
        qu.select_understand_model = orig


def test_select_model_prefers_vlm_when_chat_not_vision(monkeypatch):
    from weknora.chat_pipeline.query_understand import select_understand_model
    from weknora.models.runtime.config import RuntimeConfig
    from weknora.models.runtime.vlm import VLMClient

    class _Svc:
        def GetModelByID(self, mid: str):
            return RuntimeConfig(
                model_id=mid,
                model_name=mid,
                model_type="VLLM",
                source="openai",
                base_url="http://vlm.local/v1",
                api_key="k",
            )

    monkeypatch.setattr(
        "weknora.services.model.ModelService",
        lambda session: _Svc(),
    )
    chat = ChatManage(
        query="看图",
        images=["https://x/a.png"],
        chat_model_id="text-only",
        chat_model_supports_vision=False,
        vlm_model_id="vlm-remote",
    )
    model, use_images = select_understand_model(object(), chat, True)
    assert use_images is True
    assert isinstance(model, VLMClient)


def test_local_vlm_returns_structured_image_description():
    from weknora.models.runtime.config import RuntimeConfig
    from weknora.models.runtime.vlm import VLMClient

    client = VLMClient(
        RuntimeConfig(model_id="local-vlm", model_name="local-vlm", source="local")
    )
    resp = client.predict("描述图片", image_urls=["https://x/a.png"])
    content = resp["choices"][0]["message"]["content"]
    assert "image_description" in content
    assert "[local-vlm]" in content
