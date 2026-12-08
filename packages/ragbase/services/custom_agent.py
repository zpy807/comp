"""自定义智能体 CRUD + 内置种子 + 类型预设。"""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from common.models import _utcnow
from ragbase.agent.builtins import (
    get_builtin_agent,
    list_builtin_agents,
    list_type_presets,
)
from ragbase.agent.placeholders import placeholders_response
from ragbase.agent.scope import validate_scope_a_config
from ragbase.agent.tools.catalog import tool_catalog
from ragbase.agent.types import (
    CustomAgentConfig,
    ensure_defaults,
    merge_config,
    normalize_allowed_tools,
)
from ragbase.services.util import new_id
from ragbase.store.db import RagbaseAgent


class CustomAgentService:
    def __init__(
        self,
        session: Session,
        *,
        tenant_id: int = 1,
        created_by: str = "user-local-admin",
    ):
        self.session = session
        self.tenant_id = tenant_id
        self.created_by = created_by

    def _now_iso(self) -> str:
        return datetime.now(timezone.utc).isoformat()

    def _row_to_dict(self, row: RagbaseAgent) -> dict[str, Any]:
        cfg = ensure_defaults(row.config if isinstance(row.config, dict) else {})
        return {
            "id": row.id,
            "name": row.name or "",
            "description": getattr(row, "description", None) or "",
            "avatar": getattr(row, "avatar", None) or "",
            "is_builtin": False,
            "tenant_id": row.tenant_id,
            "created_by": getattr(row, "created_by", None) or self.created_by,
            "creator_name": "admin",
            "config": cfg,
            "created_at": row.created_at.isoformat() if row.created_at else "",
            "updated_at": row.updated_at.isoformat() if row.updated_at else "",
        }

    # ---- 别名：兼容 page_flow / 旧调用 ----
    def GetAgent(self, agent_id: str, *, locale: str = "zh-CN") -> dict[str, Any] | None:
        try:
            return self.Get(agent_id, locale=locale)
        except KeyError:
            return None

    def ListAgents(self, **kwargs: Any) -> list[dict[str, Any]]:
        return self.List(**kwargs)

    def List(self, *, include_builtins: bool = True, locale: str = "zh-CN") -> list[dict[str, Any]]:
        rows = (
            self.session.query(RagbaseAgent)
            .filter(RagbaseAgent.deleted_at.is_(None), RagbaseAgent.tenant_id == self.tenant_id)
            .order_by(RagbaseAgent.created_at.asc())
            .all()
        )
        customs = [self._row_to_dict(r) for r in rows]
        if include_builtins:
            return list_builtin_agents(tenant_id=self.tenant_id, locale=locale, now=self._now_iso()) + customs
        return customs

    def Get(self, agent_id: str, *, locale: str = "zh-CN") -> dict[str, Any]:
        b = get_builtin_agent(agent_id, tenant_id=self.tenant_id, locale=locale, now=self._now_iso())
        if b is not None:
            return b
        row = self.session.get(RagbaseAgent, agent_id)
        if row is None or row.deleted_at is not None:
            raise KeyError("agent not found")
        return self._row_to_dict(row)

    def Create(self, body: dict[str, Any]) -> dict[str, Any]:
        cfg_raw = body.get("config") if isinstance(body.get("config"), dict) else {}
        cfg = CustomAgentConfig.from_dict(cfg_raw)
        cfg.ensure_defaults()
        if "allowed_tools" in cfg_raw:
            at = cfg_raw["allowed_tools"]
            cfg.allowed_tools = None if at is None else normalize_allowed_tools(list(at))
        validate_scope_a_config(cfg)
        now = _utcnow()
        aid = new_id()
        row = RagbaseAgent(
            id=aid,
            tenant_id=self.tenant_id,
            name=str(body.get("name") or "未命名智能体"),
            description=str(body.get("description") or ""),
            avatar=str(body.get("avatar") or ""),
            created_by=self.created_by,
            config=cfg.to_dict(),
            created_at=now,
            updated_at=now,
        )
        self.session.add(row)
        self.session.flush()
        return self._row_to_dict(row)

    def Update(self, agent_id: str, body: dict[str, Any]) -> dict[str, Any]:
        if agent_id.startswith("builtin-"):
            base = self.Get(agent_id)
            out = {**base}
            for k in ("name", "description", "avatar", "config"):
                if k in body and body[k] is not None:
                    out[k] = body[k]
            if isinstance(out.get("config"), dict):
                out["config"] = ensure_defaults(out["config"])
            return out
        row = self.session.get(RagbaseAgent, agent_id)
        if row is None or row.deleted_at is not None:
            raise KeyError("agent not found")
        if "name" in body and body["name"] is not None:
            row.name = str(body["name"])
        if "description" in body and body["description"] is not None:
            row.description = str(body["description"])
        if "avatar" in body and body["avatar"] is not None:
            row.avatar = str(body["avatar"])
        if "config" in body and body["config"] is not None:
            merged = merge_config(dict(row.config or {}), body["config"])
            if "allowed_tools" in body["config"]:
                at = body["config"]["allowed_tools"]
                merged["allowed_tools"] = None if at is None else normalize_allowed_tools(list(at or []))
            cfg = CustomAgentConfig.from_dict(merged)
            cfg.ensure_defaults()
            validate_scope_a_config(cfg)
            row.config = cfg.to_dict()
        row.updated_at = _utcnow()
        self.session.flush()
        return self._row_to_dict(row)

    def Patch(self, agent_id: str, body: dict[str, Any]) -> dict[str, Any]:
        return self.Update(agent_id, body)

    def Delete(self, agent_id: str) -> dict[str, Any]:
        if agent_id.startswith("builtin-"):
            raise ValueError("cannot delete builtin agent")
        row = self.session.get(RagbaseAgent, agent_id)
        if row is None or row.deleted_at is not None:
            raise KeyError("agent not found")
        row.deleted_at = _utcnow()
        row.updated_at = _utcnow()
        self.session.flush()
        return {"id": agent_id}

    def Copy(self, agent_id: str) -> dict[str, Any]:
        src = self.Get(agent_id)
        cfg = deepcopy(src.get("config") or {})
        # 复制内置时关掉 Scope A 外开关，避免校验失败
        cfg["mcp_selection_mode"] = "none"
        cfg["skills_selection_mode"] = "none"
        cfg["sandbox_config_id"] = ""
        cfg["web_search_provider_id"] = ""
        return self.Create(
            {
                "name": f"{src.get('name') or '智能体'} (副本)",
                "description": src.get("description") or "",
                "avatar": src.get("avatar") or "",
                "config": cfg,
            }
        )

    def ToolsCatalog(self) -> dict[str, Any]:
        return tool_catalog()

    def TypePresets(self) -> list[dict[str, Any]]:
        return list_type_presets()

    def Placeholders(self) -> dict[str, Any]:
        return placeholders_response()

    def SuggestedQuestions(self, agent_id: str, limit: int = 6) -> dict[str, Any]:
        try:
            agent = self.Get(agent_id)
        except KeyError:
            return {"questions": []}
        cfg = agent.get("config") or {}
        qs = cfg.get("question_suggestions") or {}
        starters = qs.get("starters") or {}
        if starters.get("enabled") is False:
            return {"questions": []}
        items = list(starters.get("items") or [])
        out = [
            {"question": str(q).strip(), "source": "agent_config"}
            for q in items
            if str(q).strip()
        ]
        return {"questions": out[: max(1, limit)]}
