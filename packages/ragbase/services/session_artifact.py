"""会话产物：列表、下载元数据、删除。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from common.models import _utcnow
from ragbase.services.util import new_id
from ragbase.store.db import RagbaseSession, RagbaseSessionArtifact


class SessionArtifactService:
    def __init__(self, session: Session, files_root: Path):
        self.session = session
        self.files_root = Path(files_root)

    def Add(
        self,
        *,
        session_id: str,
        message_id: str,
        file_name: str,
        content: bytes,
        source_path: str = "",
        file_type: str = "",
    ) -> dict[str, Any]:
        existing = (
            self.session.query(RagbaseSessionArtifact)
            .filter_by(session_id=session_id, message_id=message_id)
            .order_by(RagbaseSessionArtifact.index.desc())
            .first()
        )
        idx = (existing.index + 1) if existing else 0
        # 同名路径升版本
        same = (
            self.session.query(RagbaseSessionArtifact)
            .filter_by(session_id=session_id, file_name=file_name, deleted_at=None)
            .order_by(RagbaseSessionArtifact.created_at.desc())
            .first()
        )
        version = (same.version_count + 1) if same else 1
        aid = new_id()
        rel = f"chat_artifacts/{session_id}/{message_id}/{idx}_{Path(file_name).name}"
        path = self.files_root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content or b"")
        row = RagbaseSessionArtifact(
            id=aid,
            session_id=session_id,
            message_id=message_id,
            index=idx,
            handle=f"resource://{aid}",
            file_name=file_name,
            file_type=file_type or Path(file_name).suffix.lstrip("."),
            file_size=len(content or b""),
            source_path=source_path or f"/workspace/output/{file_name}",
            storage_path=str(path),
            version_count=version,
            created_at=_utcnow(),
        )
        self.session.add(row)
        self.session.flush()
        return self._to_dict(row)

    def ListMessage(self, session_id: str, message_id: str) -> list[dict[str, Any]]:
        rows = (
            self.session.query(RagbaseSessionArtifact)
            .filter_by(session_id=session_id, message_id=message_id)
            .order_by(RagbaseSessionArtifact.index.asc())
            .all()
        )
        return [self._to_dict(r) for r in rows]

    def ListSession(self, session_id: str) -> list[dict[str, Any]]:
        rows = (
            self.session.query(RagbaseSessionArtifact)
            .filter_by(session_id=session_id)
            .order_by(RagbaseSessionArtifact.created_at.asc())
            .all()
        )
        return [self._to_dict(r) for r in rows]

    def GetFile(self, session_id: str, message_id: str, index: int) -> tuple[RagbaseSessionArtifact, Path]:
        row = (
            self.session.query(RagbaseSessionArtifact)
            .filter_by(session_id=session_id, message_id=message_id, index=index)
            .first()
        )
        if row is None or row.deleted_at is not None:
            raise ValueError("artifact not found")
        path = Path(row.storage_path)
        if not path.exists():
            raise FileNotFoundError("artifact bytes missing")
        return row, path

    def SoftDelete(self, session_id: str, message_id: str, index: int) -> None:
        row = (
            self.session.query(RagbaseSessionArtifact)
            .filter_by(session_id=session_id, message_id=message_id, index=index)
            .first()
        )
        if row is None:
            raise ValueError("artifact not found")
        row.deleted_at = _utcnow()
        path = Path(row.storage_path or "")
        if path.exists():
            try:
                path.unlink()
            except OSError:
                pass
        self.session.flush()

    def Library(
        self,
        *,
        user_id: str,
        keyword: str = "",
        file_types: list[str] | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        page = max(1, int(page or 1))
        page_size = max(1, min(int(page_size or 20), 100))
        sess_ids = [
            s.id
            for s in self.session.query(RagbaseSession)
            .filter_by(user_id=user_id)
            .filter(RagbaseSession.deleted_at.is_(None))
            .all()
        ]
        if not sess_ids:
            return {"items": [], "total": 0, "page": page, "page_size": page_size}
        q = (
            self.session.query(RagbaseSessionArtifact)
            .filter(RagbaseSessionArtifact.session_id.in_(sess_ids))
            .filter(RagbaseSessionArtifact.deleted_at.is_(None))
        )
        if keyword:
            like = f"%{keyword}%"
            q = q.filter(RagbaseSessionArtifact.file_name.ilike(like))
        if file_types:
            norms = [t.lstrip(".").lower() for t in file_types if t]
            if norms:
                q = q.filter(RagbaseSessionArtifact.file_type.in_(norms))
        # 同会话同名只保留最新
        rows = q.order_by(RagbaseSessionArtifact.created_at.desc()).all()
        latest: dict[tuple[str, str], RagbaseSessionArtifact] = {}
        for r in rows:
            key = (r.session_id, r.file_name)
            if key not in latest:
                latest[key] = r
        items_all = list(latest.values())
        total = len(items_all)
        start = (page - 1) * page_size
        page_rows = items_all[start : start + page_size]
        titles = {
            s.id: s.title
            for s in self.session.query(RagbaseSession).filter(RagbaseSession.id.in_([r.session_id for r in page_rows])).all()
        }
        data = []
        for r in page_rows:
            d = self._to_dict(r)
            d["session_title"] = titles.get(r.session_id, "")
            data.append(d)
        return {"items": data, "total": total, "page": page, "page_size": page_size}

    def DeleteLibraryFile(self, *, session_id: str, message_id: str, index: int) -> dict[str, Any]:
        row = (
            self.session.query(RagbaseSessionArtifact)
            .filter_by(session_id=session_id, message_id=message_id, index=index)
            .first()
        )
        if row is None:
            raise ValueError("artifact not found")
        name = row.file_name
        siblings = (
            self.session.query(RagbaseSessionArtifact)
            .filter_by(session_id=session_id, file_name=name)
            .all()
        )
        n = 0
        for s in siblings:
            s.deleted_at = _utcnow()
            path = Path(s.storage_path or "")
            if path.exists():
                try:
                    path.unlink()
                except OSError:
                    pass
            n += 1
        self.session.flush()
        return {"file_name": name, "deleted": n}

    def _to_dict(self, row: RagbaseSessionArtifact) -> dict[str, Any]:
        return {
            "id": row.id,
            "session_id": row.session_id,
            "message_id": row.message_id,
            "index": row.index,
            "handle": row.handle or "",
            "file_name": row.file_name,
            "file_type": row.file_type,
            "file_size": row.file_size,
            "source_path": row.source_path,
            "mod_time": row.created_at.isoformat() if row.created_at else None,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "deleted_at": row.deleted_at.isoformat() if row.deleted_at else None,
            "version_count": row.version_count,
        }
