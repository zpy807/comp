"""会话临时附件：上传、解析、TTL 清理。"""

from __future__ import annotations

import os
from datetime import timedelta
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from common.models import _utcnow
from ragbase.services.util import new_id
from ragbase.store.db import RagbaseTemporaryDocument

_TEXT_EXTS = {
    ".md",
    ".markdown",
    ".txt",
    ".csv",
    ".json",
    ".xml",
    ".yaml",
    ".yml",
    ".log",
    ".html",
}
_SUPPORTED = _TEXT_EXTS | {
    ".docx",
    ".doc",
    ".pdf",
    ".ppt",
    ".pptx",
    ".epub",
    ".mhtml",
    ".xlsx",
    ".xls",
    ".jpg",
    ".jpeg",
    ".png",
    ".gif",
    ".bmp",
    ".webp",
    ".mp3",
    ".wav",
    ".m4a",
    ".ogg",
}


def attachment_ttl_hours() -> int:
    raw = (os.getenv("RAGBASE_CHAT_ATTACHMENT_TTL_HOURS") or "").strip()
    if raw.isdigit() and int(raw) > 0:
        return int(raw)
    return 24


def attachment_wait_timeout_sec() -> int:
    raw = (os.getenv("RAGBASE_CHAT_ATTACHMENT_WAIT_TIMEOUT_SEC") or "").strip()
    if raw.isdigit() and int(raw) > 0:
        return int(raw)
    return 60


class TemporaryDocumentService:
    def __init__(self, session: Session, files_root: Path):
        self.session = session
        self.files_root = Path(files_root)
        self.files_root.mkdir(parents=True, exist_ok=True)

    def Create(
        self,
        *,
        session_id: str,
        file_name: str,
        content: bytes,
        mime_type: str = "",
        agent_id: str = "",
        tenant_id: int = 1,
    ) -> dict[str, Any]:
        name = Path(file_name or "upload.bin").name
        ext = Path(name).suffix.lower()
        if ext and ext not in _SUPPORTED:
            raise ValueError(f"unsupported file type: {ext}")
        if not content:
            raise ValueError("empty file")
        max_mb = int(os.getenv("MAX_FILE_SIZE_MB") or "50")
        if len(content) > max_mb * 1024 * 1024:
            raise ValueError(f"file too large (>{max_mb}MB)")
        tid = new_id()
        rel = f"chat_attachments/{session_id}/{tid}_{name}"
        path = self.files_root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        now = _utcnow()
        row = RagbaseTemporaryDocument(
            id=tid,
            tenant_id=tenant_id,
            session_id=session_id,
            file_name=name,
            file_type=ext.lstrip("."),
            file_size=len(content),
            mime_type=mime_type or "application/octet-stream",
            storage_path=str(path),
            status="processing",
            agent_id=agent_id or "",
            expires_at=now + timedelta(hours=attachment_ttl_hours()),
            created_at=now,
            updated_at=now,
        )
        self.session.add(row)
        self.session.flush()
        self._process_inline(row)
        return self._to_dict(row)

    def Get(self, session_id: str, attachment_id: str) -> dict[str, Any]:
        row = self._require(session_id, attachment_id)
        return self._to_dict(row)

    def List(self, session_id: str) -> list[dict[str, Any]]:
        rows = (
            self.session.query(RagbaseTemporaryDocument)
            .filter_by(session_id=session_id)
            .order_by(RagbaseTemporaryDocument.created_at.desc())
            .all()
        )
        return [self._to_dict(r) for r in rows]

    def PreviewPath(self, session_id: str, attachment_id: str) -> Path:
        row = self._require(session_id, attachment_id)
        path = Path(row.storage_path)
        if not path.exists():
            raise FileNotFoundError("attachment file missing")
        return path

    def Delete(self, session_id: str, attachment_id: str) -> None:
        row = self._require(session_id, attachment_id)
        path = Path(row.storage_path or "")
        if path.exists():
            try:
                path.unlink()
            except OSError:
                pass
        self.session.delete(row)
        self.session.flush()

    def PurgeExpired(self) -> int:
        now = _utcnow()
        rows = (
            self.session.query(RagbaseTemporaryDocument)
            .filter(RagbaseTemporaryDocument.expires_at.isnot(None))
            .filter(RagbaseTemporaryDocument.expires_at < now)
            .all()
        )
        n = 0
        for row in rows:
            path = Path(row.storage_path or "")
            if path.exists():
                try:
                    path.unlink()
                except OSError:
                    pass
            self.session.delete(row)
            n += 1
        self.session.flush()
        return n

    def WaitReady(self, session_id: str, attachment_ids: list[str], timeout_sec: int | None = None) -> list[dict]:
        """简化：附件已在 Create 时 inline 解析，直接返回就绪项。"""
        _ = timeout_sec
        out = []
        for aid in attachment_ids or []:
            try:
                out.append(self.Get(session_id, aid))
            except ValueError:
                continue
        return out

    def _process_inline(self, row: RagbaseTemporaryDocument) -> None:
        path = Path(row.storage_path)
        ext = Path(row.file_name).suffix.lower()
        try:
            if ext in _TEXT_EXTS and path.exists():
                text = path.read_text(encoding="utf-8", errors="ignore")
                row.content_text = text
                row.token_count = max(1, len(text) // 4)
                row.chunk_count = 1 if text.strip() else 0
            else:
                # 非文本：标记 ready，正文留空，智能体可按需 read_file
                row.content_text = ""
                row.token_count = 0
                row.chunk_count = 0
            row.status = "ready"
            row.error_message = ""
        except Exception as exc:  # noqa: BLE001
            row.status = "failed"
            row.error_message = str(exc)[:500]
        row.updated_at = _utcnow()
        self.session.flush()

    def _require(self, session_id: str, attachment_id: str) -> RagbaseTemporaryDocument:
        row = (
            self.session.query(RagbaseTemporaryDocument)
            .filter_by(id=attachment_id, session_id=session_id)
            .first()
        )
        if row is None:
            raise ValueError("attachment not found")
        return row

    def _to_dict(self, row: RagbaseTemporaryDocument) -> dict[str, Any]:
        return {
            "id": row.id,
            "session_id": row.session_id,
            "file_name": row.file_name,
            "file_type": row.file_type,
            "file_size": row.file_size,
            "mime_type": row.mime_type,
            "status": row.status,
            "token_count": row.token_count,
            "chunk_count": row.chunk_count,
            "image_refs": row.image_refs or [],
            "error_message": row.error_message or "",
            "expires_at": row.expires_at.isoformat() if row.expires_at else None,
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }
