"""多 Agent 协作：进程内分组与子引擎。"""

from weknora.agent.collaboration.runtime import (
    CollaborationRuntime,
    get_collaboration_runtime,
    reset_collaboration_for_tests,
)

__all__ = [
    "CollaborationRuntime",
    "get_collaboration_runtime",
    "reset_collaboration_for_tests",
]
