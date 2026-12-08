"""运行中追加消息（对齐 Go handler/session/steer.go）。"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from common.models import _utcnow
from ragbase.services.util import new_id
from ragbase.store.db import RagbaseMessage, RagbaseSessionSteer

MAX_STEER_QUEUE = 10
MAX_STEER_QUERY_LEN = 10000


class SessionSteerService:
    def __init__(self, session: Session):
        self.session = session

    def Enqueue(
        self,
        session_id: str,
        *,
        query: str,
        delivery: str = "after",
        expected_assistant_message_id: str = "",
        steer_id: str | None = None,
        mentioned_items: list | None = None,
    ) -> dict[str, Any]:
        content = (query or "").strip()
        if not content:
            raise ValueError("query required")
        if len(content) > MAX_STEER_QUERY_LEN:
            raise ValueError("query too long")
        delivery = (delivery or "after").lower()
        if delivery not in {"after", "inject"}:
            raise ValueError("invalid delivery")

        from ragbase.store.db import RagbaseSession

        sess = self.session.get(RagbaseSession, session_id)
        if sess is not None and (sess.kind or "") == "automation":
            raise ValueError("manual messages are not allowed on automation sessions")

        active = (
            self.session.query(RagbaseMessage)
            .filter_by(session_id=session_id, role="assistant", is_completed=False)
            .order_by(RagbaseMessage.created_at.desc())
            .first()
        )
        if active is None:
            return {"status": "new_run", "success": True}

        assistant_id = expected_assistant_message_id or active.id
        pending = (
            self.session.query(RagbaseSessionSteer)
            .filter_by(session_id=session_id, consumed=False, dropped=False)
            .count()
        )
        if pending >= MAX_STEER_QUEUE:
            raise ValueError("steer queue full")

        sid = (steer_id or "").strip() or new_id()
        existing = self.session.get(RagbaseSessionSteer, sid)
        if existing and existing.session_id == session_id and not existing.consumed:
            return {
                "success": True,
                "status": "already_injected" if existing.delivery == "inject" else "queued",
                "steer_id": existing.id,
                "delivery": existing.delivery,
                "assistant_message_id": existing.assistant_message_id,
            }

        row = RagbaseSessionSteer(
            id=sid,
            session_id=session_id,
            assistant_message_id=assistant_id,
            content=content,
            delivery=delivery,
            mentioned_items=list(mentioned_items or []),
            created_at=_utcnow(),
        )
        self.session.add(row)
        self.session.flush()
        return {
            "success": True,
            "status": "queued",
            "steer_id": row.id,
            "delivery": row.delivery,
            "assistant_message_id": assistant_id,
        }

    def List(self, session_id: str) -> list[dict[str, Any]]:
        rows = (
            self.session.query(RagbaseSessionSteer)
            .filter_by(session_id=session_id, consumed=False, dropped=False)
            .order_by(RagbaseSessionSteer.created_at.asc())
            .all()
        )
        return [self._to_dict(r) for r in rows]

    def PromoteInject(self, session_id: str, steer_id: str) -> dict[str, Any]:
        row = self._require(session_id, steer_id)
        row.delivery = "inject"
        self.session.flush()
        return self._to_dict(row)

    def Remove(self, session_id: str, steer_id: str) -> None:
        row = self._require(session_id, steer_id)
        if row.consumed:
            raise ValueError("steer already consumed")
        self.session.delete(row)
        self.session.flush()

    def DrainInject(self, session_id: str, assistant_message_id: str = "") -> list[dict[str, Any]]:
        q = self.session.query(RagbaseSessionSteer).filter_by(
            session_id=session_id, delivery="inject", consumed=False, dropped=False
        )
        if assistant_message_id:
            q = q.filter(
                (RagbaseSessionSteer.assistant_message_id == assistant_message_id)
                | (RagbaseSessionSteer.assistant_message_id == "")
            )
        rows = q.order_by(RagbaseSessionSteer.created_at.asc()).all()
        out = []
        for r in rows:
            r.consumed = True
            out.append(self._to_dict(r))
        self.session.flush()
        return out

    def PopAfter(self, session_id: str) -> dict[str, Any] | None:
        row = (
            self.session.query(RagbaseSessionSteer)
            .filter_by(session_id=session_id, delivery="after", consumed=False, dropped=False)
            .order_by(RagbaseSessionSteer.created_at.asc())
            .first()
        )
        if row is None:
            return None
        row.consumed = True
        self.session.flush()
        return self._to_dict(row)

    def DropAll(self, session_id: str) -> int:
        rows = (
            self.session.query(RagbaseSessionSteer)
            .filter_by(session_id=session_id, consumed=False, dropped=False)
            .all()
        )
        n = 0
        for r in rows:
            r.dropped = True
            n += 1
        self.session.flush()
        return n

    def _require(self, session_id: str, steer_id: str) -> RagbaseSessionSteer:
        row = self.session.get(RagbaseSessionSteer, steer_id)
        if row is None or row.session_id != session_id:
            raise ValueError("steer not found")
        return row

    def _to_dict(self, row: RagbaseSessionSteer) -> dict[str, Any]:
        return {
            "steer_id": row.id,
            "content": row.content,
            "delivery": row.delivery,
            "mentioned_items": row.mentioned_items or [],
            "expected_assistant_message_id": row.assistant_message_id,
            "consumed": bool(row.consumed),
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }
