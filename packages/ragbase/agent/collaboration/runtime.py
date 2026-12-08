"""进程内多 Agent 协作运行时。"""

from __future__ import annotations

import json
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable
from ragbase.agent.types import ToolResult
from ragbase.services.util import new_id

MAX_CONCURRENT_CHILDREN = 3
MAX_CHILDREN_PER_GROUP = 16
MAX_TURNS_PER_CHILD = 8
MAX_MESSAGE_BYTES = 16000
MAX_REQUEST_KEYS = 512
# 对照官方 taskName
_TASK_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,47}$")
_TERMINAL = frozenset({"succeeded", "failed", "interrupted", "cancelled"})


@dataclass
class Event:
    """对照官方父邮箱事件：有序、可 Poll。"""

    sequence: int
    from_name: str
    kind: str
    content: str = ""
    run_id: str = ""


@dataclass
class ChildTask:
    id: str
    name: str
    session_id: str
    query: str
    status: str = "queued"  # queued|running|succeeded|failed|interrupted
    result: str = ""
    error: str = ""
    mailbox: list[str] = field(default_factory=list)
    agent_id: str = ""
    turns: int = 1
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)


@dataclass
class Group:
    id: str
    parent_session_id: str = ""
    revision: int = 0
    tasks: dict[str, ChildTask] = field(default_factory=dict)
    events: list[Event] = field(default_factory=list)
    next_sequence: int = 0
    requests: dict[str, str] = field(default_factory=dict)
    # 对照官方 Group.Status / ParentOwner / ParentLease
    status: str = "active"  # active|closed|cancelled
    parent_owner: str = ""
    parent_lease: float = 0.0
    root_query: str = ""
    lock: threading.Lock = field(default_factory=threading.Lock)


class ErrConflict(Exception):
    """对照官方 ErrConflict：租约失效或被其它父引擎接管。"""


class ErrClosed(Exception):
    """对照官方 ErrClosed：协作组已关闭。"""


