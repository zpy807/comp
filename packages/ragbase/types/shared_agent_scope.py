"""对照 Ragbase internal/types/shared_agent_access.go。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class SharedAgentKBScope:
    tenant_id: int = 0
    all: bool = False
    ids: list[str] = field(default_factory=list)
    selected: set[str] = field(default_factory=set)

    def is_all(self) -> bool:
        return self.all

    def is_empty(self) -> bool:
        return not self.all and not self.ids

    def allows(self, kb_id: str, tenant_id: int) -> bool:
        if not kb_id or self.tenant_id == 0 or self.tenant_id != int(tenant_id or 0):
            return False
        return self.all or kb_id in self.selected


def new_shared_agent_kb_scope(agent: Any | None) -> SharedAgentKBScope:
    if agent is None:
        return SharedAgentKBScope()
    tenant_id = int(getattr(agent, "tenant_id", 0) or 0)
    if tenant_id == 0 and isinstance(agent, dict):
        tenant_id = int(agent.get("tenant_id") or 0)
    if tenant_id == 0:
        return SharedAgentKBScope()

    cfg = getattr(agent, "config", None)
    if cfg is None and isinstance(agent, dict):
        cfg = agent.get("config")
    mode = ""
    kb_ids: list[str] = []
    if cfg is not None:
        mode = str(getattr(cfg, "kb_selection_mode", None) or getattr(cfg, "KBSelectionMode", None) or "")
        if not mode and isinstance(cfg, dict):
            mode = str(cfg.get("kb_selection_mode") or cfg.get("KBSelectionMode") or "")
        raw = getattr(cfg, "knowledge_bases", None) or getattr(cfg, "KnowledgeBases", None)
        if raw is None and isinstance(cfg, dict):
            raw = cfg.get("knowledge_bases") or cfg.get("KnowledgeBases")
        kb_ids = [str(x) for x in (raw or []) if x]

    scope = SharedAgentKBScope(tenant_id=tenant_id)
    if mode == "all":
        scope.all = True
    elif mode == "selected":
        for kid in kb_ids:
            if kid and kid not in scope.selected:
                scope.selected.add(kid)
                scope.ids.append(kid)
    return scope


def shared_agent_includes_kb(agent: Any | None, kb: Any | None) -> bool:
    if kb is None:
        return False
    kb_id = str(getattr(kb, "id", None) or (kb.get("id") if isinstance(kb, dict) else "") or "")
    tenant_id = int(
        getattr(kb, "tenant_id", None)
        or (kb.get("tenant_id") if isinstance(kb, dict) else 0)
        or 0
    )
    return bool(kb_id) and new_shared_agent_kb_scope(agent).allows(kb_id, tenant_id)
