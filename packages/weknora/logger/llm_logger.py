"""大模型调用日志：控制台打印每次输入/输出，可选落盘。"""

from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

_request_id_var: ContextVar[str] = ContextVar("weknora_llm_request_id", default="")

_llm_debug = {
    "enabled": False,  # 落盘
    "dir": "",
    "print": True,  # 默认打印到控制台
    "max_chars": 0,  # 0=不截断；>0 时截断过长正文
}
_lock = threading.Lock()
_SAFE_ID_RE = re.compile(r"[^a-zA-Z0-9_-]")
_MAX_DEBUG_FILENAME_ID = 128
_call_seq = 0


def set_request_id(request_id: str) -> None:
    _request_id_var.set(request_id or "")


def get_request_id() -> str:
    return _request_id_var.get() or ""


@dataclass
class RecordSection:
    title: str
    content: str


@dataclass
class LLMCallRecord:
    call_type: str = "Chat"
    model: str = ""
    duration: float = 0.0  # seconds
    sections: list[RecordSection] = field(default_factory=list)
    error: str = ""
    purpose: str = ""


def _env_truthy(name: str, default: str = "") -> bool:
    val = (os.getenv(name) if os.getenv(name) is not None else default) or ""
    return val.strip().lower() in {"1", "true", "yes", "on"}


def configure_llm_debug_log() -> None:
    """读取环境变量：LLM_DEBUG_LOG 落盘；LLM_LOG_PRINT 控制台（默认开）。"""
    # 控制台：默认打印；设 LLM_LOG_PRINT=0 可关
    print_flag = os.getenv("LLM_LOG_PRINT")
    if print_flag is None or print_flag.strip() == "":
        _llm_debug["print"] = True
    else:
        _llm_debug["print"] = print_flag.strip().lower() not in {"0", "false", "no", "off"}

    try:
        _llm_debug["max_chars"] = int(os.getenv("LLM_LOG_MAX_CHARS") or "0")
    except ValueError:
        _llm_debug["max_chars"] = 0

    val = (os.getenv("LLM_DEBUG_LOG") or "").strip()
    if not val or val in ("false", "0"):
        _llm_debug["enabled"] = False
        _llm_debug["dir"] = ""
    else:
        if val in ("true", "1"):
            log_path = (os.getenv("LOG_PATH") or "").strip()
            directory = str(Path(log_path).parent / "llm_debug") if log_path else "llm_debug"
        else:
            directory = val
        try:
            Path(directory).mkdir(parents=True, mode=0o700, exist_ok=True)
            _llm_debug["dir"] = directory
            _llm_debug["enabled"] = True
            _cleanup_old(directory, timedelta(days=7))
            print(
                f"[大模型日志] 详细交互会写到这个目录：{directory}/",
                file=sys.stderr,
            )
        except OSError as exc:
            print(
                f"[大模型日志] 没法创建落盘目录 {directory}，原因：{exc}",
                file=sys.stderr,
            )
            _llm_debug["enabled"] = False

    print(
        "[大模型日志] "
        f"控制台{'会打印完整对话' if _llm_debug['print'] else '不打印完整对话'}；"
        f"{'同时落盘保存' if _llm_debug['enabled'] else '不落盘'}；"
        f"{'单段正文超过 ' + str(_llm_debug['max_chars']) + ' 字会截断' if _llm_debug['max_chars'] else '正文不截断'}。",
        file=sys.stderr,
    )


def _cleanup_old(directory: str, max_age: timedelta) -> None:
    cutoff = datetime.now() - max_age
    try:
        for p in Path(directory).iterdir():
            if p.is_file():
                try:
                    if datetime.fromtimestamp(p.stat().st_mtime) < cutoff:
                        p.unlink(missing_ok=True)
                except OSError:
                    pass
    except OSError:
        pass


def LLMDebugEnabled() -> bool:
    return bool(_llm_debug["enabled"])


def LLMPrintEnabled() -> bool:
    return bool(_llm_debug["print"])


def _build_filename(req_id: str) -> str:
    safe = _SAFE_ID_RE.sub("_", req_id or "")
    if len(safe) > _MAX_DEBUG_FILENAME_ID:
        safe = safe[:_MAX_DEBUG_FILENAME_ID]
    if safe.strip("_"):
        return f"{safe}.log"
    return datetime.now().strftime("%Y%m%d_%H%M%S.%f")[:-3] + ".log"


