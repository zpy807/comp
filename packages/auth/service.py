from __future__ import annotations

import secrets
from typing import Any

from sqlalchemy.orm import Session

from common.models import AuditEvent
from common.platform_models import ApiKey, RoleBinding, User

# 业务角色 → 默认权限范围
ROLE_PERMS: dict[str, set[str]] = {
    "submitter": {"kb:read", "kb:upload", "duty:read", "duty:upload"},
    "reviewer": {
        "kb:read",
        "kb:upload",
        "kb:write",
        "audit:read",
        "agent:propose",
        "duty:read",
        "duty:upload",
        "duty:write",
        "duty:decide",
    },
    "approver": {
        "kb:read",
        "kb:write",
        "audit:read",
        "agent:propose",
        "agent:confirm",
        "duty:read",
        "duty:upload",
        "duty:write",
        "duty:decide",
        "duty:finalize",
    },
    "admin": {
        "kb:read",
        "kb:upload",
        "kb:write",
        "kb:admin",
        "audit:read",
        "audit:admin",
        "agent:propose",
        "agent:confirm",
        "auth:admin",
        "duty:read",
        "duty:upload",
        "duty:write",
        "duty:decide",
        "duty:finalize",
    },
}


class AuthService:
    def __init__(self, session: Session):
        self.session = session

    def seed_defaults(self) -> list[User]:
        defaults = [
            ("admin", "系统管理员", "admin"),
            ("reviewer", "审核员", "reviewer"),
            ("approver", "定稿人", "approver"),
            ("submitter", "报送人", "submitter"),
        ]
        users = []
        for username, display, role in defaults:
            u = self.session.query(User).filter_by(username=username).one_or_none()
            if u is None:
                u = User(username=username, display_name=display, role=role)
                self.session.add(u)
            users.append(u)
        self.session.flush()
        return users

    def login(self, username: str) -> User:
        self.seed_defaults()
        user = self.session.query(User).filter_by(username=username, active=True).one_or_none()
        if user is None:
            raise ValueError(f"unknown user: {username}")
        self._audit(user.username, "login", {"role": user.role})
        return user

    def get_user(self, user_id: int) -> User | None:
        return self.session.get(User, user_id)

    def get_by_token(self, token: str) -> tuple[User | None, list[str]]:
        key = self.session.query(ApiKey).filter_by(token=token, active=True).one_or_none()
        if key is None:
            return None, []
        user = self.session.get(User, key.user_id)
        return user, list(key.scopes or [])

    def create_api_key(self, user_id: int, name: str, scopes: list[str] | None = None) -> ApiKey:
        user = self.session.get(User, user_id)
        if user is None:
            raise ValueError("user not found")
        scopes = scopes or sorted(ROLE_PERMS.get(user.role, set()))
        key = ApiKey(
            user_id=user_id,
            name=name,
            token=secrets.token_urlsafe(24),
            scopes=scopes,
        )
        self.session.add(key)
        self._audit(user.username, "api_key_create", {"name": name, "scopes": scopes})
        self.session.flush()
        return key

    def bind_resource(self, user_id: int, resource_type: str, resource_id: str, role: str) -> RoleBinding:
        b = RoleBinding(
            user_id=user_id,
            resource_type=resource_type,
            resource_id=str(resource_id),
            role=role,
        )
        self.session.add(b)
        self.session.flush()
        return b

    def effective_scopes(self, user: User, api_scopes: list[str] | None = None) -> set[str]:
        base = set(ROLE_PERMS.get(user.role, set()))
        if api_scopes:
            return base & set(api_scopes) if api_scopes else base
        return base

    def require(self, user: User, perm: str, api_scopes: list[str] | None = None) -> None:
        scopes = self.effective_scopes(user, api_scopes)
        if perm not in scopes and "kb:admin" not in scopes and "auth:admin" not in scopes:
            # admin 全开已在 ROLE_PERMS；这里再兜底
            if user.role != "admin":
                raise PermissionError(f"missing permission: {perm}")

    def can_access_kb(self, user: User, kb_id: int, write: bool = False) -> bool:
        if user.role == "admin":
            return True
        need = "kb:write" if write else "kb:read"
        try:
            self.require(user, need)
        except PermissionError:
            return False
        bindings = (
            self.session.query(RoleBinding)
            .filter_by(user_id=user.id, resource_type="knowledge_base", resource_id=str(kb_id))
            .all()
        )
        if not bindings:
            # 无资源绑定时：有角色默认权限即可读；写仍要有 kb:write
            return True
        roles = {b.role for b in bindings}
        if write:
            return bool(roles & {"editor", "admin", "owner"})
        return bool(roles & {"viewer", "editor", "admin", "owner"})

    def list_users(self) -> list[User]:
        self.seed_defaults()
        return list(self.session.query(User).order_by(User.id).all())

    def list_api_keys(self, user_id: int | None = None) -> list[ApiKey]:
        q = self.session.query(ApiKey)
        if user_id is not None:
            q = q.filter_by(user_id=user_id)
        return list(q.order_by(ApiKey.id.desc()).all())

    def revoke_api_key(self, key_id: int, actor: str) -> ApiKey:
        key = self.session.get(ApiKey, key_id)
        if key is None:
            raise ValueError("api key not found")
        key.active = False
        self._audit(actor, "api_key_revoke", {"key_id": key_id, "name": key.name})
        self.session.flush()
        return key

    def list_audit(
        self,
        limit: int = 100,
        *,
        actor: str | None = None,
        action: str | None = None,
    ) -> list[AuditEvent]:
        q = self.session.query(AuditEvent)
        if actor:
            q = q.filter(AuditEvent.actor == actor)
        if action:
            q = q.filter(AuditEvent.action == action)
        return list(q.order_by(AuditEvent.id.desc()).limit(limit).all())

    def list_bindings(
        self, *, user_id: int | None = None, resource_type: str | None = None
    ) -> list[RoleBinding]:
        q = self.session.query(RoleBinding)
        if user_id is not None:
            q = q.filter_by(user_id=user_id)
        if resource_type:
            q = q.filter_by(resource_type=resource_type)
        return list(q.order_by(RoleBinding.id.desc()).all())

    def list_visible_kb_ids(self, user: User) -> list[int] | None:
        """返回 None 表示全部可见；否则仅返回绑定过的库。"""
        if user.role == "admin":
            return None
        bindings = self.list_bindings(user_id=user.id, resource_type="knowledge_base")
        if not bindings:
            return None
        return [int(b.resource_id) for b in bindings]

    def _audit(self, actor: str, action: str, detail: dict[str, Any] | None = None) -> None:
        self.session.add(AuditEvent(actor=actor, action=action, detail=detail or {}))
