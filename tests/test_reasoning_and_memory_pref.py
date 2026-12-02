"""对照 applyRequestReasoningEffort / ApplyAgentMemoryPreference。"""

from __future__ import annotations

from weknora.agent.types import CustomAgentConfig
from weknora.chat_pipeline.memory_recall import PluginMemoryRecall
from weknora.chat_pipeline.types import ChatManage, SummaryConfig
from weknora.services.session_qa_helpers import (
    apply_agent_overrides_to_chat_manage,
    apply_request_reasoning_effort,
    parse_reasoning_effort,
)
from weknora.types.memory import (
    apply_agent_memory_preference,
    clear_memory_disabled,
    memory_allowed_for_agent,
)


def setup_function():
    clear_memory_disabled()


def teardown_function():
    clear_memory_disabled()


def test_parse_reasoning_effort_aliases():
    assert parse_reasoning_effort("") == ("", True)
    assert parse_reasoning_effort("high") == ("high", True)
    assert parse_reasoning_effort("none") == ("off", True)
    assert parse_reasoning_effort("on") == ("auto", True)
    assert parse_reasoning_effort("nope") == ("", False)


def test_apply_request_reasoning_effort_overrides_runtime_only():
    sc = SummaryConfig(thinking=None, reasoning_effort="")
    apply_request_reasoning_effort("high", sc)
    assert sc.thinking is True
    assert sc.reasoning_effort == "high"

    sc2 = SummaryConfig(thinking=True, reasoning_effort="medium")
    apply_request_reasoning_effort("", sc2)
    assert sc2.thinking is True
    assert sc2.reasoning_effort == "medium"

    sc3 = SummaryConfig()
    apply_request_reasoning_effort("off", sc3)
    assert sc3.thinking is False
    assert sc3.reasoning_effort == "off"


def test_agent_override_sets_thinking_and_citation():
    cm = ChatManage(query="q")
    agent = CustomAgentConfig.from_dict(
        {
            "thinking": True,
            "reasoning_effort": "low",
            "citation_enabled": False,
            "model_id": "local-summary",
        }
    )
    apply_agent_overrides_to_chat_manage(cm, agent)
    assert cm.summary_config.thinking is True
    assert cm.summary_config.reasoning_effort == "low"
    assert cm.citation_enabled is False


def test_memory_preference_disables_recall():
    assert memory_allowed_for_agent() is True
    apply_agent_memory_preference(False)
    assert memory_allowed_for_agent() is False

    class _Svc:
        def Recall(self, query: str, **kwargs):
            raise AssertionError("should not recall when memory disabled")

    called = {"next": False}

    def _next():
        called["next"] = True
        return None

    PluginMemoryRecall(memory_service=_Svc()).on_event(
        "memory_recall", ChatManage(query="记住什么"), _next
    )
    assert called["next"] is True

    apply_agent_memory_preference(True)
    assert memory_allowed_for_agent() is True
    apply_agent_memory_preference(None)
    assert memory_allowed_for_agent() is True
