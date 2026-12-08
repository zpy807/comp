"""运行时队列面板：Lite 模式用 RagbaseAsyncTask 模拟 asynq 深度。"""

from __future__ import annotations

import base64
import json
import time
from typing import Any

from sqlalchemy.orm import Session

from common.models import _utcnow
from ragbase.services.util import new_id
from ragbase.store.db import RagbaseAsyncTask, RagbaseTaskDeadLetter
from ragbase.types.task_queues import (
    empty_queue_stat,
    known_queue_names,
    pool_payload,
    queue_definitions,
    queue_for_task_type,
    resolve_worker_pool_concurrency,
)

_STATUS_TO_STATE = {
    "pending": "pending",
    "running": "active",
    "processing": "active",
    "scheduled": "scheduled",
    "retry": "retry",
    "failed": "archived",
    "archived": "archived",
    "completed": "completed",
    "cancelled": "archived",
    "canceled": "archived",
}

_STATE_TO_STATUS = {
    "pending": ("pending",),
    "active": ("running", "processing"),
    "scheduled": ("scheduled",),
    "retry": ("retry",),
    "archived": ("failed", "archived", "cancelled", "canceled"),
    "completed": ("completed",),
}


class RuntimeQueueService:
    def __init__(self, session: Session):
        self.session = session

    def ensure_seed_task(self) -> None:
        """测试/空库时保证至少能看到拓扑。"""
        return

    def GetQueues(self) -> dict[str, Any]:
        allocation = resolve_worker_pool_concurrency(self._read_env_int)
        queues = []
        for defn in queue_definitions():
            st = empty_queue_stat(defn.name, defn.pool, defn.weight)
            rows = (
                self.session.query(RagbaseAsyncTask)
                .filter((RagbaseAsyncTask.queue == defn.name) | (RagbaseAsyncTask.queue == "") | (RagbaseAsyncTask.queue.is_(None)))
                .all()
            )
            # 仅统计 queue 精确匹配或可由 task_type 映射到该队列的任务
            matched = []
            for r in rows:
                q = (r.queue or "").strip() or queue_for_task_type(r.task_type) or "default"
                if q == defn.name:
                    matched.append(r)
            for r in matched:
                state = _STATUS_TO_STATE.get((r.status or "").lower(), "pending")
                st["size"] += 1
                st[state] = st.get(state, 0) + 1
                if state == "archived":
                    st["failed"] += 1
                if state == "completed":
                    st["processed"] += 1
            queues.append(st)
        return {
            "available": True,
            "upstream_concurrency": allocation.upstream_total(),
            "parse_concurrency": allocation.upstream_total(),
            "wiki_concurrency": allocation.wiki,
            "pools": pool_payload(allocation),
            "queues": queues,
            "model_limiter_available": False,
            "models": [],
            "timestamp": int(time.time()),
            "queues_error": False,
            "workers_error": False,
            "models_error": False,
        }

    def ListTasks(
        self,
        queue: str,
        state: str,
        *,
        cursor: str = "",
        page_size: int = 20,
    ) -> dict[str, Any]:
        if queue not in known_queue_names():
            raise ValueError("Unknown task queue")
        if state not in _STATE_TO_STATUS:
            raise ValueError("Unknown task state")
        page_size = max(1, min(int(page_size or 20), 100))
        statuses = _STATE_TO_STATUS[state]
        q = self.session.query(RagbaseAsyncTask).order_by(RagbaseAsyncTask.created_at.desc())
        rows = []
        for r in q.limit(500).all():
            rq = (r.queue or "").strip() or queue_for_task_type(r.task_type) or "default"
            if rq != queue:
                continue
            if (r.status or "").lower() not in statuses:
                continue
            rows.append(r)
        offset = 0
        if cursor:
            try:
                raw = base64.urlsafe_b64decode(cursor.encode()).decode()
                offset = int(json.loads(raw).get("offset") or 0)
            except Exception as exc:
                raise ValueError("runtime_task_cursor_invalid") from exc
        page = rows[offset : offset + page_size]
        has_more = offset + page_size < len(rows)
        next_cursor = ""
        if has_more:
            next_cursor = base64.urlsafe_b64encode(
                json.dumps({"offset": offset + page_size}).encode()
            ).decode()
        tasks = [self._task_dict(r, state) for r in page]
        return {
            "available": True,
            "tasks": tasks,
            "page_size": page_size,
            "has_more": has_more,
            "next_cursor": next_cursor or None,
        }

    def MutateTask(self, queue: str, task_id: str, action: str) -> None:
        if queue not in known_queue_names():
            raise ValueError("Unknown task queue")
        row = self.session.get(RagbaseAsyncTask, task_id)
        if row is None:
            raise ValueError("task not found")
        action = (action or "").lower()
        if action == "cancel":
            row.status = "cancelled"
            row.finished_at = _utcnow()
        elif action == "delete":
            self.session.delete(row)
        elif action in {"run_now", "retry"}:
            result = dict(row.result or {})
            if action == "retry":
                result["retried"] = int(result.get("retried") or 0) + 1
            row.result = result
            row.status = "pending"
            row.error_message = ""
            row.finished_at = None
            row.updated_at = _utcnow()
        else:
            raise ValueError("Unknown task action")
        self.session.flush()

    def PurgeArchived(self, queue: str) -> int:
        if queue not in known_queue_names():
            raise ValueError("Unknown task queue")
        n = 0
        for r in self.session.query(RagbaseAsyncTask).all():
            rq = (r.queue or "").strip() or queue_for_task_type(r.task_type) or "default"
            if rq != queue:
                continue
            if (r.status or "").lower() in {"failed", "archived", "cancelled", "canceled"}:
                self.session.delete(r)
                n += 1
        self.session.flush()
        return n

    def Enqueue(
        self,
        *,
        task_type: str,
        payload: dict | None = None,
        queue: str | None = None,
    ) -> RagbaseAsyncTask:
        q = queue or queue_for_task_type(task_type) or "default"
        row = RagbaseAsyncTask(
            id=new_id(),
            task_type=task_type,
            status="pending",
            payload=payload or {},
            queue=q,
        )
        self.session.add(row)
        self.session.flush()
        return row

    def MarkFailed(self, task_id: str, error: str, *, scope: str = "", scope_id: str = "") -> None:
        row = self.session.get(RagbaseAsyncTask, task_id)
        if row is None:
            return
        row.status = "failed"
        row.error_message = error[:2000]
        row.finished_at = _utcnow()
        self.session.add(
            RagbaseTaskDeadLetter(
                scope=scope,
                scope_id=scope_id,
                task_type=row.task_type,
                last_error=error[:2000],
                payload=row.payload or {},
            )
        )
        self.session.flush()

    def _task_dict(self, row: RagbaseAsyncTask, state: str) -> dict[str, Any]:
        allowed = []
        st = (row.status or "").lower()
        if st in {"pending", "scheduled", "retry", "running", "processing"}:
            allowed.append("cancel")
        if st in {"failed", "archived", "cancelled", "canceled"}:
            allowed.extend(["run_now", "delete"])
        if st == "pending":
            allowed.append("run_now")
        return {
            "id": row.id,
            "queue": (row.queue or "").strip() or queue_for_task_type(row.task_type) or "default",
            "type": row.task_type,
            "state": state,
            "allowed_actions": allowed,
            "last_error": row.error_message or "",
            "retried": int((row.result or {}).get("retried") or 0),
            "max_retry": int((row.result or {}).get("max_retry") or 3),
            "enqueued_at": row.created_at.isoformat() if row.created_at else None,
            "completed_at": row.finished_at.isoformat() if row.finished_at else None,
            "knowledge_base_id": (row.payload or {}).get("knowledge_base_id"),
            "knowledge_id": (row.payload or {}).get("knowledge_id"),
            "tenant_id": (row.payload or {}).get("tenant_id"),
        }

    @staticmethod
    def _read_env_int(key: str, env: str, fallback: int) -> int:
        import os

        raw = (os.getenv(env) or "").strip()
        if not raw:
            return fallback
        try:
            return int(raw)
        except ValueError:
            return fallback
