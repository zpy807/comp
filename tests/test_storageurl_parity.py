"""官方同题：storageurl mode / holdback / StreamRewriter。"""

from __future__ import annotations

import pytest

from ragbase.storageurl.mode import (
    MODE_HANDLE,
    MODE_PUBLIC,
    DefaultMode,
    ErrPublicModeForbidden,
    ParseMode,
    ParseModeError,
    ResolveMode,
)
from ragbase.storageurl.rewriter import IsHTTPURL, NewRequestRewriter, NewRewriter
from ragbase.storageurl.stream import (
    MAX_INCOMPLETE_IMAGE_BYTES,
    FindIncompleteMarkdownImage,
    FindIncompleteRef,
    HoldbackCutoff,
    NewStreamRewriter,
)


def test_parse_mode_and_default(monkeypatch):
    assert ParseMode("") == MODE_HANDLE
    assert ParseMode("public") == MODE_PUBLIC
    assert ParseMode("HANDLE") == MODE_HANDLE
    with pytest.raises(ParseModeError):
        ParseMode("signed")

    monkeypatch.delenv("RESOURCE_URL_MODE", raising=False)
    assert DefaultMode() == MODE_HANDLE
    monkeypatch.setenv("RESOURCE_URL_MODE", "public")
    assert DefaultMode() == MODE_PUBLIC
    monkeypatch.setenv("RESOURCE_URL_MODE", "nope")
    assert DefaultMode() == MODE_HANDLE

    assert ResolveMode(None) == MODE_HANDLE
    assert ResolveMode("public") == MODE_PUBLIC
    with pytest.raises(ErrPublicModeForbidden):
        ResolveMode("public", kb_restricted=True)


def test_find_incomplete_and_holdback():
    assert FindIncompleteRef("![img](local://1/abc/img.png)") == -1
    assert FindIncompleteRef("text local://1/abc/img.png more text") == -1
    assert FindIncompleteRef("text ![img](local://1/abc/im") == 12
    assert FindIncompleteRef("text minio://") == 5
    assert FindIncompleteRef("just plain text http://example.com") == -1
    assert FindIncompleteRef("local://1/img.png") == 0

    assert FindIncompleteMarkdownImage("![img](local://1/a.png)") == -1
    assert FindIncompleteMarkdownImage("text ![alt](") == 5
    assert (
        FindIncompleteMarkdownImage(
            '![知识助理"知识库"管理视图界面](minio://wizard-test/10000/exports/c91cf852'
        )
        == 0
    )
    assert FindIncompleteMarkdownImage("![alt](see the figure below") == -1
    assert (
        FindIncompleteMarkdownImage("![alt](" + ("x" * MAX_INCOMPLETE_IMAGE_BYTES))
        == -1
    )

    complete = "plain text with complete ![img](local://1/img.png) content"
    assert HoldbackCutoff(complete) == len(complete)
    assert HoldbackCutoff("text ![img](local://1/abc/im") == 5
    assert HoldbackCutoff("text local://1/abc/im") == 5
    assert HoldbackCutoff("prefix ![alt](") == 7
    assert HoldbackCutoff("") == 0


def test_stream_rewriter_holds_split_reference():
    sr = NewStreamRewriter(
        NewRequestRewriter("public", lambda _ref: "https://cdn.example.com/x.png")
    )
    first = sr.Push("answer-1", "here it is: ![img](resource://xifDo7", flush=False)
    assert first == "here it is: "
    second = sr.Push("answer-1", "NTSL300Lp1goVutw) done", flush=False)
    assert second == "![img](https://cdn.example.com/x.png) done"
    assert sr.Push("answer-1", "", flush=True) == ""
    assert sr.FlushAll() == {}


def test_stream_rewriter_keys_independent_and_flush():
    sr = NewStreamRewriter(
        NewRequestRewriter("public", lambda _ref: "https://cdn.example.com/x.png")
    )
    assert sr.Push("a", "![x](resource://aaaa", flush=False) == ""
    assert sr.Push("b", "plain b", flush=False) == "plain b"
    assert (
        sr.Push("a", "bbbbccccdddddd)", flush=False)
        == "![x](https://cdn.example.com/x.png)"
    )

    meta = {"event_id": "answer-1", "is_fallback": True}
    sr2 = NewStreamRewriter(
        NewRequestRewriter("public", lambda _ref: "https://cdn.example.com/x.png")
    )
    assert (
        sr2.Push("answer-1", "tail ![img](resource://partial", flush=False, meta=meta)
        == "tail "
    )
    flushed = sr2.FlushAll()
    assert set(flushed) == {"answer-1"}
    assert flushed["answer-1"].content == "![img](https://cdn.example.com/x.png"
    assert flushed["answer-1"].meta == meta


def test_rewriter_forms_http_noop_and_memo():
    calls = {"n": 0}

    class Svc:
        def GetFileURL(self, ref: str) -> str:
            calls["n"] += 1
            return "https://cdn.example.com/signed.png"

    class Res:
        def ResolveFileService(self, ref: str):
            return Svc()

    w = NewRewriter(Res(), "TEST")
    inn = (
        "handle ![a](resource://xifDo7NTSL300Lp1goVutw) "
        "legacy ![b](minio://bucket/10000/exports/b.png) "
        "scoped ![c](storage://backend-a/cos://bucket/ap/10000/exports/c.png)"
    )
    out = w.String(inn)
    assert "resource://" not in out
    assert "minio://" not in out
    assert "storage://" not in out
    assert calls["n"] == 3

    http_in = "![a](https://example.com/a.png) and ![b](http://example.com/b.png)"
    assert w.String(http_in) == http_in

    class NonHttp:
        def GetFileURL(self, ref: str) -> str:
            return "storage://7cb970a6/oss://bucket/10000/exports/a.png"

    class NonHttpRes:
        def ResolveFileService(self, ref: str):
            return NonHttp()

    w2 = NewRewriter(NonHttpRes(), "TEST")
    ref_in = "![img](resource://xifDo7NTSL300Lp1goVutw)"
    assert w2.String(ref_in) == ref_in

    calls["n"] = 0
    w3 = NewRewriter(Res(), "TEST")
    ref = "resource://xifDo7NTSL300Lp1goVutw"
    w3.String(f"![a]({ref})")
    w3.String(f"![b]({ref})")
    assert calls["n"] == 1
    assert IsHTTPURL("HTTPS://cdn.example.com/x.png")


def test_disabled_passthrough():
    sr = NewStreamRewriter(NewRewriter(None, "TEST"))
    inn = "![img](resource://xifDo7"
    assert sr.Push("answer-1", inn, flush=False) == inn
    assert not sr.Enabled()


def test_continue_stream_rejects_invalid_resource_urls(tmp_path):
    from tests.test_agent_advanced_parity import _app
    from ragbase.agent.stream_queue import get_resume_hub

    c = _app(tmp_path)
    get_resume_hub().create(session_id="sess-ru", message_id="asst-ru")
    resp = c.get(
        "/api/v1/sessions/continue-stream/sess-ru",
        params={"message_id": "asst-ru", "resource_urls": "signed"},
    )
    assert resp.status_code == 400, resp.text
    assert "resource_urls" in resp.text
