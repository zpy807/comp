"""对照 WEB_FETCH：替换联网摘要为全文；流水线挂载条件。"""

from __future__ import annotations

from ragbase.chat_pipeline.manager import EventManager
from ragbase.chat_pipeline.runner import assemble_pipeline, _build_manager
from ragbase.chat_pipeline.search import PluginSearch
from ragbase.chat_pipeline.types import ChatManage, EventType
from ragbase.chat_pipeline.web_fetch import PluginWebFetch, _truncate_runes
from ragbase.searchutil.web import MATCH_TYPE_WEB_SEARCH, convert_web_search_results
from ragbase.services.session_qa_helpers import apply_agent_overrides_to_chat_manage
from ragbase.agent.types import CustomAgentConfig


def test_convert_web_search_results_shape():
    rows = convert_web_search_results(
        [
            {
                "title": "Docker Docs",
                "url": "https://docs.docker.com/",
                "snippet": "Containers",
            }
        ]
    )
    assert len(rows) == 1
    r = rows[0]
    assert r["id"] == "https://docs.docker.com/"
    assert r["knowledge_source"] == "web_search"
    assert r["match_type"] == MATCH_TYPE_WEB_SEARCH
    assert r["score"] == 0.6
    assert "Docker Docs" in r["content"]
    assert "Containers" in r["content"]


def test_truncate_runes():
    assert _truncate_runes("abc", 10) == "abc"
    out = _truncate_runes("abcdefghij", 5)
    assert out.startswith("abcde")
    assert out.endswith("...(truncated)")


def test_assemble_pipeline_inserts_web_fetch_when_web_search():
    chat = ChatManage(
        knowledge_base_ids=["kb"],
        query="q",
        web_search_enabled=True,
    )
    stages = assemble_pipeline(chat)
    assert EventType.WEB_FETCH in stages
    assert stages.index(EventType.CHUNK_RERANK) < stages.index(EventType.WEB_FETCH)
    assert stages.index(EventType.WEB_FETCH) < stages.index(EventType.CHUNK_MERGE)


def test_assemble_pipeline_skips_web_fetch_when_disabled():
    chat = ChatManage(knowledge_base_ids=["kb"], query="q", web_search_enabled=False)
    assert EventType.WEB_FETCH not in assemble_pipeline(chat)


def test_web_fetch_replaces_top_n_content():
    mgr = EventManager()

    def fake_fetch(url: str) -> str:
        return f"FULL::{url}::BODY"

    mgr.register(PluginWebFetch(fetch_fn=fake_fetch))
    chat = ChatManage(
        web_search_enabled=True,
        web_fetch_enabled=True,
        web_fetch_top_n=2,
        rerank_result=[
            {
                "id": "https://a.example/1",
                "content": "snip1",
                "knowledge_source": "web_search",
            },
            {
                "id": "https://b.example/2",
                "content": "snip2",
                "knowledge_source": "web_search",
            },
            {
                "id": "https://c.example/3",
                "content": "snip3",
                "knowledge_source": "web_search",
            },
            {
                "id": "kb-chunk",
                "content": "local",
                "knowledge_source": "local",
            },
        ],
    )
    err = mgr.trigger(EventType.WEB_FETCH, chat)
    assert err is None
    assert chat.rerank_result[0]["content"].startswith("FULL::")
    assert chat.rerank_result[1]["content"].startswith("FULL::")
    # top_n=2，第三条保持摘要
    assert chat.rerank_result[2]["content"] == "snip3"
    assert chat.rerank_result[3]["content"] == "local"


def test_web_fetch_skip_when_fetch_disabled():
    mgr = EventManager()
    calls = []

    def fake_fetch(url: str) -> str:
        calls.append(url)
        return "x"

    mgr.register(PluginWebFetch(fetch_fn=fake_fetch))
    chat = ChatManage(
        web_search_enabled=True,
        web_fetch_enabled=False,
        rerank_result=[
            {
                "id": "https://a.example",
                "content": "snip",
                "knowledge_source": "web_search",
            }
        ],
    )
    mgr.trigger(EventType.WEB_FETCH, chat)
    assert calls == []
    assert chat.rerank_result[0]["content"] == "snip"


