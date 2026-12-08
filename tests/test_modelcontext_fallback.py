"""对照 modelcontext + prepareFallbackMessages 主路径。"""

from __future__ import annotations

from ragbase.chat_pipeline.fallback import prepare_fallback_messages
from ragbase.chat_pipeline.types import ChatManage
from ragbase.modelcontext import new_registry


def test_protocol_prompt_mentions_ref_when_citations_on():
    reg = new_registry(True)
    prompt = reg.ProtocolPrompt()
    assert "chunk://N" in prompt
    assert '<ref id="chunk://N"/>' in prompt
    assert "Source citations are enabled" in prompt


def test_protocol_prompt_disables_citations():
    reg = new_registry(False)
    prompt = reg.ProtocolPrompt()
    assert "Source citations are disabled" in prompt


def test_register_and_decode_ref_to_kb_tag():
    reg = new_registry(True)
    reg.RegisterSearchResults(
        [
            {
                "id": "c-1",
                "knowledge_id": "k-1",
                "knowledge_base_id": "kb-1",
                "knowledge_title": "手册",
            }
        ]
    )
    out = reg.DecodeOutputText('答案 <ref id="chunk://1"/>')
    assert 'chunk_id="c-1"' in out
    assert 'kb_id="kb-1"' in out
    assert "<ref" not in out


def test_unknown_ref_fails_closed():
    reg = new_registry(True)
    assert reg.DecodeOutputText('<ref id="chunk://9"/>') == ""


def test_prepare_fallback_messages_appends_protocol():
    chat = ChatManage(query="你好", citation_enabled=True)
    messages, registry = prepare_fallback_messages(chat, "请用常识回答：{{query}}")
    assert messages[0]["role"] == "system"
    assert "Source handling protocol" in messages[0]["content"]
    assert messages[-1]["role"] == "user"
    assert messages[-1]["content"] == "你好"
    assert registry.ProtocolPrompt()