def _clip(text: str) -> str:
    limit = int(_llm_debug.get("max_chars") or 0)
    if limit <= 0 or len(text) <= limit:
        return text
    return text[:limit] + f"\n…(已截断，原文 {len(text)} 字，设 LLM_LOG_MAX_CHARS=0 可取消截断)"


def _to_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False, indent=2, default=str)
    except TypeError:
        return str(value)


_PURPOSE_ZH = {
    "audit_agent_oneshot": "联审主审：把全部职责条目交给大模型，请它一次性找出问题",
    "audit_agent_oneshot_recall": "联审查漏：把容易漏看的原文线索再给大模型复核一遍",
    "audit_agent_focused_overlap": "专题复核：专门确认是否存在多部门同事项双主责",
    "audit_agent_focused_vague": "专题复核：专门确认空泛表述是否该报模糊",
    "duty_suggest": "职责审核补充建议",
    "duty_mock_suggest": "模拟客户端的建议（没有真正调远程模型）",
    "duty_mock_chat": "模拟客户端的对话（没有真正调远程模型）",
    "pipeline.run_review.before_agent": "联审开始前：准备把材料交给智能体",
    "pipeline.run_review.after_agent": "智能体审完了：汇总它打出的问题",
    "pipeline.run_review.agent_failed": "智能体联审失败",
    "audit_agent.start": "智能体启动",
    "audit_agent.mode": "智能体选用哪种审法",
    "audit_agent.oneshot.request": "正在组织主审请求",
    "audit_agent.oneshot.response_parsed": "主审回答已解析成问题列表",
    "audit_agent.oneshot.assist_fill": "硬规则补漏（默认应关闭）",
    "audit_agent.oneshot.sanitize": "用条目事实清洗明显不合理的报出",
    "audit_agent.oneshot.done": "主审流程结束",
    "audit_agent.oneshot.recall_request": "正在组织查漏复核请求",
    "audit_agent.oneshot.recall_parsed": "查漏复核回答已解析",
    "audit_agent.oneshot.recall_skip": "没有可疑线索，跳过查漏复核",
    "audit_agent.oneshot.focused_overlap.request": "正在组织重叠专题复核",
    "audit_agent.oneshot.focused_overlap.parsed": "重叠专题复核已解析",
    "audit_agent.oneshot.focused_vague.request": "正在组织模糊专题复核",
    "audit_agent.oneshot.focused_vague.parsed": "模糊专题复核已解析",
    "audit_agent.mock.start": "进入模拟联审",
    "audit_agent.mock.hard_assist": "模拟模式下用结构规则生成问题",
    "audit_agent.mock.done": "模拟联审结束",
}


def _purpose_zh(purpose: str) -> str:
    p = (purpose or "").strip()
    if not p:
        return "未标注用途"
    if p in _PURPOSE_ZH:
        return _PURPOSE_ZH[p]
    if p.startswith("audit_agent_react_step_"):
        return f"智能体多步联审的第 {p.rsplit('_', 1)[-1]} 步"
    if p.startswith("audit_agent.tool."):
        return f"智能体工具调用：{p.split('.')[-1]}"
    if p.startswith("audit_agent.") or p.startswith("pipeline."):
        return f"联审过程：{p}"
    return p


def _format_record(r: LLMCallRecord) -> str:
    if r.call_type == "PipelineStep":
        title = f"联审过程记录 · {_purpose_zh(r.purpose)}"
    elif r.call_type in {"DutyChat", "Chat", "OpenAIChat"}:
        title = f"和大模型的一次对话 · {_purpose_zh(r.purpose)}"
    else:
        title = f"{r.call_type}" + (f" · {_purpose_zh(r.purpose)}" if r.purpose else "")
    sep = f"================ {title} ================"
    lines = [
        "",
        sep,
        f"时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]}",
        f"模型：{r.model or '（未知）'}",
        f"请求编号：{get_request_id() or '（无）'}",
    ]
    if r.duration > 0:
        lines.append(f"耗时：约 {r.duration * 1000:.0f} 毫秒")
    for s in r.sections:
        body = _clip(s.content or "")
        lines.append(f"\n---------- {s.title} ----------")
        lines.append(body if body.endswith("\n") else body + "\n")
    if r.error:
        lines.append("\n---------- 出错信息 ----------")
        lines.append(r.error)
    lines.append("=" * len(sep))
    lines.append("")
    return "\n".join(lines)