class CollaborationRuntime:
    def __init__(
        self,
        *,
        max_concurrent: int = MAX_CONCURRENT_CHILDREN,
        lease_seconds: float = 30.0,
    ):
        self.max_concurrent = max_concurrent
        self.lease_seconds = max(0.1, float(lease_seconds))
        self._groups: dict[str, Group] = {}
        self._lock = threading.Lock()
        self._running = 0
        self._runners: dict[str, Callable[[ChildTask], str] | None] = {}
        self._emitters: dict[str, Callable[[dict[str, Any]], None] | None] = {}

    def renewal_due(self, lease_until: float, now: float | None = None) -> bool:
        """对照 renewalDue：剩余不足租约 2/3 时续约。"""
        now = time.time() if now is None else float(now)
        return (float(lease_until) - now) < (self.lease_seconds * 2 / 3)

    def AcquireParent(self, group_id: str = "", *, parent_session_id: str = "") -> Binding:
        """对照 AcquireParent：持有未过期租约则拒绝；过期可接管。"""
        from ragbase.agent.collaboration.binding import Binding

        group = self.ensure_group(group_id, parent_session_id=parent_session_id)
        owner = new_id()
        recovered = False
        with group.lock:
            if group.status != "active":
                raise ErrClosed("collaboration is closed")
            if group.parent_owner and time.time() < group.parent_lease:
                raise ErrConflict("the parent task is already running")
            recovered = bool(group.parent_owner) or bool(group.events) or bool(group.tasks)
            group.parent_owner = owner
            group.parent_lease = time.time() + self.lease_seconds
        return Binding(
            runtime=self,
            group_id=group.id,
            ParentOwner=owner,
            Recovered=recovered,
        )

    def CheckParent(self, group_id: str, owner: str) -> None:
        """对照 CheckParent：状态/所有者/租约任一不对即冲突。"""
        group = self.get_group(group_id)
        if group is None:
            raise ErrConflict("parent lease conflict")
        with group.lock:
            if (
                group.status != "active"
                or group.parent_owner != owner
                or time.time() > group.parent_lease
            ):
                raise ErrConflict("parent lease conflict")

    def renew_parent(self, group_id: str, owner: str) -> None:
        group = self.get_group(group_id)
        if group is None:
            raise ErrConflict("parent lease conflict")
        with group.lock:
            if group.status != "active" or group.parent_owner != owner:
                raise ErrConflict("parent lease conflict")
            now = time.time()
            if now > group.parent_lease:
                raise ErrConflict("parent lease conflict")
            if self.renewal_due(group.parent_lease, now):
                group.parent_lease = now + self.lease_seconds

    def release_parent(self, group_id: str, owner: str, *, close: bool = False) -> None:
        """对照 Binding.End：清租约；close 时关组。"""
        group = self.get_group(group_id)
        if group is None:
            return
        with group.lock:
            if group.parent_owner != owner:
                return
            group.parent_owner = ""
            group.parent_lease = 0.0
            if close and group.status == "active":
                group.status = "cancelled"

    def ensure_group(self, group_id: str = "", *, parent_session_id: str = "") -> Group:
        gid = group_id or new_id()
        with self._lock:
            g = self._groups.get(gid)
            if g is None:
                g = Group(id=gid, parent_session_id=parent_session_id)
                self._groups[gid] = g
            return g

    def get_group(self, group_id: str) -> Group | None:
        with self._lock:
            return self._groups.get(group_id)

    def status_payload(self, group: Group) -> dict[str, Any]:
        with group.lock:
            tasks = [
                {
                    "id": t.id,
                    "name": t.name,
                    "session_id": t.session_id,
                    "status": t.status,
                    "result": (t.result or "")[:500],
                    "error": t.error,
                }
                for t in group.tasks.values()
            ]
            return {
                "group_id": group.id,
                "revision": group.revision,
                "tasks": tasks,
            }

    def _bump(self, group: Group) -> dict[str, Any]:
        with group.lock:
            group.revision += 1
        return self.status_payload(group)

    def _publish_locked(
        self,
        group: Group,
        *,
        from_name: str,
        kind: str,
        content: str = "",
        run_id: str = "",
    ) -> Event:
        """调用方已持有 group.lock。"""
        group.next_sequence += 1
        ev = Event(
            sequence=group.next_sequence,
            from_name=from_name,
            kind=kind,
            content=content,
            run_id=run_id,
        )
        group.events.append(ev)
        group.revision += 1
        return ev

    def publish_terminal(self, group: Group, task: ChildTask) -> None:
        """子任务终态写入父邮箱（对照 publish）。"""
        with group.lock:
            if task.status not in _TERMINAL:
                return
            # 避免重复终态事件
            for ev in group.events:
                if ev.run_id == task.id and ev.kind in _TERMINAL:
                    return
            self._publish_locked(
                group,
                from_name=task.name,
                kind=task.status,
                content=task.result or task.error or task.status,
                run_id=task.id,
            )

    def message_parent(
        self,
        *,
        group_id: str,
        child_task_id: str,
        key: str,
        content: str,
    ) -> ToolResult:
        """对照 MessageParent：子→/root，按 tool-call key 幂等。"""
        text = str(content or "")
        req_key = str(key or "").strip()
        if not req_key or len(req_key) > 512:
            return ToolResult(success=False, error="invalid message", output="invalid message")
        if not text.strip() or len(text.encode("utf-8")) > MAX_MESSAGE_BYTES:
            return ToolResult(success=False, error="invalid message", output="invalid message")
        group = self.get_group(group_id)
        if group is None:
            return ToolResult(success=False, error="group not found", output="group not found")
        with group.lock:
            task = group.tasks.get(child_task_id)
            if task is None:
                return ToolResult(success=False, error="task not found", output="task not found")
            if task.status in _TERMINAL:
                return ToolResult(
                    success=False,
                    error="collaboration is closed",
                    output="collaboration is closed",
                )
            if req_key in group.requests:
                return ToolResult(success=True, output="message queued", data={"deduped": True})
            if len(group.requests) >= MAX_REQUEST_KEYS:
                return ToolResult(
                    success=False,
                    error="message budget exhausted",
                    output="message budget exhausted",
                )
            ev = self._publish_locked(
                group,
                from_name=task.name,
                kind="message",
                content=text,
                run_id=task.id,
            )
            group.requests[req_key] = str(ev.sequence)
            task.updated_at = time.time()
            from_name = task.name
            seq = ev.sequence
        return ToolResult(
            success=True,
            output="message queued",
            data={"sequence": seq, "from": from_name},
        )

    def spawn(
        self,
        *,
        group_id: str,
        name: str,
        query: str,
        agent_id: str = "",
        parent_session_id: str = "",
        runner: Callable[[ChildTask], str] | None = None,
        emit_status: Callable[[dict[str, Any]], None] | None = None,
    ) -> ToolResult:
        group = self.ensure_group(group_id, parent_session_id=parent_session_id)
        task_name = (name or "").strip()
        message = str(query or "")
        if not _TASK_NAME_RE.match(task_name):
            return ToolResult(
                success=False,
                error="invalid task name, request id or task (maximum 16000 bytes)",
                output="invalid task_name",
            )
        if not message.strip() or len(message.encode("utf-8")) > MAX_MESSAGE_BYTES:
            return ToolResult(
                success=False,
                error="invalid task name, request id or task (maximum 16000 bytes)",
                output="message is empty or too large",
            )
        with group.lock:
            if len(group.tasks) >= MAX_CHILDREN_PER_GROUP:
                return ToolResult(
                    success=False,
                    error="maximum 16 child agents per task",
                    output="maximum 16 child agents per task",
                )
            if any(t.name == task_name for t in group.tasks.values()):
                return ToolResult(
                    success=False,
                    error="task name already exists",
                    output="任务名已存在",
                )
            task = ChildTask(
                id=new_id(),
                name=task_name,
                session_id=new_id(),
                query=message,
                agent_id=agent_id,
                status="queued",
                turns=1,
            )
            group.tasks[task.id] = task
        self._runners[task.id] = runner
        self._emitters[task.id] = emit_status
        payload = self._bump(group)
        if emit_status:
            emit_status(payload)
        # 对照官方：可挂到 16 个实例，同时执行最多 3 个，其余排队
        self._pump()
        return ToolResult(
            success=True,
            output=f"已启动子 Agent {task.name} ({task.id})",
            data={
                "task_id": task.id,
                "member_id": task.id,
                "task_name": task.name,
                "agent_path": f"/root/{task.name}",
                "session_id": task.session_id,
                "group_id": group.id,
                **payload,
            },
        )

    def _pump(self) -> None:
        """把排队任务填进并发槽（最多同时跑 max_concurrent 个）。"""
        while True:
            with self._lock:
                if self._running >= self.max_concurrent:
                    return
                groups = list(self._groups.values())
            claimed = None
            for g in groups:
                with g.lock:
                    for t in g.tasks.values():
                        if t.status != "queued":
                            continue
                        # 先占位，避免两个 pump 抢同一任务
                        t.status = "running"
                        t.updated_at = time.time()
                        claimed = (g, t)
                        break
                if claimed is not None:
                    break
            if claimed is None:
                return
            group, task = claimed
            with self._lock:
                if self._running >= self.max_concurrent:
                    # 并发已满：退回排队，等有槽再 pump
                    with group.lock:
                        if task.status == "running":
                            task.status = "queued"
                    return
                self._running += 1
                runner = self._runners.get(task.id)
                emit_status = self._emitters.get(task.id)
            if emit_status:
                emit_status(self._bump(group))
            self._start_worker(group, task, runner=runner, emit_status=emit_status)

    def _start_worker(
        self,
        group: Group,
        task: ChildTask,
        *,
        runner: Callable[[ChildTask], str] | None = None,
        emit_status: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        def _worker() -> None:
            try:
                with group.lock:
                    if task.status == "interrupted":
                        return
                    # _pump 可能已标成 running
                    task.status = "running"
                    task.updated_at = time.time()
                if emit_status:
                    emit_status(self._bump(group))
                try:
                    if runner is not None:
                        out = runner(task)
                    else:
                        out = self._default_runner(task)
                    with group.lock:
                        if task.status == "interrupted":
                            task.error = task.error or "interrupted"
                        else:
                            task.status = "succeeded"
                            task.result = out or ""
                        task.updated_at = time.time()
                except Exception as exc:  # noqa: BLE001
                    with group.lock:
                        task.status = "failed"
                        task.error = str(exc)
                        task.updated_at = time.time()
                self.publish_terminal(group, task)
                if emit_status:
                    emit_status(self.status_payload(group))
            finally:
                with self._lock:
                    self._running = max(0, self._running - 1)
                    self._runners.pop(task.id, None)
                    self._emitters.pop(task.id, None)
                self._pump()

        threading.Thread(target=_worker, name=f"child-{task.name}", daemon=True).start()

    def _default_runner(self, task: ChildTask) -> str:
        # 无外部引擎时：简单复述查询，便于测试
        time.sleep(0.05)
        extra = ""
        with threading.Lock():
            if task.mailbox:
                extra = " | mailbox: " + " ; ".join(task.mailbox)
        return f"child completed: {task.query}{extra}"

    def list_agents(self, *, group_id: str) -> ToolResult:
        group = self.get_group(group_id) or self.ensure_group(group_id)
        payload = self.status_payload(group)
        return ToolResult(
            success=True,
            output=str(payload),
            data=payload,
        )

    def wait_agent(
        self,
        *,
        group_id: str,
        task_id: str = "",
        name: str = "",
        timeout: float = 30.0,
        emit_status: Callable[[dict[str, Any]], None] | None = None,
        binding: Any = None,
        has_input: Callable[[], bool] | None = None,
    ) -> ToolResult:
        """对照官方 wait_agent：等父邮箱新事件，只回 flags；正文留给 Poll。

        task_id/name 若给出：先确认任务存在，并确保其终态会进 Events。
        """
        from ragbase.agent.collaboration.binding import Binding, ErrInput

        group = self.get_group(group_id)
        if group is None:
            return ToolResult(success=False, error="group not found", output="group not found")
        timeout = max(0.1, float(timeout))
        target = self._find_task(group, task_id=task_id, name=name) if (task_id or name) else None
        if (task_id or name) and target is None:
            return ToolResult(success=False, error="task not found", output="task not found")

        b: Binding
        if isinstance(binding, Binding):
            b = binding
        else:
            b = Binding(self, group_id, HasInput=has_input)
        if has_input is not None:
            b.HasInput = has_input

        after = max(int(b.WaitCursor), int(b.Seen))
        interrupted = False
        try:
            updated = b.Wait(after, timeout)
        except ErrInput:
            updated = False
            interrupted = True

        # 指定子任务时：若已终态但尚未发事件（竞态），补发
        if target is not None and target.status in _TERMINAL:
            self.publish_terminal(group, target)
            if not updated and not interrupted:
                with group.lock:
                    updated = any(e.sequence > after for e in group.events)

        if emit_status and updated:
            emit_status(self.status_payload(group))

        with group.lock:
            b.WaitCursor = group.next_sequence
        flags = {
            "updated": bool(updated),
            "timed_out": (not updated) and (not interrupted),
            "interrupted": bool(interrupted),
        }
        return ToolResult(
            success=True,
            output=json.dumps(flags, ensure_ascii=False, separators=(",", ":")),
            data=flags,
        )

    def send_message(
        self,
        *,
        group_id: str,
        message: str,
        task_id: str = "",
        name: str = "",
        target: str = "",
        child_task_id: str = "",
        request_key: str = "",
    ) -> ToolResult:
        text = str(message or "")
        if not text.strip() or len(text.encode("utf-8")) > MAX_MESSAGE_BYTES:
            return ToolResult(
                success=False,
                error="message is empty or too large",
                output="message is empty or too large",
            )
        # 对照官方：子只能打 /root
        if (target or "").strip() == "/root":
            if not child_task_id:
                return ToolResult(
                    success=False,
                    error="only child agents can address /root",
                    output="only child agents can address /root",
                )
            return self.message_parent(
                group_id=group_id,
                child_task_id=child_task_id,
                key=request_key or new_id(),
                content=text,
            )
        group = self.get_group(group_id)
        if group is None:
            return ToolResult(success=False, error="group not found", output="group not found")
        if child_task_id and (target or "").strip() not in ("", "/root"):
            return ToolResult(
                success=False,
                error="child agents may only send messages to /root",
                output="child agents may only send messages to /root",
            )
        task = self._find_task(group, task_id=task_id, name=name, target=target)
        if task is None:
            return ToolResult(success=False, error="task not found", output="task not found")
        with group.lock:
            task.mailbox.append(text)
            task.updated_at = time.time()
        return ToolResult(
            success=True,
            output="message queued",
            data={"task_id": task.id, "mailbox_size": len(task.mailbox), **self._bump(group)},
        )

    def followup_task(
        self,
        *,
        group_id: str,
        query: str,
        task_id: str = "",
        name: str = "",
        target: str = "",
        runner: Callable[[ChildTask], str] | None = None,
        emit_status: Callable[[dict[str, Any]], None] | None = None,
    ) -> ToolResult:
        message = str(query or "")
        if not message.strip() or len(message.encode("utf-8")) > MAX_MESSAGE_BYTES:
            return ToolResult(
                success=False,
                error="message is empty or too large",
                output="message is empty or too large",
            )
        group = self.get_group(group_id)
        if group is None:
            return ToolResult(success=False, error="group not found", output="group not found")
        task = self._find_task(group, task_id=task_id, name=name, target=target)
        if task is None:
            return ToolResult(success=False, error="task not found", output="task not found")
        with group.lock:
            if task.status in ("queued", "running", "waiting"):
                task.mailbox.append(message)
                return ToolResult(
                    success=True,
                    output="followup queued to running task",
                    data={"task_id": task.id, **self._bump(group)},
                )
            if task.turns >= MAX_TURNS_PER_CHILD:
                return ToolResult(
                    success=False,
                    error="maximum 8 turns per child",
                    output="maximum 8 turns per child",
                )
            task.query = message
            task.status = "queued"
            task.result = ""
            task.error = ""
            task.turns += 1
        self._runners[task.id] = runner
        self._emitters[task.id] = emit_status
        payload = self._bump(group)
        if emit_status:
            emit_status(payload)
        self._pump()
        return ToolResult(
            success=True,
            output=f"followup started for {task.name}",
            data={"task_id": task.id, "turns": task.turns, **payload},
        )

    def interrupt_agent(
        self,
        *,
        group_id: str,
        task_id: str = "",
        name: str = "",
        target: str = "",
        emit_status: Callable[[dict[str, Any]], None] | None = None,
    ) -> ToolResult:
        group = self.get_group(group_id)
        if group is None:
            return ToolResult(success=False, error="group not found", output="group not found")
        task = self._find_task(group, task_id=task_id, name=name, target=target)
        if task is None:
            return ToolResult(success=False, error="task not found", output="task not found")
        with group.lock:
            task.status = "interrupted"
            task.error = "interrupted by parent"
            task.updated_at = time.time()
        self.publish_terminal(group, task)
        payload = self.status_payload(group)
        if emit_status:
            emit_status(payload)
        return ToolResult(
            success=True,
            output="interrupted",
            data={"task_id": task.id, "cancellation_requested": True, **payload},
        )

    @staticmethod
    def _find_task(
        group: Group,
        *,
        task_id: str = "",
        name: str = "",
        target: str = "",
    ) -> ChildTask | None:
        raw = (target or name or "").strip()
        if raw.startswith("/root/"):
            raw = raw[len("/root/") :]
        with group.lock:
            if task_id and task_id in group.tasks:
                return group.tasks[task_id]
            if target and target in group.tasks:
                return group.tasks[target]
            if raw:
                for t in group.tasks.values():
                    if t.name == raw or t.id == raw:
                        return t
            return None

    def clear(self) -> None:
        with self._lock:
            self._groups.clear()
            self._running = 0
            self._runners.clear()
            self._emitters.clear()


_RUNTIME = CollaborationRuntime()


def get_collaboration_runtime() -> CollaborationRuntime:
    return _RUNTIME


def reset_collaboration_for_tests() -> None:
    _RUNTIME.clear()
