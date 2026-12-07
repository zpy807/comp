"""WeKnora 结构化日志 + LLM 调试落盘/打印。"""

from weknora.logger.llm_logger import (
    LLMCallRecord,
    LLMDebugEnabled,
    LLMDebugLog,
    LLMPrintEnabled,
    RecordSection,
    configure_llm_debug_log,
    log_llm_exchange,
    log_pipeline_step,
    timed_llm_call,
)
from weknora.logger.logger import (
    debug,
    error,
    get_logger,
    info,
    warn,
    with_fields,
)

__all__ = [
    "LLMCallRecord",
    "LLMDebugEnabled",
    "LLMDebugLog",
    "LLMPrintEnabled",
    "RecordSection",
    "configure_llm_debug_log",
    "log_llm_exchange",
    "log_pipeline_step",
    "timed_llm_call",
    "debug",
    "error",
    "get_logger",
    "info",
    "warn",
    "with_fields",
]
