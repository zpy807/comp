"""对照官方 internal/stream/memory_manager_test.go + live-run 行为。"""

from __future__ import annotations

import pytest

from weknora.stream import (
    ErrLiveRunExists,
    MemoryStreamManager,
    NewMemoryStreamManager,
    StreamEvent,
)


def _append(m: MemoryStreamManager, session_id: str, message_id: str, *ids: str) -> None:
    for eid in ids:
        m.AppendEvent(session_id, message_id, StreamEvent(id=eid, content=eid))


def test_get_events_negative_offset_clamped_to_zero():
    m = NewMemoryStreamManager()
    _append(m, "s1", "m1", "e1", "e2", "e3")
    for offset in (-1, -100):
        events, next_off = m.GetEvents("s1", "m1", offset)
        assert next_off == 3
        assert [e.id for e in events] == ["e1", "e2", "e3"]


def test_get_steer_events_negative_offset_clamped_to_zero():
    m = NewMemoryStreamManager()
    m.AppendSteerEvents("s1", "m1", [StreamEvent(id="s1"), StreamEvent(id="s2")])
    events, next_off = m.GetSteerEvents("s1", "m1", -5)
    assert next_off == 2
    assert [e.id for e in events] == ["s1", "s2"]

    events, next_off = m.GetSteerEvents("nope", "nope", -5)
    assert next_off == 0 and events == []


def test_get_events_negative_offset_missing_stream():
    m = NewMemoryStreamManager()
    events, next_off = m.GetEvents("nope", "nope", -3)
    assert next_off == 0 and events == []


def test_get_events_positive_offsets_unchanged():
    m = NewMemoryStreamManager()
    _append(m, "s1", "m1", "e1", "e2", "e3")

    events, next_off = m.GetEvents("s1", "m1", 1)
    assert next_off == 3
    assert [e.id for e in events] == ["e2", "e3"]

    events, next_off = m.GetEvents("s1", "m1", 3)
    assert next_off == 3 and events == []

    events, next_off = m.GetEvents("s1", "m1", 99)
    assert next_off == 99 and events == []


def test_reset_events_keeps_steer():
    m = NewMemoryStreamManager()
    _append(m, "s1", "m1", "e1")
    m.AppendSteerEvents("s1", "m1", [StreamEvent(id="steer-1")])
    m.ResetEvents("s1", "m1")
    events, next_off = m.GetEvents("s1", "m1", 0)
    assert events == [] and next_off == 0
    steer, s_next = m.GetSteerEvents("s1", "m1", 0)
    assert [e.id for e in steer] == ["steer-1"] and s_next == 1


def test_steer_dedupe_update_delete():
    m = NewMemoryStreamManager()
    m.AppendSteerEvents(
        "s1",
        "m1",
        [StreamEvent(id="a", data={"x": 1}), StreamEvent(id="a"), StreamEvent(id="b")],
    )
    steer, n = m.GetSteerEvents("s1", "m1", 0)
    assert n == 2 and [e.id for e in steer] == ["a", "b"]

    assert m.UpdateSteerEventData("s1", "m1", "a", {"consumed": True}) is True
    steer, _ = m.GetSteerEvents("s1", "m1", 0)
    assert steer[0].data.get("consumed") is True
    assert steer[0].data.get("x") == 1

    assert m.DeleteSteerEvent("s1", "m1", "a") is False  # consumed
    assert m.DeleteSteerEvent("s1", "m1", "b") is True
    steer, n = m.GetSteerEvents("s1", "m1", 0)
    assert n == 1 and steer[0].id == "a"


def test_live_run_set_claim_clear():
    m = NewMemoryStreamManager()
    m.SetLiveRun("sess-1", "assist-1", "req-1")
    assert m.GetLiveRun("sess-1") == ("assist-1", "req-1")
    # 同助手再设：允许
    m.SetLiveRun("sess-1", "assist-1", "req-1b")
    with pytest.raises(ErrLiveRunExists):
        m.SetLiveRun("sess-1", "assist-2", "req-2")
    m.ClaimLiveRun("sess-1", "assist-2", "req-2")
    assert m.GetLiveRun("sess-1") == ("assist-2", "req-2")
    m.ClearLiveRun("sess-1", "assist-1")  # 不匹配，保留
    assert m.GetLiveRun("sess-1") == ("assist-2", "req-2")
    m.ClearLiveRun("sess-1", "assist-2")
    assert m.GetLiveRun("sess-1") == ("", "")


def test_drop_message_streams():
    m = NewMemoryStreamManager()
    _append(m, "s1", "m1", "e1")
    _append(m, "s1", "m2", "e2")
    m.SetLiveRun("s1", "m1", "r1")
    m.DropMessageStreams("s1", ["m1"])
    assert m.GetEvents("s1", "m1", 0) == ([], 0)
    events, n = m.GetEvents("s1", "m2", 0)
    assert n == 1 and events[0].id == "e2"
    assert m.GetLiveRun("s1") == ("", "")


def test_continue_stream_reads_memory_stream_manager(tmp_path):
    """对照官方：continue-stream 从 StreamManager.GetEvents 回放，不依赖队列唤醒。"""
    from tests.test_agent_advanced_parity import _app
    from weknora.stream import (
        StreamEvent,
        get_stream_manager,
        reset_stream_manager_for_tests,
    )

    c = _app(tmp_path)
    reset_stream_manager_for_tests()
    mgr = get_stream_manager()
    mgr.AppendEvent(
        "sess-msm",
        "asst-msm",
        StreamEvent(
            id="r1",
            type="agent_query",
            data={"resume_pending_id": "p-msm"},
        ),
    )
    mgr.AppendEvent(
        "sess-msm",
        "asst-msm",
        StreamEvent(
            id="r1",
            type="answer",
            content="hello from stream manager",
            done=True,
        ),
    )
    mgr.AppendEvent(
        "sess-msm",
        "asst-msm",
        StreamEvent(
            id="r1",
            type="complete",
            done=True,
            data={"final_content": "hello from stream manager"},
        ),
    )

    resp = c.get(
        "/api/v1/sessions/continue-stream/sess-msm",
        params={"message_id": "asst-msm", "resume_pending_id": "p-msm"},
    )
    assert resp.status_code == 200, resp.text
    assert "hello from stream manager" in resp.text
    assert "complete" in resp.text
