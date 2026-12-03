"""对照官方 coalesceReplayEvents 同题金标。"""

from __future__ import annotations

from weknora.agent.continue_stream_coalesce import coalesce_replay_events


def _chunk(eid: str, rtype: str, content: str, *, done: bool = False, **extra) -> dict:
    data = {"event_id": eid}
    data.update(extra)
    return {
        "id": eid,
        "response_type": rtype,
        "content": content,
        "done": done,
        "data": data,
    }


def test_coalesce_merges_one_segment():
    a = _chunk("think-1", "thinking", "Let ")
    b = _chunk("think-1", "thinking", "me ")
    c = _chunk("think-1", "thinking", "see.")
    a["timestamp"] = 1
    b["timestamp"] = 2
    c["timestamp"] = 3
    b["data"]["is_fallback"] = True

    got = coalesce_replay_events([a, b, c])
    assert len(got) == 1
    assert got[0]["content"] == "Let me see."
    assert got[0]["id"] == "think-1"
    assert got[0]["done"] is False
    assert got[0]["timestamp"] == 3
    assert got[0]["data"]["is_fallback"] is True
    # 入参不被改写
    assert a["content"] == "Let "
    assert "is_fallback" not in a["data"]


def test_coalesce_done_chunk_keeps_own_frame():
    got = coalesce_replay_events(
        [
            _chunk("ans-1", "answer", "The answer "),
            _chunk("ans-1", "answer", "is 42."),
            _chunk("ans-1", "answer", "", done=True, duration_ms=1200),
            _chunk("ans-2", "answer", "Next."),
        ]
    )
    assert len(got) == 3
    assert got[0]["content"] == "The answer is 42."
    assert got[0]["done"] is False
    assert got[1]["done"] is True
    assert got[1]["data"]["duration_ms"] == 1200
    assert got[2]["content"] == "Next."


def test_coalesce_other_segment_or_type_ends_run():
    got = coalesce_replay_events(
        [
            _chunk("think-1", "thinking", "a"),
            _chunk("think-2", "thinking", "b"),
            _chunk("think-1", "thinking", "c"),
            _chunk("ans-1", "answer", "d"),
            {
                "id": "tool-1",
                "response_type": "tool_call",
                "content": "Calling tool: search",
                "done": False,
                "data": {"tool": "search"},
            },
            _chunk("ans-1", "answer", "e"),
            _chunk("ans-1", "thinking", "f"),
            {"id": "complete-1", "response_type": "complete", "content": "", "done": True, "data": {}},
        ]
    )
    assert len(got) == 8
    assert [g["content"] for g in got] == [
        "a",
        "b",
        "c",
        "d",
        "Calling tool: search",
        "e",
        "f",
        "",
    ]


def test_coalesce_short_inputs():
    assert coalesce_replay_events([]) == []
    one = [_chunk("ans-1", "answer", "x")]
    assert coalesce_replay_events(one) == one
