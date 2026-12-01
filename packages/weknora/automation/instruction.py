"""指令模板渲染（对齐 Go internal/automation/instruction.go）。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo


@dataclass
class RunVars:
    now: datetime
    last_run_at: datetime | None = None
    last_success_at: datetime | None = None
    run_id: str = ""
    automation_name: str = ""
    location: Any = None


def _format_time(t: datetime | None, loc: Any) -> str:
    if t is None:
        return ""
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    if loc is None:
        loc = timezone.utc
    return t.astimezone(loc).isoformat()


def RenderInstruction(instruction: str, v: RunVars) -> str:
    loc = v.location or timezone.utc
    return (
        (instruction or "")
        .replace("{{now}}", _format_time(v.now, loc))
        .replace("{{last_run_at}}", _format_time(v.last_run_at, loc))
        .replace("{{last_success_at}}", _format_time(v.last_success_at, loc))
        .replace("{{run_id}}", v.run_id or "")
        .replace("{{automation_name}}", v.automation_name or "")
    )


_MAX_CARRIED = 4000


def RunQuery(instruction: str, v: RunVars, last_result: str = "") -> str:
    query = RenderInstruction(instruction, v)
    last = (last_result or "").strip()
    if not last:
        return query
    if len(last) > _MAX_CARRIED:
        last = last[:_MAX_CARRIED] + "…"
    return f"<previous_run_result>\n{last}\n</previous_run_result>\n\n{query}"


def RunNote(name: str, scheduled_at: datetime, loc: Any = None) -> str:
    return (
        f'This turn is a scheduled run of the automation "{name}", fired for '
        f"{_format_time(scheduled_at, loc or timezone.utc)}. No user is watching: "
        "do not ask clarifying questions; make reasonable assumptions, state them, "
        "and finish the task. Actions that need approval will wait for the owner."
    )