def LLMDebugLog(ctx: Any, record: LLMCallRecord | None) -> None:
    """打印 +（可选）落盘一次模型调用记录。"""
    if record is None:
        return
    if not _llm_debug["print"] and not _llm_debug["enabled"]:
        return
    text = _format_record(record)
    if _llm_debug["print"]:
        print(text, file=sys.stderr, flush=True)
    if not _llm_debug["enabled"]:
        return
    req_id = get_request_id()
    if not req_id and ctx is not None:
        req_id = str(getattr(ctx, "request_id", "") or "")
    filename = _build_filename(req_id)
    path = Path(_llm_debug["dir"]) / filename
    with _lock:
        try:
            with path.open("a", encoding="utf-8") as f:
                f.write(text)
        except OSError as exc:
            print(f"[大模型日志] 写入文件失败 {path}：{exc}", file=sys.stderr)


def log_llm_exchange(
    *,
    call_type: str = "Chat",
    model: str = "",
    messages: Any = None,
    tools: Any = None,
    response: Any = None,
    duration: float = 0.0,
    error: str = "",
    purpose: str = "",
    extra: dict[str, Any] | None = None,
) -> None:
    """记录一次大模型交互的完整输入/输出（默认打印到控制台）。"""
    global _call_seq
    with _lock:
        _call_seq += 1
        seq = _call_seq
    sections: list[RecordSection] = [
        RecordSection("这是第几次调用", str(seq)),
    ]
    if purpose:
        sections.append(RecordSection("这次调模型在干什么", _purpose_zh(purpose)))
    if messages is not None:
        sections.append(RecordSection("发给模型的完整内容", _to_text(messages)))
    if tools is not None:
        sections.append(RecordSection("同时提供给模型的工具列表", _to_text(tools)))
    if extra:
        sections.append(RecordSection("请求附加信息（地址、温度等）", _to_text(extra)))
    if response is not None:
        sections.append(RecordSection("模型原始返回", _to_text(response)))
        # 方便肉眼扫：单独抽出 content / tool_calls
        try:
            msg = ((response.get("choices") or [{}])[0].get("message") or {})
            if msg.get("content"):
                sections.append(RecordSection("模型正文回答", str(msg.get("content"))))
            if msg.get("tool_calls"):
                sections.append(RecordSection("模型发起的工具调用", _to_text(msg.get("tool_calls"))))
            usage = response.get("usage")
            if usage:
                sections.append(RecordSection("这次大概用了多少 token", _to_text(usage)))
        except Exception:  # noqa: BLE001
            pass
    LLMDebugLog(
        None,
        LLMCallRecord(
            call_type=call_type,
            model=model,
            duration=duration,
            sections=sections,
            error=error,
            purpose=purpose,
        ),
    )


def log_pipeline_step(
    step: str,
    *,
    input_data: Any = None,
    output_data: Any = None,
    error: str = "",
    extra: dict[str, Any] | None = None,
) -> None:
    """联审/流水线每一步的输入输出（默认打印）。"""
    if not _llm_debug["print"] and not _llm_debug["enabled"]:
        return
    sections = [RecordSection("当前走到哪一步", _purpose_zh(step))]
    if input_data is not None:
        sections.append(RecordSection("这一步拿到的输入", _to_text(input_data)))
    if output_data is not None:
        sections.append(RecordSection("这一步得到的结果", _to_text(output_data)))
    if extra:
        sections.append(RecordSection("补充说明", _to_text(extra)))
    LLMDebugLog(
        None,
        LLMCallRecord(
            call_type="PipelineStep",
            model="",
            sections=sections,
            error=error,
            purpose=step,
        ),
    )


def timed_llm_call(
    *,
    call_type: str = "Chat",
    model: str = "",
    messages: Any = None,
    tools: Any = None,
    purpose: str = "",
    extra: dict[str, Any] | None = None,
    invoke: Any,
) -> Any:
    """执行一次模型调用并自动记录耗时与输入输出。"""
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
        log_llm_exchange(
            call_type=call_type,
            model=model,
            messages=messages,
            tools=tools,
            response=output,
            duration=time.time() - started,
            error=error,
            purpose=purpose,
            extra=extra,
        )


# 模块导入时读取环境变量（与 Go init 对齐）
configure_llm_debug_log()