def test_search_merges_web_hits_with_kb():
    def fake_web(query: str, max_results: int):
        _ = query, max_results
        return [{"title": "W", "url": "https://w.example", "snippet": "web snip"}]

    class _Retrieve:
        def HybridSearch(self, *a, **k):  # noqa: N802
            _ = a, k
            return [
                {
                    "id": "c1",
                    "content": "kb hit",
                    "score": 0.9,
                    "knowledge_id": "k1",
                }
            ]

    mgr = EventManager()
    mgr.register(PluginSearch(web_search_fn=fake_web))
    chat = ChatManage(
        query="docker",
        rewrite_query="docker",
        knowledge_base_ids=["kb"],
        web_search_enabled=True,
        web_search_provider_id="any",
        embedding_top_k=5,
    )
    from ragbase.types.search_scope import build_search_targets

    chat.search_targets = build_search_targets(knowledge_base_ids=["kb"])
    err = mgr.trigger(EventType.CHUNK_SEARCH, chat, retrieve=_Retrieve())
    assert err is None
    ids = [h["id"] for h in chat.search_result]
    assert "c1" in ids
    assert "https://w.example" in ids


def test_agent_overrides_only_web_search_max_results():
    # 官方 applyAgentOverrides：只覆盖 max_results；开关在入口 resolve
    cm = ChatManage(query="q", web_search_enabled=False, web_fetch_enabled=False)
    agent = CustomAgentConfig(
        web_search_enabled=True,
        web_search_provider_id="prov-1",
        web_search_max_results=8,
        web_fetch_enabled=True,
        web_fetch_top_n=4,
    )
    apply_agent_overrides_to_chat_manage(cm, agent)
    assert cm.web_search_enabled is False
    assert cm.web_fetch_enabled is False
    assert cm.web_search_max_results == 8


def test_build_manager_has_web_fetch():
    mgr = _build_manager()
    names = [type(p).__name__ for p in mgr._listeners[EventType.WEB_FETCH]]
    assert "PluginWebFetch" in names


def test_web_fetch_uses_registered_provider_then_falls_back():
    from ragbase.services.web_search import WebSearchService

    svc = WebSearchService()
    svc.RegisterFn("prov-a", lambda url: f"PROV::{url}")
    mgr = EventManager()
    mgr.register(PluginWebFetch(web_search=svc))
    chat = ChatManage(
        web_search_enabled=True,
        web_fetch_enabled=True,
        web_search_provider_id="prov-a",
        web_fetch_top_n=1,
        rerank_result=[
            {
                "id": "https://a.example/1",
                "content": "snip",
                "knowledge_source": "web_search",
            }
        ],
    )
    assert mgr.trigger(EventType.WEB_FETCH, chat) is None
    assert chat.rerank_result[0]["content"] == "PROV::https://a.example/1"

    # 未注册 provider → 降级本地；注入本地假 fetch 验证仍可走完
    calls: list[str] = []
    mgr2 = EventManager()
    mgr2.register(
        PluginWebFetch(
            fetch_fn=lambda u: calls.append(u) or f"LOCAL::{u}",
            web_search=WebSearchService(),
        )
    )
    chat2 = ChatManage(
        web_search_enabled=True,
        web_fetch_enabled=True,
        web_search_provider_id="missing",
        web_fetch_top_n=1,
        rerank_result=[
            {
                "id": "https://b.example/2",
                "content": "snip",
                "knowledge_source": "web_search",
            }
        ],
    )
    assert mgr2.trigger(EventType.WEB_FETCH, chat2) is None
    assert calls == ["https://b.example/2"]
    assert chat2.rerank_result[0]["content"].startswith("LOCAL::")
