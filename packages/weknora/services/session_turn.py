"""对照 holdSandboxTurn / RejectSendIfRewinding（无沙箱时仅 busy gate）。"""

from __future__ import annotations

from typing import Any, Callable

from weknora.services.session_busy_gate import (
    ErrSessionRewindLocked,
    ErrRewindSourceBusy,
    SessionBusyGate,
    default_busy_gate,
)


def reject_send_if_rewinding(
    session_id: str,
    *,
    gate: SessionBusyGate | None = None,
) -> None:
    """回滚占用会话时拒绝新发送。"""
    if not (session_id or "").strip():
        return
    g = gate or default_busy_gate()
    if g.RewindHeld(session_id):
        raise ErrSessionRewindLocked()


def session_has_incomplete_assistant(
    db_session: Any,
    session_id: str,
) -> bool:
    """
    对照 SessionHasIncompleteAssistant：库里未完成的助手消息视为活跃回合。
    无 Redis sandbox 租约时，回溯/分叉 busy 判断用这条兜底。
    """
    if db_session is None or not (session_id or "").strip():
        return False
    try:
        from weknora.services.session import SessionService

        return SessionService(db_session).HasActiveTurn(session_id)
    except Exception:
        return False


def hold_session_turn(
    session_id: str,
    *,
    gate: SessionBusyGate | None = None,
    config_id: str = "",
    db_session: Any = None,
    block_on_incomplete_assistant: bool = False,
) -> tuple[Callable[[], None], Exception | None]:
    """
    打开发送侧回合占用。

    对照官方 holdSandboxTurn 顺序：
    1. busyGate.HoldSend（本实现完整支持）
    2. sandbox.SessionTurnHolder.BeginSessionTurn（Redis 远端租约）— **未实现**：
       需 sandbox.Manager + Redis；租约不可用时应与官方一样降级为「仅 gate」，不拒用户消息。
    3. release 回调里先 end() 租约再 releaseGate()

    config_id 预留给后续按租户解析 sandbox 并 BeginSessionTurn。
    block_on_incomplete_assistant：为 True 时，若 DB 有未完成助手则返回 ErrRewindSourceBusy
    （对齐回溯侧 HasActiveTurn || SessionHasIncompleteAssistant 的 DB 分支；默认关，避免误拦取消/重试）。
    """
    _ = config_id
    noop = lambda: None  # noqa: E731
    if not (session_id or "").strip():
        return noop, None
    if block_on_incomplete_assistant and session_has_incomplete_assistant(
        db_session, session_id
    ):
        return noop, ErrRewindSourceBusy()
    g = gate or default_busy_gate()
    release, err = g.HoldSend(session_id)
    if err is not None:
        return noop, err
    return release, None