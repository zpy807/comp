from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages"))

from auth.service import ROLE_PERMS, AuthService
from common.models import make_session_factory


def test_block1_users_roles_api_key_audit(tmp_path: Path):
    SessionLocal = make_session_factory(f"sqlite:///{(tmp_path / 'a.db').as_posix()}")
    with SessionLocal() as session:
        auth = AuthService(session)
        users = {u.username: u for u in auth.seed_defaults()}
        assert set(users) >= {"admin", "reviewer", "approver", "submitter"}
        assert "kb:admin" in ROLE_PERMS["admin"]
        assert "agent:confirm" not in ROLE_PERMS["submitter"]

        admin = users["admin"]
        key = auth.create_api_key(admin.id, "t1", ["kb:read", "audit:read"])
        assert key.token
        u2, scopes = auth.get_by_token(key.token)
        assert u2 and u2.username == "admin"
        assert "kb:read" in scopes

        auth.revoke_api_key(key.id, "admin")
        u3, _ = auth.get_by_token(key.token)
        assert u3 is None

        auth.require(admin, "auth:admin")
        try:
            auth.require(users["submitter"], "auth:admin")
            assert False
        except PermissionError:
            pass

        events = auth.list_audit(20)
        actions = {e.action for e in events}
        assert "api_key_create" in actions
        assert "api_key_revoke" in actions
        session.commit()
