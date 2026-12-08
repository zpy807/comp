"""模型调用 Langfuse Generation + LLM 调试落盘包装（对齐 Go langfuse_wrapper）。"""

from __future__ import annotations

import time
from typing import Any, Callable

from ragbase.logger.llm_logger import LLMCallRecord, LLMDebugLog, RecordSection
from ragbase.tracing.langfuse.context import current_trace
from ragbase.tracing.langfuse.manager import GetManager
from ragbase.tracing.langfuse.tracer import GenerationOptions


def wrap_generation(
    *,
    name: str,
    model: str,
    call_type: str = "Chat",
    input_payload: Any = None,
    model_parameters: dict | None = None,
    call_purpose: str = "",
    invoke: Callable[[], Any],
) -> Any:
    """执行一次模型调用：写 Generation（若启用）并可选落盘调试日志。"""
    mgr = GetManager()
    parent = current_trace()
    gen = None
    if mgr and mgr.Enabled():
        meta = {}
        if call_purpose:
            meta["call_purpose"] = call_purpose
        gen = mgr.StartGeneration(
            parent,
            GenerationOptions(
                name=name,
                model=model,
                input=input_payload,
                model_parameters=model_parameters or {},
                metadata=meta,
            ),
        )
    started = time.time()
    error = ""
    output: Any = None
    try:
        output = invoke()
        return output
    except Exception as exc:  # noqa: BLE001
        error = str(exc)
        raise
    finally:
        duration = time.time() - started
        usage: dict[str, Any] = {}
        if isinstance(output, dict):
            u = output.get("usage") or {}
            if u:
                usage = {
                    "input": int(u.get("prompt_tokens") or u.get("input") or 0),
                    "output": int(u.get("completion_tokens") or u.get("output") or 0),
                    "total": int(u.get("total_tokens") or u.get("total") or 0),
                }
        if gen is not None:
            gen.Finish(
                output=output if not error else {"error": error[:500]},
                usage=usage or None,
                metadata={"error": error} if error else None,
            )
        LLMDebugLog(
            None,
            LLMCallRecord(
                call_type=call_type,
                model=model,
                duration=duration,
                sections=[
                    RecordSection("Purpose", call_purpose or name),
                    RecordSection("Input", str(input_payload)),
                    RecordSection("Output", str(output) if output is not None else ""),
                ],
                error=error,
                purpose=call_purpose or name,
            ),
        )
