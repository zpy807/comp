"""对照官方 SessionBusyGate / KnowledgeQA 回合租约。"""

from __future__ import annotations

import pytest

from ragbase.services.session_busy_gate import (
    ErrRewindSourceBusy,
    ErrSessionRewindLocked,
    SessionBusyGate,
)
from ragbase.services.session_knowledge_qa import knowledge_qa
from ragbase.services.session_turn import hold_session_turn, reject_send_if_rewinding


def test_hold_send_blocks_rewind():
    gate = SessionBusyGate()
    release, err = gate.HoldSend("s1")
    assert err is None
    unlock, err2 = gate.TryLockRewind("s1")
    assert isinstance(err2, ErrRewindSourceBusy)
    unlock()
    release()
    unlock2, err3 = gate.TryLockRewind("s1")
    assert err3 is None
    unlock2()


def test_rewind_blocks_send():
    gate = SessionBusyGate()
    unlock, err = gate.TryLockRewind("s1")
    assert err is None
    assert gate.RewindHeld("s1") is True
    release, err2 = gate.HoldSend("s1")
    assert isinstance(err2, ErrSessionRewindLocked)
    release()
    unlock()
    assert gate.RewindHeld("s1") is False


def test_reject_send_if_rewinding():
    gate = SessionBusyGate()
    unlock, _ = gate.TryLockRewind("sess")
    with pytest.raises(ErrSessionRewindLocked):
        reject_send_if_rewinding("sess", gate=gate)
    unlock()
    reject_send_if_rewinding("sess", gate=gate)


def test_knowledge_qa_holds_and_releases_turn(monkeypatch):
    gate = SessionBusyGate()
    held = {"n": 0}

    def fake_pipeline(**kwargs):
        release, err = gate.HoldSend("dup")
        # 入口已占用时，二次 HoldSend 仍应成功（允许嵌套 sendRefs）
        assert err is None
        held["n"] = gate._states["qa-sess"].send_refs
        release()
        yield 'data: {"response_type":"answer","content":"ok"}\n\n'

    monkeypatch.setattr(
        "ragbase.services.session_knowledge_qa.run_knowledge_qa_pipeline",
        fake_pipeline,
    )
    monkeypatch.setattr(
        "ragbase.services.session_knowledge_qa.hold_session_turn",
        lambda session_id, config_id="": gate.HoldSend(session_id),
    )
    monkeypatch.setattr(
        "ragbase.services.session_knowledge_qa.reject_send_if_rewinding",
        lambda session_id: reject_send_if_rewinding(session_id, gate=gate),
    )

    chunks = list(
        knowledge_qa(
            session=None,
            retrieve=None,
            query="hi",
            knowledge_base_ids=[],
            session_id="qa-sess",
        )
    )
    assert chunks
    assert "qa-sess" not in gate._states  # 已释放


def test_knowledge_qa_skips_hold_when_lease_already_held(monkeypatch):
    gate = SessionBusyGate()
    release, err = gate.HoldSend("pre")
    assert err is None
    called = {"hold": 0}

    def fake_hold(session_id, config_id=""):
        called["hold"] += 1
        return gate.HoldSend(session_id)

    monkeypatch.setattr(
        "ragbase.services.session_knowledge_qa.hold_session_turn", fake_hold
    )
    monkeypatch.setattr(
        "ragbase.services.session_knowledge_qa.run_knowledge_qa_pipeline",
        lambda **kwargs: iter(['data: {"response_type":"answer","content":"x"}\n\n']),
    )
    list(
        knowledge_qa(
            session=None,
            retrieve=None,
            query="hi",
            knowledge_base_ids=[],
            session_id="pre",
            turn_lease_held=True,
        )
    )
    assert called["hold"] == 0
    release()


def test_hold_session_turn_helper():
    release, err = hold_session_turn("")
    assert err is None
    release()
