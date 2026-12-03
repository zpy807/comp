"""对照官方 web_pages / web_fetch straggler：落盘与批量落后取消。"""

from __future__ import annotations

import threading
import time

from weknora.agent.tools.registry import ToolContext, build_registry
from weknora.agent.tools.web import (
    MemoryWebPageSource,
    reset_web_fetch_cache_for_tests,
    set_web_fetch_loader_for_tests,
    set_web_fetch_page_source_for_tests,
    set_web_fetch_straggler_budget_for_tests,
)


def test_fetch_saved_page_survives_cache_eviction():
    reset_web_fetch_cache_for_tests()
    store = MemoryWebPageSource()
    set_web_fetch_page_source_for_tests(store)

    def loader(url, cancel_event):
        return "first line\nsecond line\nthird line"

    set_web_fetch_loader_for_tests(loader)
    reg = build_registry(["web_fetch"])
    ctx = ToolContext()
    saved = ""
    for i in range(9):
        r = reg.execute(
            ctx,
            "web_fetch",
            {"items": [{"url": f"https://example.com/{i}", "limit": 3}]},
        )
        assert r.success, r.error
        row = (r.data or {})["results"][0]
        if i == 0:
            saved = row["full_output_path"]
            assert saved.startswith("web://")
            assert saved in r.output
            assert "read_file" in r.output
    # 缓存最多 8 条；第 0 条被挤出后仍可从落盘读
    assert saved in store.pages
    body = store.Read(saved).decode("utf-8")
    assert "second line" in body

    store.fail = True

    def loader2(url, cancel_event):
        return "fetched despite storage failure"

    set_web_fetch_loader_for_tests(loader2)
    failed_save = reg.execute(
        ctx, "web_fetch", {"items": [{"url": "https://example.com/fail-save"}]}
    )
    assert failed_save.success
    assert "could not be saved" in failed_save.output


def test_slower_sibling_finishes_within_straggler_budget():
    reset_web_fetch_cache_for_tests()
    set_web_fetch_straggler_budget_for_tests(1.0)

    def loader(url, cancel_event):
        if url.endswith("/slow"):
            deadline = time.time() + 0.4
            while time.time() < deadline:
                if cancel_event is not None and cancel_event.is_set():
                    raise TimeoutError("cancelled")
                time.sleep(0.02)
            return "slow evidence"
        return "fast evidence"

    set_web_fetch_loader_for_tests(loader)
    reg = build_registry(["web_fetch"])
    started = time.time()
    r = reg.execute(
        ToolContext(),
        "web_fetch",
        {
            "items": [
                {"url": "https://example.com/fast"},
                {"url": "https://example.com/slow"},
            ]
        },
    )
    assert r.success, r.error
    assert time.time() - started < 2.0
    rows = (r.data or {})["results"]
    assert rows[0]["raw_content"] == "fast evidence"
    assert rows[1]["raw_content"] == "slow evidence"
    assert (r.data or {}).get("failed_count") == 0


def test_hung_sibling_cancelled_after_straggler_budget():
    reset_web_fetch_cache_for_tests()
    set_web_fetch_straggler_budget_for_tests(0.2)
    saw_cancel = threading.Event()

    def loader(url, cancel_event):
        if url.endswith("/hang"):
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    saw_cancel.set()
                    raise TimeoutError("timed out waiting for page snapshot")
                time.sleep(0.02)
        return "ready"

    set_web_fetch_loader_for_tests(loader)
    reg = build_registry(["web_fetch"])
    started = time.time()
    r = reg.execute(
        ToolContext(),
        "web_fetch",
        {
            "items": [
                {"url": "https://example.com/ok"},
                {"url": "https://example.com/hang"},
            ]
        },
    )
    assert time.time() - started < 2.0
    assert r.success
    rows = (r.data or {})["results"]
    assert rows[0]["status"] == "success"
    assert rows[1]["status"] == "failed"
    assert rows[1]["error_code"] == "timeout"
    assert saw_cancel.is_set()


def test_same_batch_continuation_uses_one_fetch():
    reset_web_fetch_cache_for_tests()
    calls = {"n": 0}

    def loader(url, cancel_event):
        calls["n"] += 1
        return "abcdefghij"

    set_web_fetch_loader_for_tests(loader)
    reg = build_registry(["web_fetch"])
    r = reg.execute(
        ToolContext(),
        "web_fetch",
        {
            "items": [
                {"url": "https://example.com/page", "limit": 4},
                {"url": "https://example.com/page", "offset": 4},
            ]
        },
    )
    assert r.success, r.error
    rows = (r.data or {})["results"]
    assert rows[0]["raw_content"] == "abcd"
    assert rows[1]["raw_content"] == "efghij"
    assert calls["n"] == 1
