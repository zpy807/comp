"""对照官方 Binding：父邮箱游标、wait 只通知、父租约围栏。"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable

if TYPE_CHECKING:
    from weknora.agent.collaboration.runtime import CollaborationRuntime, Event


class ErrInput(Exception):
    """对照官方：新用户输入打断 wait，不是执行失败。"""


@dataclass
class Binding:
    runtime: CollaborationRuntime
    group_id: str
    child_task_id: str = ""
    ParentOwner: str = ""
    Recovered: bool = False
    Seen: int = 0
    WaitCursor: int = 0
    HasInput: Callable[[], bool] | None = None

    @property
    def is_child(self) -> bool:
        return bool(self.child_task_id)

    def Poll(self) -> list[Event]:
        """读未见事件并推进模型投递游标 Seen；父侧校验租约。"""
        from weknora.agent.collaboration.runtime import ErrClosed, ErrConflict, Event

        group = self.runtime.get_group(self.group_id)
        if group is None:
            return []
        with group.lock:
            if not self.child_task_id:
                if group.status != "active":
                    raise ErrClosed("collaboration is closed")
                if self.ParentOwner and (
                    group.parent_owner != self.ParentOwner
                    or time.time() > group.parent_lease
                ):
                    raise ErrConflict("parent lease conflict")
            out: list[Event] = []
            if self.Recovered and not self.child_task_id:
                goal = group.root_query or "unfinished delegation"
                out.append(
                    Event(
                        sequence=0,
                        from_name="runtime",
                        kind="recovered",
                        content=(
                            "Recovered an unfinished delegation. Original task: "
                            f"{goal}. Review its durable results and current states "
                            "before continuing."
                        ),
                    )
                )
                self.Recovered = False
            out.extend(e for e in group.events if e.sequence > self.Seen)
            self.Seen = group.next_sequence
            return list(out)

    def Wait(self, after: int, duration: float) -> bool:
        """等 sequence > after 的新事件；可被 HasInput 打断。"""
        deadline = time.time() + max(0.0, float(duration))
        while True:
            if self.HasInput is not None and self.HasInput():
                raise ErrInput()
            group = self.runtime.get_group(self.group_id)
            if group is not None:
                with group.lock:
                    if any(e.sequence > after for e in group.events):
                        return True
            if time.time() >= deadline:
                return False
            time.sleep(0.05)

    def MessageParent(self, key: str, content: str) -> None:
        if not self.child_task_id:
            raise ValueError("only child agents can address /root")
        self.runtime.message_parent(
            group_id=self.group_id,
            child_task_id=self.child_task_id,
            key=key,
            content=content,
        )

    def End(self, suspended: bool = False) -> None:
        """对照 Binding.End：释放父租约；非挂起则关组。"""
        if self.child_task_id or not self.ParentOwner:
            return
        self.runtime.release_parent(
            self.group_id,
            self.ParentOwner,
            close=not suspended,
        )
