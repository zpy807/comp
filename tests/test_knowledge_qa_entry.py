"""对照官方 KnowledgeQA 入口收尾：联网开关、检索租户、SearchTargets、视觉、不再二次重建。"""

from __future__ import annotations

from weknora.agent.types import CustomAgentConfig
from weknora.chat_pipeline.types import ChatManage, EventType
from weknora.services.session_qa_helpers import (
    resolve_chat_model_supports_vision,
    resolve_retrieval_tenant_id,
    resolve_web_fetch_enabled,
    resolve_web_fetch_top_n,
    resolve_web_search_enabled,
    resolve_web_search_max_results,
    resolve_web_search_provider_id,
)


def test_resolve_web_search_enabled_requires_agent_and_request():
    agent = CustomAgentConfig(web_search_enabled=True)
    assert resolve_web_search_enabled(request_enabled=True, agent=agent) is True
    assert resolve_web_search_enabled(request_enabled=False, agent=agent) is False
    agent_off = CustomAgentConfig(web_search_enabled=False)
    assert resolve_web_search_enabled(request_enabled=True, agent=agent_off) is False
    assert resolve_web_search_enabled(request_enabled=True, agent=None) is True


def test_resolve_web_fetch_and_max_results():
    assert resolve_web_fetch_enabled(None) is False
    assert resolve_web_fetch_enabled(CustomAgentConfig(web_fetch_enabled=True)) is True
    assert resolve_web_fetch_top_n(None) == 3
    assert resolve_web_fetch_top_n(CustomAgentConfig(web_fetch_top_n=7)) == 7
    assert resolve_web_search_max_results(agent=None) == 10
    assert resolve_web_search_max_results(
        agent=CustomAgentConfig(web_search_max_results=6)
    ) == 6
    assert resolve_web_search_max_results(agent=None, tenant_max_results=12) == 12
    assert (
        resolve_web_search_provider_id(
            agent=CustomAgentConfig(web_search_provider_id="p1")
        )
        == "p1"
    )


def test_resolve_retrieval_tenant_id_priority():
    assert resolve_retrieval_tenant_id(session_tenant_id=1, agent_tenant_id=9) == 9
    assert (
        resolve_retrieval_tenant_id(
            session_tenant_id=1, agent_tenant_id=0, context_tenant_id=3
        )
        == 3
    )
    assert resolve_retrieval_tenant_id(session_tenant_id=5) == 5


def test_knowledge_qa_passes_prebuilt_chat(monkeypatch):
    from weknora.services import session_knowledge_qa as mod

    captured: dict = {}

    def fake_pipeline(**kwargs):
        captured["chat"] = kwargs.get("chat")
        captured["keys"] = set(kwargs.keys())
        yield 'data: {"response_type":"answer","content":"ok","done":true}\n\n'

    monkeypatch.setattr(mod, "run_knowledge_qa_pipeline", fake_pipeline)
    monkeypatch.setattr(mod, "reject_send_if_rewinding", lambda *_a, **_k: None)
    monkeypatch.setattr(
        mod,
        "hold_session_turn",
        lambda *_a, **_k: (lambda: None, None),
    )

    agent = CustomAgentConfig.from_dict(
        {
            "model_id": "local-summary",
            "web_search_enabled": True,
            "web_fetch_enabled": True,
            "web_fetch_top_n": 5,
            "web_search_max_results": 9,
            "vlm_model_id": "vlm-1",
            "multi_turn_enabled": False,
        }
    )
    list(
        mod.knowledge_qa(
            session=None,
            retrieve=None,
            query="你好",
            knowledge_base_ids=[],
            agent=agent,
            session_id="s1",
            web_search_enabled=True,
            image_description="图里有字",
            quoted_context="引用",
            attachments=[{"file_name": "a.txt", "content": "正文"}],
            tag_scopes=[{"knowledge_base_id": "kb-tag", "tag_ids": ["t1"]}],
            chat_model_supports_vision=False,
        )
    )
    chat = captured["chat"]
    assert isinstance(chat, ChatManage)
    assert chat.web_search_enabled is True
    assert chat.web_fetch_enabled is True
    assert chat.web_fetch_top_n == 5
    assert chat.web_search_max_results == 9
    assert chat.vlm_model_id == "vlm-1"
    assert chat.image_description == "图里有字"
    assert chat.quoted_context == "引用"
    assert chat.attachments
    # 仅标签作用域也应生成 SearchTargets
    assert chat.search_targets
    assert any(t.knowledge_base_id == "kb-tag" for t in chat.search_targets)


def test_knowledge_qa_web_search_blocked_when_agent_off(monkeypatch):
    from weknora.services import session_knowledge_qa as mod

    captured: dict = {}

    def fake_pipeline(**kwargs):
        captured["chat"] = kwargs.get("chat")
        yield 'data: {"response_type":"answer","content":"ok","done":true}\n\n'

    monkeypatch.setattr(mod, "run_knowledge_qa_pipeline", fake_pipeline)
    monkeypatch.setattr(mod, "reject_send_if_rewinding", lambda *_a, **_k: None)
    monkeypatch.setattr(
        mod, "hold_session_turn", lambda *_a, **_k: (lambda: None, None)
    )

    agent = CustomAgentConfig.from_dict(
        {"model_id": "local-summary", "web_search_enabled": False}
    )
    list(
        mod.knowledge_qa(
            session=None,
            retrieve=None,
            query="q",
            knowledge_base_ids=["kb1"],
            agent=agent,
            web_search_enabled=True,
        )
    )
    assert captured["chat"].web_search_enabled is False


def test_resolve_vision_from_model(tmp_path):
    from weknora.services.model import ModelService
    from weknora.store.db import make_weknora_session_factory

    factory = make_weknora_session_factory(f"sqlite:///{tmp_path / 'v.db'}")
    session = factory()
    svc = ModelService(session)
    svc.EnsureSeedBuiltins(1)
    row = svc.GetModelByID("local-summary")
    params = dict(row.parameters or {})
    params["supports_vision"] = True
    row.parameters = params
    session.commit()
    assert (
        resolve_chat_model_supports_vision(
            session=session, chat_model_id="local-summary"
        )
        is True
    )
    session.close()


def test_pipeline_uses_prebuilt_chat_without_rebuild(monkeypatch):
    from weknora.chat_pipeline import runner as runner_mod
    from weknora.chat_pipeline.runner import assemble_pipeline, run_knowledge_qa_pipeline

    pre = ChatManage(
        query="纯聊天",
        knowledge_base_ids=[],
        max_rounds=0,
        web_search_enabled=False,
        image_description="描述",
        quoted_context="引用",
        attachments=[{"file_name": "f.txt", "content": "c"}],
    )
    # 入口已拼好 user_content 也可；这里测 assemble 在流水线内触发
    stages = assemble_pipeline(pre)
    assert stages == [EventType.MEMORY_RECALL, EventType.CHAT_COMPLETION_STREAM]
    assert "[用户上传图片内容]" in pre.user_content

    rebuilt = {"n": 0}

    def boom(**kwargs):
        rebuilt["n"] += 1
        raise AssertionError("should not rebuild from agent")

    monkeypatch.setattr(runner_mod, "chat_manage_from_agent", boom)
    monkeypatch.setattr(
        runner_mod,
        "run_pipeline_stages",
        lambda **kwargs: None,
    )

    list(
        run_knowledge_qa_pipeline(
            session=None,
            retrieve=None,
            config=CustomAgentConfig.from_dict({"model_id": "x"}),
            query="纯聊天",
            knowledge_base_ids=[],
            chat=pre,
        )
    )
    assert rebuilt["n"] == 0
