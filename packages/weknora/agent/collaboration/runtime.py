"""进程内多 Agent 协作运行时。"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable
from uuid import uuid4

from weknora.agent.types import ToolResult
from weknora.services.util import new_id

MAX_CONCURRENT_CHILDREN = 3


@dataclass
class ChildTask:
    id: str
    name: str
    session_id: str
    query: str
    status: str = "queued"  # queued|running|completed|failed|interrupted
    result: str = ""
    error: str = ""
    mailbox: list[str] = field(default_factory=list)
    agent_id: str = ""
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)


@dataclass
class Group:
    id: str
    parent_session_id: str = ""
    revision: int = 0
    tasks: dict[str, ChildTask] = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock)


class CollaborationRuntime:
    def __init__(self, *, max_concurrent: int = MAX_CONCURRENT_CHILDREN):
        self.max_concurrent = max_concurrent
        self._groups: dict[str, Group] = {}
        self._lock = threading.Lock()
        self._running = 0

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
        with self._lock:
            running = sum(
                1
                for g in self._groups.values()
                for t in g.tasks.values()
                if t.status in ("queued", "running")
            )
            if running >= self.max_concurrent:
                return ToolResult(
                    success=False,
                    error=f"concurrent child limit ({self.max_concurrent}) reached",
                    output="子 Agent 并发已达上限",
                )
        task_name = (name or f"task_{uuid4().hex[:6]}").strip()
        with group.lock:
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
                query=query,
                agent_id=agent_id,
                status="queued",
            )
            group.tasks[task.id] = task
        payload = self._bump(group)
        if emit_status:
            emit_status(payload)

        def _worker() -> None:
            with group.lock:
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
                        task.status = "completed"
                        task.result = out or ""
                    task.updated_at = time.time()
            except Exception as exc:  # noqa: BLE001
                with group.lock:
                    task.status = "failed"
                    task.error = str(exc)
                    task.updated_at = time.time()
            if emit_status:
                emit_status(self._bump(group))

        threading.Thread(target=_worker, name=f"child-{task.name}", daemon=True).start()
        return ToolResult(
            success=True,
            output=f"已启动子 Agent {task.name} ({task.id})",
            data={"task_id": task.id, "session_id": task.session_id, "group_id": group.id, **payload},
        )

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
    ) -> ToolResult:
        group = self.get_group(group_id)
        if group is None:
            return ToolResult(success=False, error="group not found", output="group not found")
        task = self._find_task(group, task_id=task_id, name=name)
        if task is None:
            return ToolResult(success=False, error="task not found", output="task not found")
        deadline = time.time() + max(0.1, timeout)
        last_rev = -1
        while time.time() < deadline:
            with group.lock:
                status = task.status
                rev = group.revision
            if rev != last_rev and emit_status:
                emit_status(self.status_payload(group))
                last_rev = rev
            if status in ("completed", "failed", "interrupted"):
                payload = self.status_payload(group)
                return ToolResult(
                    success=status == "completed",
                    output=task.result or task.error or status,
                    data={"task": {"id": task.id, "status": status, "result": task.result}, **payload},
                )
            time.sleep(0.05)
        return ToolResult(
            success=False,
            error="timeout",
            output="wait_agent timeout",
            data=self.status_payload(group),
        )

    def send_message(
        self,
        *,
        group_id: str,
        message: str,
        task_id: str = "",
        name: str = "",
    ) -> ToolResult:
        group = self.get_group(group_id)
        if group is None:
            return ToolResult(success=False, error="group not found", output="group not found")
        task = self._find_task(group, task_id=task_id, name=name)
        if task is None:
            return ToolResult(success=False, error="task not found", output="task not found")
        with group.lock:
            task.mailbox.append(str(message or ""))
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
        runner: Callable[[ChildTask], str] | None = None,
        emit_status: Callable[[dict[str, Any]], None] | None = None,
    ) -> ToolResult:
        group = self.get_group(group_id)
        if group is None:
            return ToolResult(success=False, error="group not found", output="group not found")
        task = self._find_task(group, task_id=task_id, name=name)
        if task is None:
            return ToolResult(success=False, error="task not found", output="task not found")
        with group.lock:
            if task.status in ("queued", "running"):
                task.mailbox.append(str(query or ""))
                return ToolResult(
                    success=True,
                    output="followup queued to running task",
                    data={"task_id": task.id, **self._bump(group)},
                )
            task.query = str(query or task.query)
            task.status = "queued"
            task.result = ""
            task.error = ""
        return self.spawn(
            group_id=group_id,
            name=f"{task.name}_followup_{uuid4().hex[:4]}",
            query=str(query or ""),
            agent_id=task.agent_id,
            parent_session_id=group.parent_session_id,
            runner=runner,
            emit_status=emit_status,
        )

    def interrupt_agent(
        self,
        *,
        group_id: str,
        task_id: str = "",
        name: str = "",
        emit_status: Callable[[dict[str, Any]], None] | None = None,
    ) -> ToolResult:
        group = self.get_group(group_id)
        if group is None:
            return ToolResult(success=False, error="group not found", output="group not found")
        task = self._find_task(group, task_id=task_id, name=name)
        if task is None:
            return ToolResult(success=False, error="task not found", output="task not found")
        with group.lock:
            task.status = "interrupted"
            task.error = "interrupted by parent"
            task.updated_at = time.time()
        payload = self._bump(group)
        if emit_status:
            emit_status(payload)
        return ToolResult(success=True, output="interrupted", data={"task_id": task.id, **payload})

    @staticmethod
    def _find_task(group: Group, *, task_id: str = "", name: str = "") -> ChildTask | None:
        with group.lock:
            if task_id and task_id in group.tasks:
                return group.tasks[task_id]
            if name:
                for t in group.tasks.values():
                    if t.name == name:
                        return t
            return None

    def clear(self) -> None:
        with self._lock:
            self._groups.clear()
            self._running = 0


_RUNTIME = CollaborationRuntime()


def get_collaboration_runtime() -> CollaborationRuntime:
    return _RUNTIME


def reset_collaboration_for_tests() -> None:
    _RUNTIME.clear()
