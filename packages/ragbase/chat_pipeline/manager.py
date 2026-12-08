"""对照 Ragbase chat_pipeline.EventManager。"""

from __future__ import annotations

from typing import Any, Callable, Protocol

from ragbase.chat_pipeline.errors import PluginError
from ragbase.chat_pipeline.types import ChatManage


class Plugin(Protocol):
    def activation_events(self) -> list[str]: ...

    def on_event(
        self,
        event_type: str,
        chat: ChatManage,
        next_fn: Callable[[], PluginError | None],
        *,
        session: Any = None,
        retrieve: Any = None,
    ) -> PluginError | None: ...


class EventManager:
    def __init__(self) -> None:
        self._listeners: dict[str, list[Any]] = {}

    def register(self, plugin: Any) -> None:
        for et in plugin.activation_events():
            self._listeners.setdefault(et, []).append(plugin)

    def trigger(
        self,
        event_type: str,
        chat: ChatManage,
        *,
        session: Any = None,
        retrieve: Any = None,
    ) -> PluginError | None:
        plugins = list(self._listeners.get(event_type) or [])
        if not plugins:
            return None

        def build(i: int) -> Callable[[], PluginError | None]:
            if i >= len(plugins):
                return lambda: None

            current = plugins[i]
            nxt = build(i + 1)

            def run() -> PluginError | None:
                return current.on_event(
                    event_type,
                    chat,
                    nxt,
                    session=session,
                    retrieve=retrieve,
                )

            return run

        return build(0)()
