"""对照官方 coalesceReplayEvents：续跑回放时合并同段未完成的增量帧。"""

from __future__ import annotations

from typing import Any

# 对照 deltaResponseTypes：客户端按 event_id 累加的增量类型
_DELTA_TYPES = frozenset({"answer", "thinking", "reflection"})


def _event_id(ev: dict[str, Any]) -> str:
    data = ev.get("data") or {}
    return str(ev.get("id") or data.get("event_id") or "")


def _event_type(ev: dict[str, Any]) -> str:
    return str(ev.get("response_type") or ev.get("type") or "")


def coalesce_replay_events(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """合并连续、同类型、同 id、且未 done 的增量内容成一帧。

    对照官方：done 帧、换类型/换段、非增量事件各自独立；不改动入参事件。
    """
    if len(events) < 2:
        return list(events)

    out: list[dict[str, Any]] = []
    run_parts: list[str] = []
    open_run = False

    def close_run() -> None:
        nonlocal open_run, run_parts
        if open_run:
            out[-1]["content"] = "".join(run_parts)
            run_parts = []
            open_run = False

    for ev in events:
        rtype = _event_type(ev)
        done = bool(ev.get("done"))
        mergeable = rtype in _DELTA_TYPES and not done
        if open_run:
            last = out[-1]
            if (
                mergeable
                and _event_type(last) == rtype
                and _event_id(last) == _event_id(ev)
            ):
                run_parts.append(str(ev.get("content") or ""))
                if "timestamp" in ev:
                    last["timestamp"] = ev["timestamp"]
                extra = ev.get("data") or {}
                if extra:
                    merged = dict(last.get("data") or {})
                    merged.update(extra)
                    last["data"] = merged
                continue
            close_run()
        # 浅拷贝外壳，避免改到队列里存着的原事件
        frame = dict(ev)
        if isinstance(ev.get("data"), dict):
            frame["data"] = dict(ev["data"])
        out.append(frame)
        if mergeable:
            run_parts.append(str(ev.get("content") or ""))
            open_run = True
    close_run()
    return out


__all__ = ["coalesce_replay_events"]
