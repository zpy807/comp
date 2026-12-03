"""对照官方 parent 租约：AcquireParent / CheckParent / 过期接管 / Poll 围栏。"""

from __future__ import annotations

import time

import pytest

from weknora.agent.collaboration import (
    CollaborationRuntime,
    ErrClosed,
    ErrConflict,
)


def test_renewal_due_matches_official_threshold():
    r = CollaborationRuntime(lease_seconds=30)
    now = 1_000_000.0
    assert r.renewal_due(now + 30, now) is False  # 满租约
    assert r.renewal_due(now + 15, now) is True  # 剩一半 < 2/3*30


def test_acquire_parent_rejects_live_lease_then_allows_after_expiry():
    r = CollaborationRuntime(lease_seconds=0.2)
    first = r.AcquireParent("g-lease")
    assert first.ParentOwner

    with pytest.raises(ErrConflict, match="already running"):
        r.AcquireParent("g-lease")

    r.CheckParent("g-lease", first.ParentOwner)

    group = r.get_group("g-lease")
    assert group is not None
    with group.lock:
        group.parent_lease = time.time() - 1
        group.root_query = "original user goal"

    with pytest.raises(ErrConflict):
        r.CheckParent("g-lease", first.ParentOwner)

    second = r.AcquireParent("g-lease")
    assert second.ParentOwner != first.ParentOwner
    assert second.Recovered is True

    with pytest.raises(ErrConflict):
        first.Poll()

    events = second.Poll()
    assert events
    assert events[0].kind == "recovered"
    assert "original user goal" in events[0].content

    second.End(False)
    group = r.get_group("g-lease")
    assert group is not None
    assert group.status == "cancelled"
    assert group.parent_owner == ""

    with pytest.raises(ErrClosed):
        r.AcquireParent("g-lease")


def test_release_parent_suspended_keeps_group_active():
    r = CollaborationRuntime(lease_seconds=5)
    b = r.AcquireParent("g-sus")
    b.End(True)
    group = r.get_group("g-sus")
    assert group is not None
    assert group.status == "active"
    assert group.parent_owner == ""
    # 租约已清，可再次获取
    nxt = r.AcquireParent("g-sus")
    assert nxt.ParentOwner


def test_renew_parent_extends_lease():
    r = CollaborationRuntime(lease_seconds=1.0)
    b = r.AcquireParent("g-renew")
    group = r.get_group("g-renew")
    assert group is not None
    with group.lock:
        # 人为压到「该续约」窗口
        group.parent_lease = time.time() + 0.2
        before = group.parent_lease
    r.renew_parent("g-renew", b.ParentOwner)
    with group.lock:
        assert group.parent_lease > before
