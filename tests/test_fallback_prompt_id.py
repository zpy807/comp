"""对照官方 conversation.fallback_prompt_id → FallbackPrompt 装载。"""

from __future__ import annotations

from ragbase.config.conversation import (
    load_conversation_config,
    reset_conversation_config_for_tests,
)
from ragbase.config.prompt_templates import (
    DEFAULT_FALLBACK_PROMPT,
    find_template_by_id,
    reset_prompt_templates_for_tests,
    resolve_fallback_prompt,
)
from ragbase.services.session_qa_helpers import chat_manage_from_conversation


def setup_function():
    reset_conversation_config_for_tests()
    reset_prompt_templates_for_tests()


def teardown_function():
    reset_conversation_config_for_tests()
    reset_prompt_templates_for_tests()


def test_find_default_fallback_prompt_template():
    tmpl = find_template_by_id("default_fallback_prompt")
    assert tmpl is not None
    assert "{{query}}" in tmpl.content
    assert "{{kb_documents}}" in tmpl.content
    assert tmpl.mode in ("", "model") or tmpl.mode == "model"


def test_resolve_fallback_prompt_prefers_explicit_content():
    assert resolve_fallback_prompt(content="custom {{query}}") == "custom {{query}}"
    got = resolve_fallback_prompt(content="", template_id="default_fallback_prompt")
    assert "{{query}}" in got
    assert "knowledge base" in got.lower() or "Ragbase" in got


def test_conversation_loads_fallback_prompt_from_id():
    conv = load_conversation_config(force=True)
    assert conv.fallback_strategy == "model"
    assert (conv.fallback_prompt_id or "default_fallback_prompt") == "default_fallback_prompt"
    # 正文必须已从 id 回填（官方 backfillConversationDefaults）
    assert (conv.fallback_prompt or "").strip()
    assert "{{query}}" in conv.fallback_prompt
    assert "{{kb_documents}}" in conv.fallback_prompt


def test_chat_manage_inherits_resolved_fallback_prompt():
    conv = load_conversation_config(force=True)
    cm = chat_manage_from_conversation(
        query="q",
        knowledge_base_ids=["kb"],
        chat_model_id="local-summary",
        conv=conv,
    )
    assert (cm.fallback_prompt or "").strip()
    assert "{{query}}" in cm.fallback_prompt


def test_builtin_fallback_when_yaml_missing(monkeypatch):
    reset_prompt_templates_for_tests()

    def _empty_dirs():
        return []

    monkeypatch.setattr(
        "ragbase.config.prompt_templates._prompt_template_dirs", _empty_dirs
    )
    reset_prompt_templates_for_tests()
    got = resolve_fallback_prompt(template_id="default_fallback_prompt")
    assert got.strip() == DEFAULT_FALLBACK_PROMPT.strip()
