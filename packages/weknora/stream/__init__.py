"""对照官方 internal/stream：进程内 MemoryStreamManager（Redis 后端仍属 M-INFRA）。"""

from weknora.stream.memory_manager import (
    ErrLiveRunExists,
    StreamEvent,
    MemoryStreamManager,
    NewMemoryStreamManager,
    event_dict_to_stream_event,
    stream_event_to_dict,
)
from weknora.stream.factory import (
    get_stream_manager,
    reset_stream_manager_for_tests,
    set_stream_manager_for_tests,
)

__all__ = [
    "ErrLiveRunExists",
    "StreamEvent",
    "MemoryStreamManager",
    "NewMemoryStreamManager",
    "event_dict_to_stream_event",
    "stream_event_to_dict",
    "get_stream_manager",
    "reset_stream_manager_for_tests",
    "set_stream_manager_for_tests",
]
