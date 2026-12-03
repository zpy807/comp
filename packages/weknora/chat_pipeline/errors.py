"""对照 WeKnora chat_pipeline.PluginError / ErrSearchNothing。"""

from __future__ import annotations


class PluginError(Exception):
    def __init__(self, description: str, error_type: str, err: Exception | None = None):
        super().__init__(description)
        self.description = description
        self.error_type = error_type
        self.err = err


ErrSearchNothing = PluginError(
    description="No relevant content found",
    error_type="search_nothing",
)

ErrPipelineCancelled = PluginError(
    description="Pipeline cancelled",
    error_type="pipeline_cancelled",
)

ErrTemplateExecute = PluginError(
    description="Failed to execute template",
    error_type="template_execute",
)
