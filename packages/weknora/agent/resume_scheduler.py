"""HITL 答复后调度真正续跑，事件写入 continue-stream 队列。"""

from __future__ import annotations

import threading
from typing import Any

from weknora.agent.checkpoint import RunSnapshot, get_checkpoint_store
from weknora.agent.events import EventBus, sse_line
from weknora.agent.stream_queue import get_resume_hub


def schedule_resume(
    *,
    pending_id: str,
    resolution: dict[str, Any],
    session_factory=None,
    files_root=None,
    messages_by_session: dict | None = None,
) -> bool:
    """有快照则后台续跑并返回 True；否则 False。"""
    store = get_checkpoint_store()
    snap = store.get(pending_id)
    if snap is None:
        return False

    hub = get_resume_hub()
    q = hub.create(
        session_id=snap.session_id,
        message_id=snap.assistant_message_id,
        pending_id=pending_id,
    )
    # 对照官方：调度器先写入恢复标记，continue-stream 看到 resume_pending_id
    # 才放行；否则会 409，避免把旧段 complete 当成续跑已结束。
    q.push(
        {
            "id": snap.request_id or pending_id,
            "response_type": "agent_query",
            "content": "",
            "done": False,
            "data": {"resume_pending_id": pending_id},
            "assistant_message_id": snap.assistant_message_id,
        }
    )

    def _run() -> None:
        try:
            from weknora.agent.engine import AgentEngine
            from weknora.agent.types import CustomAgentConfig

            bus = EventBus(
                request_id=snap.request_id,
                assistant_message_id=snap.assistant_message_id,
            )
            bus.subscribe(q.push)

            engine_kwargs: dict[str, Any] = {
                "config": snap.config_obj(),
                "knowledge_base_ids": list(snap.knowledge_base_ids),
                "knowledge_ids": list(snap.knowledge_ids),
                "session_id": snap.session_id,
                "messages_by_session": messages_by_session or {},
            }

            if session_factory is not None:
                from common.adapters import LocalFileStore
                from weknora.services.chunk import ChunkService
                from weknora.services.knowledge import KnowledgeService
                from weknora.services.retriever import HybridSearchService

                with session_factory() as session:
                    store_fs = LocalFileStore(files_root) if files_root else None
                    engine = AgentEngine(
                        session=session,
                        knowledge=KnowledgeService(session, store_fs) if store_fs else KnowledgeService(session),
                        chunks=ChunkService(session),
                        retrieve=HybridSearchService(session),
                        pending_store={},
                        **engine_kwargs,
                    )
                    engine.resume(snap, resolution, event_bus=bus)
                    try:
                        session.commit()
                    except Exception:
                        session.rollback()
            else:
                engine = AgentEngine(pending_store={}, **engine_kwargs)
                engine.resume(snap, resolution, event_bus=bus)
        except Exception as exc:  # noqa: BLE001
            q.push(
                {
                    "id": snap.request_id or pending_id,
                    "response_type": "error",
                    "content": str(exc),
                    "done": True,
                    "data": {"stage": "resume", "error": str(exc)},
                    "assistant_message_id": snap.assistant_message_id,
                }
            )
        finally:
            get_checkpoint_store().pop(pending_id)
            q.close()

    threading.Thread(target=_run, name=f"agent-resume-{pending_id[:8]}", daemon=True).start()
    return True


def iter_resume_sse(
    *,
    session_id: str,
    message_id: str,
    resume_pending_id: str = "",
    timeout: float = 90.0,
):
    """优先走 StreamManager（对照官方 ContinueStream）；无事件时再退回队列。"""
    from weknora.agent.stream_queue import iter_stream_manager_events

    managed = iter_stream_manager_events(
        session_id=session_id,
        message_id=message_id,
        timeout=timeout,
    )
    if managed is not None:
        for ev in managed:
            yield sse_line(ev)
        return

    hub = get_resume_hub()
    q = hub.get(
        session_id=session_id,
        message_id=message_id,
        pending_id=resume_pending_id,
    )
    if q is None:
        return None
    for ev in q.iter_events(timeout=timeout):
        yield sse_line(ev)
