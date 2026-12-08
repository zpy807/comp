"""长期记忆服务：设置、条目 CRUD、召回、主题/文档、整理、显式写入、抽取调度。"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import or_
from sqlalchemy.orm import Session

from common.models import _utcnow
from ragbase.services.util import new_id
from ragbase.store.db import (
    RagbaseMemoryDocAffinity,
    RagbaseMemoryItem,
    RagbaseMemorySubject,
    RagbaseMemoryTombstone,
    RagbaseMemoryTopicStat,
    RagbaseTenantKV,
)
from ragbase.types.memory import (
    DEFAULT_MEMORY_MAX_ITEMS,
    MEMORY_DOC_AFFINITY_MIN_HITS,
    MEMORY_KIND_FACT,
    MEMORY_KIND_INTEREST,
    MEMORY_KIND_PREFERENCE,
    MEMORY_KIND_PROFILE,
    MEMORY_KIND_TASK,
    MEMORY_ORIGIN_EXPLICIT,
    MEMORY_ORIGIN_EXTRACTED,
    MEMORY_ORIGIN_MANUAL,
    MEMORY_RECALL_MAX_ITEMS,
    MEMORY_RESIDENT_INTEREST_MAX_ITEMS,
    MEMORY_SEARCH_DEFAULT_ITEMS,
    MEMORY_SEARCH_MAX_ITEMS,
    MEMORY_STATUS_ACTIVE,
    MEMORY_STATUS_ARCHIVED,
    MEMORY_STATUS_PENDING,
    MEMORY_STATUS_SUPERSEDED,
    MEMORY_WRITE_AUTO,
    MAX_EXPORT_ITEMS,
    MAX_MEMORY_TOMBSTONES,
    RESIDENT_KINDS,
    SITUATIONAL_KINDS,
    MemoryConflictError,
    MemoryDisabledError,
    MemoryNotFoundError,
    MemorySensitiveError,
    clamp_importance,
    detect_explicit_memory,
    is_mostly_redacted,
    is_resident_kind,
    is_valid_kind,
    memory_fingerprint,
    memory_item_key,
    normalize_for_match,
    normalize_memory_config,
    normalize_topic_key,
    redact_sensitive,
    render_memory_block,
    render_memory_recall,
    sanitize_memory_content,
    sanitize_memory_topic,
    used_memories_from_items,
    wrap_memory_for_prompt,
)

logger = logging.getLogger(__name__)

_FORCED_CONSOLIDATE_INTERVAL = timedelta(minutes=1)
_CONSOLIDATE_MIN_ITEMS = 6
_STALE_TASK_AGE = timedelta(days=45)


def _normalize_subject_id(raw: str) -> str:
    """裸用户 id → web_user:<id>；已是 type:id 则原样。"""
    s = str(raw or "").strip()
    if not s:
        return ""
    if ":" in s:
        return s
    return f"web_user:{s}"


class MemoryService:
    def __init__(self, session: Session, *, tenant_id: int = 1, user_id: str = "user-local-admin"):
        self.session = session
        self.tenant_id = tenant_id
        self._raw_user_id = user_id or "user-local-admin"
        self.user_id = _normalize_subject_id(self._raw_user_id)

    def _bind_scope(self):
        """对照 ResolveScope：有请求上下文时跟聊天者工作区，否则用构造参数。"""
        from ragbase.services.memory_scope import (
            ErrNoMemoryScope,
            MemoryScope,
            resolve_scope,
        )

        try:
            scope = resolve_scope()
        except ErrNoMemoryScope:
            self.user_id = _normalize_subject_id(self._raw_user_id)
            return MemoryScope(tenant_id=int(self.tenant_id or 1), subject_id=self.user_id)
        self.tenant_id = int(scope.tenant_id)
        self.user_id = str(scope.subject_id)
        return scope

    # ------------------------------------------------------------------ config
    def WorkspaceConfig(self) -> dict[str, Any]:
        self._bind_scope()
        row = self.session.get(RagbaseTenantKV, {"tenant_id": self.tenant_id, "key": "memory-config"})
        return normalize_memory_config(dict(row.value or {}) if row else None)

    def SetWorkspaceConfig(self, config: dict[str, Any]) -> dict[str, Any]:
        cfg = normalize_memory_config({**self.WorkspaceConfig(), **(config or {})})
        row = self.session.get(RagbaseTenantKV, {"tenant_id": self.tenant_id, "key": "memory-config"})
        if row is None:
            self.session.add(RagbaseTenantKV(tenant_id=self.tenant_id, key="memory-config", value=cfg))
        else:
            row.value = cfg
            row.updated_at = _utcnow()
        self.session.flush()
        return cfg

    # ------------------------------------------------------------------ subject
    def EnsureSubject(self) -> RagbaseMemorySubject:
        self._bind_scope()
        row = (
            self.session.query(RagbaseMemorySubject)
            .filter_by(tenant_id=self.tenant_id, subject_id=self.user_id)
            .first()
        )
        if row:
            return row
        # 兼容旧数据：裸 user_id 当 subject_id
        legacy = (
            self.session.query(RagbaseMemorySubject)
            .filter_by(tenant_id=self.tenant_id, subject_id=self._raw_user_id)
            .first()
        )
        if legacy:
            legacy.subject_id = self.user_id
            legacy.principal_type = (self.user_id.split(":", 1)[0] if ":" in self.user_id else "web_user")
            self.session.flush()
            return legacy
        now = _utcnow()
        row = RagbaseMemorySubject(
            id=new_id(),
            tenant_id=self.tenant_id,
            subject_id=self.user_id,
            principal_type=(self.user_id.split(":", 1)[0] if ":" in self.user_id else "web_user"),
            enabled=True,
            created_at=now,
            updated_at=now,
        )
        self.session.add(row)
        self.session.flush()
        return row

    def _subject(self) -> RagbaseMemorySubject | None:
        self._bind_scope()
        row = (
            self.session.query(RagbaseMemorySubject)
            .filter_by(tenant_id=self.tenant_id, subject_id=self.user_id)
            .first()
        )
        if row:
            return row
        return (
            self.session.query(RagbaseMemorySubject)
            .filter_by(tenant_id=self.tenant_id, subject_id=self._raw_user_id)
            .first()
        )

    def UserEnabled(self) -> bool:
        subject = self._subject()
        if subject is not None:
            return bool(subject.enabled)
        # 兼容旧 KV
        row = self.session.get(
            RagbaseTenantKV, {"tenant_id": self.tenant_id, "key": f"memory-user:{self.user_id}"}
        )
        if not row:
            return True
        return bool((row.value or {}).get("enabled", True))

    def SetUserEnabled(self, enabled: bool) -> dict[str, Any]:
        subject = self.EnsureSubject()
        subject.enabled = bool(enabled)
        subject.updated_at = _utcnow()
        key = f"memory-user:{self.user_id}"
        row = self.session.get(RagbaseTenantKV, {"tenant_id": self.tenant_id, "key": key})
        val = {"enabled": bool(enabled)}
        if row is None:
            self.session.add(RagbaseTenantKV(tenant_id=self.tenant_id, key=key, value=val))
        else:
            row.value = val
            row.updated_at = _utcnow()
        self.session.flush()
        return self.Settings()

    def Settings(self) -> dict[str, Any]:
        ws = self.WorkspaceConfig()
        user_on = self.UserEnabled()
        count = (
            self.session.query(RagbaseMemoryItem)
            .filter_by(
                tenant_id=self.tenant_id,
                user_id=self.user_id,
                status=MEMORY_STATUS_ACTIVE,
            )
            .count()
        )
        return {
            "workspace_enabled": bool(ws.get("enabled")),
            "user_enabled": user_on,
            "effective": bool(ws.get("enabled")) and user_on,
            "write_mode": ws.get("write_mode") or "explicit_only",
            "item_count": count,
            "max_items": int(ws.get("max_items") or DEFAULT_MEMORY_MAX_ITEMS),
        }

    def Effective(self) -> bool:
        return bool(self.Settings().get("effective"))

    def _require_enabled(self) -> dict[str, Any]:
        cfg = self.WorkspaceConfig()
        if not cfg.get("enabled") or not self.UserEnabled():
            raise MemoryDisabledError("memory is disabled")
        return cfg

    # ------------------------------------------------------------------ items
    def ListItems(
        self, *, status: str = "active", limit: int = 50, offset: int = 0
    ) -> tuple[list[dict], int]:
        limit = 50 if limit <= 0 or limit > 200 else limit
        offset = max(0, offset)
        q = self.session.query(RagbaseMemoryItem).filter_by(
            tenant_id=self.tenant_id, user_id=self.user_id
        )
        if status:
            q = q.filter_by(status=status)
        total = q.count()
        rows = (
            q.order_by(RagbaseMemoryItem.updated_at.desc())
            .offset(offset)
            .limit(limit)
            .all()
        )
        return [self._to_dict(r) for r in rows], total

    def CreateItem(self, body: dict[str, Any]) -> dict[str, Any]:
        cfg = self._require_enabled()
        kind = str(body.get("kind") or MEMORY_KIND_FACT)
        if not is_valid_kind(kind):
            kind = MEMORY_KIND_FACT
        content = sanitize_memory_content(str(body.get("content") or ""))
        if not content:
            raise ValueError("content required")
        content = self._safe_content(content)
        importance = clamp_importance(int(body.get("importance") or 3))
        topic = sanitize_memory_topic(str(body.get("topic") or ""))
        origin = str(body.get("origin") or MEMORY_ORIGIN_MANUAL)
        status = str(body.get("status") or MEMORY_STATUS_ACTIVE)
        if status not in {
            MEMORY_STATUS_ACTIVE,
            MEMORY_STATUS_PENDING,
            MEMORY_STATUS_ARCHIVED,
            MEMORY_STATUS_SUPERSEDED,
        }:
            status = MEMORY_STATUS_ACTIVE
        return self._write(
            cfg,
            kind=kind,
            content=content,
            topic=topic,
            importance=importance,
            origin=origin,
            status=status,
            source_session_id=str(body.get("source_session_id") or ""),
            source_message_id=str(body.get("source_message_id") or ""),
            expires_at=body.get("expires_at"),
        )

    def UpdateItem(self, item_id: str, body: dict[str, Any]) -> dict[str, Any]:
        row = self._require(item_id)
        if "content" in body and body["content"] is not None:
            content = sanitize_memory_content(str(body["content"]))
            if not content:
                raise ValueError("empty content")
            content = self._safe_content(content)
            row.content = content
            row.normalized_key = memory_item_key(row.topic, content)
            row.origin = MEMORY_ORIGIN_MANUAL
        if "importance" in body and body["importance"] is not None:
            row.importance = clamp_importance(int(body["importance"]))
        if "kind" in body and body["kind"] and is_valid_kind(str(body["kind"])):
            row.kind = str(body["kind"])
        if "topic" in body and body["topic"] is not None:
            row.topic = sanitize_memory_topic(str(body["topic"]))
            row.normalized_key = memory_item_key(row.topic, row.content)
        if "status" in body and body["status"]:
            row.status = str(body["status"])
        row.updated_at = _utcnow()
        self.session.flush()
        self._rebuild_block()
        return self._to_dict(row)

    def DeleteItem(self, item_id: str) -> None:
        row = self._require(item_id)
        self._add_tombstone(row.topic, memory_fingerprint(row.content), row.source_message_id)
        self.session.delete(row)
        self.session.flush()
        self._rebuild_block()

    def Clear(self) -> int:
        self._tombstone_everything()
        n = (
            self.session.query(RagbaseMemoryItem)
            .filter_by(tenant_id=self.tenant_id, user_id=self.user_id)
            .delete(synchronize_session=False)
        )
        subject = self._subject()
        su = subject.id if subject else ""
        if su:
            self.session.query(RagbaseMemoryTopicStat).filter_by(
                tenant_id=self.tenant_id, subject_uuid=su
            ).delete(synchronize_session=False)
            self.session.query(RagbaseMemoryDocAffinity).filter_by(
                tenant_id=self.tenant_id, subject_uuid=su
            ).delete(synchronize_session=False)
        self.session.flush()
        self._rebuild_block()
        return int(n)

    def ConfirmPending(self, item_id: str) -> dict[str, Any]:
        row = self._require(item_id)
        if row.status != MEMORY_STATUS_PENDING:
            raise ValueError("only pending items can be confirmed")
        conflict = (
            self.session.query(RagbaseMemoryItem)
            .filter_by(
                tenant_id=self.tenant_id,
                user_id=self.user_id,
                status=MEMORY_STATUS_ACTIVE,
                normalized_key=row.normalized_key or memory_item_key(row.topic, row.content),
            )
            .filter(RagbaseMemoryItem.id != row.id)
            .first()
        )
        if conflict is not None:
            raise MemoryConflictError(
                f"conflicts with existing memory {conflict.id}: {conflict.content}"
            )
        row.status = MEMORY_STATUS_ACTIVE
        row.updated_at = _utcnow()
        self.session.flush()
        self._enforce_capacity(self.WorkspaceConfig())
        self._rebuild_block()
        return self._to_dict(row)

    def RejectItem(self, item_id: str) -> None:
        self.DeleteItem(item_id)

    # ------------------------------------------------------------------ recall / search
    def Recall(self, query: str, *, limit: int | None = None) -> dict[str, Any]:
        """返回 prompt 注入块 + used 列表（对齐 Go MemoryRecall）。"""
        from ragbase.types.memory import memory_allowed_for_agent
        from ragbase.tracing.langfuse.memory_obs import StartMemorySpan

        empty = {"prompt": "", "block": "", "recall": "", "used": [], "items": []}
        scope = self._bind_scope()
        span = StartMemorySpan(
            "memory.recall",
            metadata={
                "query_len": len(query or ""),
                "tenant_id": int(scope.tenant_id),
                "subject_id": scope.subject_id,
            },
        )
        try:
            if not memory_allowed_for_agent():
                if span is not None:
                    span.Finish({"outcome": "disabled", "reason": "agent_opt_out"})
                return empty
            if not self.Effective():
                if span is not None:
                    span.Finish({"outcome": "disabled", "reason": "workspace_or_user"})
                return empty
            subject = self._subject()
            if subject is None:
                if span is not None:
                    span.Finish({"outcome": "empty", "reason": "no_subject"})
                return empty

            owner_keys = list({self.user_id, self._raw_user_id})
            resident_rows = (
                self.session.query(RagbaseMemoryItem)
                .filter(
                    RagbaseMemoryItem.tenant_id == self.tenant_id,
                    RagbaseMemoryItem.user_id.in_(owner_keys),
                    RagbaseMemoryItem.status == MEMORY_STATUS_ACTIVE,
                )
                .filter(RagbaseMemoryItem.kind.in_(list(RESIDENT_KINDS)))
                .order_by(
                    RagbaseMemoryItem.importance.desc(), RagbaseMemoryItem.updated_at.desc()
                )
                .limit(60)
                .all()
            )
            standing = [r for r in resident_rows if r.kind != MEMORY_KIND_INTEREST]
            interests = [r for r in resident_rows if r.kind == MEMORY_KIND_INTEREST]
            selected_interests, relevant = self._select_interests(query, interests)
            block_items = [self._to_dict(r) for r in standing] + [
                self._to_dict(r) for r in selected_interests
            ]
            block = render_memory_block(block_items) or (subject.block_text or "")

            situ = (
                self.session.query(RagbaseMemoryItem)
                .filter(
                    RagbaseMemoryItem.tenant_id == self.tenant_id,
                    RagbaseMemoryItem.user_id.in_(owner_keys),
                    RagbaseMemoryItem.status == MEMORY_STATUS_ACTIVE,
                )
                .filter(RagbaseMemoryItem.kind.in_(list(SITUATIONAL_KINDS)))
                .order_by(
                    RagbaseMemoryItem.importance.desc(), RagbaseMemoryItem.updated_at.desc()
                )
                .limit(80)
                .all()
            )
            resident_ids = {r.id for r in resident_rows}
            candidates = [r for r in situ if r.id not in resident_ids]
            max_items = limit or MEMORY_RECALL_MAX_ITEMS
            matched = self._lexical_select(query, candidates, max_items=max_items)
            recall_text = render_memory_recall([self._to_dict(r) for r in matched])
            prompt = wrap_memory_for_prompt(block, recall_text)
            if not prompt:
                if span is not None:
                    span.Finish({"outcome": "empty", "reason": "no_prompt"})
                return empty

            used_rows = list(standing) + list(relevant) + list(matched)
            for r in used_rows:
                r.use_count = int(r.use_count or 0) + 1
                r.last_used_at = _utcnow()
            self.session.flush()
            used = used_memories_from_items([self._to_dict(r) for r in used_rows])
            if span is not None:
                span.Finish(
                    {
                        "outcome": "ok",
                        "items": len(used),
                        "memory_ids": [
                            str(getattr(r, "id", "") or "") for r in used_rows if r
                        ],
                    }
                )
            result = {
                "prompt": prompt,
                "block": block,
                "recall": recall_text,
                "used": used,
                "items": [self._to_dict(r) for r in used_rows],
            }
        finally:
            # span 已在各早退路径 Finish；成功路径也已 Finish。这里兜底防漏。
            if span is not None and not getattr(span, "_ended", True):
                try:
                    span.Finish({"outcome": "incomplete"})
                except Exception:
                    pass
        return result

    def Search(self, query: str, *, limit: int | None = None) -> list[dict[str, Any]]:
        if not self.Effective():
            return []
        lim = limit or MEMORY_SEARCH_DEFAULT_ITEMS
        lim = max(1, min(MEMORY_SEARCH_MAX_ITEMS, lim))
        rows = (
            self.session.query(RagbaseMemoryItem)
            .filter_by(tenant_id=self.tenant_id, user_id=self.user_id, status=MEMORY_STATUS_ACTIVE)
            .order_by(RagbaseMemoryItem.importance.desc(), RagbaseMemoryItem.updated_at.desc())
            .limit(200)
            .all()
        )
        matched = self._lexical_select(query, rows, max_items=lim, require_query=True)
        for r in matched:
            r.use_count = int(r.use_count or 0) + 1
            r.last_used_at = _utcnow()
        self.session.flush()
        return [self._to_dict(r) for r in matched]

    # ------------------------------------------------------------------ topics
    def ListTopics(self, *, limit: int = 50, offset: int = 0) -> tuple[list[dict], int]:
        subject = self.EnsureSubject()
        limit = 50 if limit <= 0 or limit > 200 else limit
        offset = max(0, offset)
        q = self.session.query(RagbaseMemoryTopicStat).filter_by(
            tenant_id=self.tenant_id, subject_uuid=subject.id
        )
        total = q.count()
        threshold = int(self.WorkspaceConfig().get("interest_threshold") or 3)
        rows = (
            q.order_by(RagbaseMemoryTopicStat.hits.desc(), RagbaseMemoryTopicStat.last_seen_at.desc())
            .offset(offset)
            .limit(limit)
            .all()
        )
        out = []
        for r in rows:
            out.append(
                {
                    "id": r.id,
                    "topic": r.topic,
                    "aliases": list(r.aliases or []),
                    "hits": r.hits,
                    "threshold": int(getattr(r, "threshold", None) or threshold),
                    "last_seen_at": r.last_seen_at.isoformat() if r.last_seen_at else None,
                }
            )
        return out, total

    def PromoteTopic(self, topic_id: str) -> dict[str, Any]:
        cfg = self._require_enabled()
        subject = self.EnsureSubject()
        row = self.session.get(RagbaseMemoryTopicStat, topic_id)
        if row is None or row.tenant_id != self.tenant_id or row.subject_uuid != subject.id:
            raise MemoryNotFoundError("topic not found")
        item = self._write(
            cfg,
            kind=MEMORY_KIND_INTEREST,
            content=f"长期关注：{row.topic}",
            topic=row.topic,
            importance=3,
            origin=MEMORY_ORIGIN_EXTRACTED,
            status=MEMORY_STATUS_ACTIVE,
        )
        self.session.delete(row)
        self.session.flush()
        return item

    def DeleteTopic(self, topic_id: str) -> None:
        subject = self.EnsureSubject()
        row = self.session.get(RagbaseMemoryTopicStat, topic_id)
        if row is None or row.tenant_id != self.tenant_id or row.subject_uuid != subject.id:
            raise MemoryNotFoundError("topic not found")
        self._add_tombstone(row.topic, memory_fingerprint(row.topic), "", kind="topic")
        self.session.delete(row)
        self.session.flush()

    def ObserveTopics(self, topics: list[str]) -> list[str]:
        """计数主题；达到阈值则提升为 interest。返回新提升的 topic。"""
        if not self.Effective():
            return []
        cfg = self.WorkspaceConfig()
        threshold = int(cfg.get("interest_threshold") or 3)
        subject = self.EnsureSubject()
        promoted: list[str] = []
        now = _utcnow()
        for raw in topics or []:
            topic = sanitize_memory_topic(str(raw or ""))
            key = normalize_topic_key(topic)
            if not key:
                continue
            if self._topic_forgotten(key):
                continue
            row = (
                self.session.query(RagbaseMemoryTopicStat)
                .filter_by(tenant_id=self.tenant_id, subject_uuid=subject.id)
                .filter(
                    or_(
                        RagbaseMemoryTopicStat.topic == topic,
                        RagbaseMemoryTopicStat.topic == key,
                    )
                )
                .first()
            )
            if row is None:
                # 模糊匹配别名
                for cand in (
                    self.session.query(RagbaseMemoryTopicStat)
                    .filter_by(tenant_id=self.tenant_id, subject_uuid=subject.id)
                    .all()
                ):
                    aliases = list(cand.aliases or [])
                    if key == normalize_topic_key(cand.topic) or any(
                        normalize_topic_key(a) == key for a in aliases
                    ):
                        row = cand
                        break
            if row is None:
                row = RagbaseMemoryTopicStat(
                    id=new_id(),
                    tenant_id=self.tenant_id,
                    subject_uuid=subject.id,
                    topic=topic,
                    aliases=[],
                    hits=1,
                    threshold=threshold,
                    last_seen_at=now,
                    created_at=now,
                )
                self.session.add(row)
            else:
                row.hits = int(row.hits or 0) + 1
                row.last_seen_at = now
                aliases = list(row.aliases or [])
                if topic and topic != row.topic and topic not in aliases:
                    aliases.append(topic)
                    row.aliases = aliases
            # autoflush=False 时必须显式 flush，否则同一次观察循环找不到刚写入的行
            self.session.flush()
            if row.hits >= threshold:
                try:
                    self._write(
                        cfg,
                        kind=MEMORY_KIND_INTEREST,
                        content=f"长期关注：{row.topic}",
                        topic=row.topic,
                        importance=3,
                        origin=MEMORY_ORIGIN_EXTRACTED,
                        status=MEMORY_STATUS_ACTIVE,
                    )
                    promoted.append(row.topic)
                    self.session.delete(row)
                except MemoryDisabledError:
                    pass
        self.session.flush()
        return promoted

    # ------------------------------------------------------------------ documents
    def ListDocuments(self, *, limit: int = 50, offset: int = 0) -> tuple[list[dict], int]:
        subject = self.EnsureSubject()
        limit = 50 if limit <= 0 or limit > 200 else limit
        offset = max(0, offset)
        q = (
            self.session.query(RagbaseMemoryDocAffinity)
            .filter_by(tenant_id=self.tenant_id, subject_uuid=subject.id)
            .filter(RagbaseMemoryDocAffinity.hits >= MEMORY_DOC_AFFINITY_MIN_HITS)
        )
        total = q.count()
        rows = (
            q.order_by(RagbaseMemoryDocAffinity.hits.desc(), RagbaseMemoryDocAffinity.last_used_at.desc())
            .offset(offset)
            .limit(limit)
            .all()
        )
        out = [
            {
                "id": r.id,
                "knowledge_id": r.knowledge_id,
                "knowledge_base_id": r.knowledge_base_id,
                "title": r.title,
                "hits": r.hits,
                "last_used_at": r.last_used_at.isoformat() if r.last_used_at else None,
            }
            for r in rows
        ]
        return out, total

    def DeleteDocument(self, doc_id: str) -> None:
        subject = self.EnsureSubject()
        row = self.session.get(RagbaseMemoryDocAffinity, doc_id)
        if row is None or row.tenant_id != self.tenant_id or row.subject_uuid != subject.id:
            raise MemoryNotFoundError("document affinity not found")
        self.session.delete(row)
        self.session.flush()

    def RecordAnswerSources(self, refs: list[dict[str, Any]]) -> None:
        if not self.Effective() or not refs:
            return
        subject = self.EnsureSubject()
        now = _utcnow()
        for ref in refs:
            kid = str(ref.get("knowledge_id") or ref.get("id") or "").strip()
            if not kid:
                continue
            row = (
                self.session.query(RagbaseMemoryDocAffinity)
                .filter_by(
                    tenant_id=self.tenant_id,
                    subject_uuid=subject.id,
                    knowledge_id=kid,
                )
                .first()
            )
            if row is None:
                row = RagbaseMemoryDocAffinity(
                    id=new_id(),
                    tenant_id=self.tenant_id,
                    subject_uuid=subject.id,
                    knowledge_id=kid,
                    knowledge_base_id=str(ref.get("knowledge_base_id") or ""),
                    title=str(ref.get("title") or ref.get("name") or ""),
                    hits=1,
                    last_used_at=now,
                    created_at=now,
                )
                self.session.add(row)
            else:
                row.hits = int(row.hits or 0) + 1
                row.last_used_at = now
                if ref.get("title"):
                    row.title = str(ref["title"])
        self.session.flush()

    def FamiliarKnowledgeIDs(self) -> list[str]:
        if not self.Effective():
            return []
        subject = self._subject()
        if subject is None:
            return []
        rows = (
            self.session.query(RagbaseMemoryDocAffinity)
            .filter_by(tenant_id=self.tenant_id, subject_uuid=subject.id)
            .filter(RagbaseMemoryDocAffinity.hits >= MEMORY_DOC_AFFINITY_MIN_HITS)
            .order_by(RagbaseMemoryDocAffinity.hits.desc())
            .limit(50)
            .all()
        )
        return [r.knowledge_id for r in rows if r.knowledge_id]

    def DocumentAffinity(self, knowledge_ids: list[str]) -> dict[str, int]:
        """对照 DocumentAffinity：返回文档命中次数。"""
        if not self.Effective() or not knowledge_ids:
            return {}
        cfg = self.WorkspaceConfig()
        if not cfg.get("retrieval_conditioning", True):
            return {}
        subject = self._subject()
        if subject is None:
            return {}
        ids = [str(x) for x in knowledge_ids if x][:200]
        if not ids:
            return {}
        rows = (
            self.session.query(RagbaseMemoryDocAffinity)
            .filter_by(tenant_id=self.tenant_id, subject_uuid=subject.id)
            .filter(RagbaseMemoryDocAffinity.knowledge_id.in_(ids))
            .all()
        )
        return {r.knowledge_id: int(r.hits or 0) for r in rows if r.knowledge_id}

    def RetrievalContextFor(self) -> dict[str, Any]:
        """对照 RetrievalContextFor：改写前的问者背景（无模型调用）。"""
        empty: dict[str, Any] = {
            "background": "",
            "interests": [],
            "documents": [],
            "items": [],
        }
        if not self.Effective():
            return empty
        cfg = self.WorkspaceConfig()
        if not cfg.get("retrieval_conditioning", True):
            return empty
        subject = self._subject()
        if subject is None:
            return empty

        from ragbase.types.memory import sanitize_memory_content

        rows = (
            self.session.query(RagbaseMemoryItem)
            .filter_by(
                tenant_id=self.tenant_id,
                user_id=self.user_id,
                status=MEMORY_STATUS_ACTIVE,
            )
            .filter(RagbaseMemoryItem.kind.in_([MEMORY_KIND_PROFILE, MEMORY_KIND_INTEREST]))
            .order_by(RagbaseMemoryItem.updated_at.desc())
            .limit(30)
            .all()
        )
        background_parts: list[str] = []
        interests: list[str] = []
        used: list[dict[str, Any]] = []
        budget = 0
        rune_budget = 800
        for row in rows:
            line = sanitize_memory_content(str(row.content or ""))
            if not line:
                continue
            cost = len(line) + 2
            if budget + cost > rune_budget:
                break
            budget += cost
            used.append(self._to_dict(row))
            if row.kind == MEMORY_KIND_INTEREST:
                interests.append(line)
            else:
                background_parts.append(line)

        docs: list[str] = []
        doc_rows = (
            self.session.query(RagbaseMemoryDocAffinity)
            .filter_by(tenant_id=self.tenant_id, subject_uuid=subject.id)
            .filter(RagbaseMemoryDocAffinity.hits >= MEMORY_DOC_AFFINITY_MIN_HITS)
            .order_by(RagbaseMemoryDocAffinity.hits.desc(), RagbaseMemoryDocAffinity.last_used_at.desc())
            .limit(5)
            .all()
        )
        for r in doc_rows:
            title = str(r.title or "").strip()
            if title:
                docs.append(title)

        return {
            "background": "；".join(background_parts),
            "interests": interests,
            "documents": docs,
            "items": used,
        }

    # ------------------------------------------------------------------ export / consolidate
    def Export(self) -> dict[str, Any]:
        items: list[dict] = []
        total = 0
        offset = 0
        while True:
            page, page_total = self.ListItems(status="", limit=500, offset=offset)
            total = page_total
            items.extend(page)
            if len(page) < 500 or len(items) >= total:
                break
            if len(items) >= MAX_EXPORT_ITEMS:
                break
            offset += 500
        return {
            "total": total,
            "truncated": len(items) < total,
            "data": items,
        }

    def ConsolidateNow(self) -> dict[str, Any]:
        cfg = self._require_enabled()
        subject = self.EnsureSubject()
        now = _utcnow()
        if subject.forced_consolidated_at and now - subject.forced_consolidated_at < _FORCED_CONSOLIDATE_INTERVAL:
            return {
                "merged": 0,
                "demoted": 0,
                "expired": 0,
                "reviewed": 0,
                "candidates": 0,
                "skipped": "too_soon",
            }
        active = (
            self.session.query(RagbaseMemoryItem)
            .filter_by(
                tenant_id=self.tenant_id,
                user_id=self.user_id,
                status=MEMORY_STATUS_ACTIVE,
            )
            .all()
        )
        reviewed = len(active)
        if reviewed < _CONSOLIDATE_MIN_ITEMS:
            subject.forced_consolidated_at = now
            subject.updated_at = now
            self.session.flush()
            return {
                "merged": 0,
                "demoted": 0,
                "expired": 0,
                "reviewed": reviewed,
                "candidates": 0,
                "skipped": "too_few_items",
            }

        expired = 0
        demoted = 0
        for row in active:
            if row.expires_at and row.expires_at <= now:
                row.status = MEMORY_STATUS_ARCHIVED
                row.invalid_at = now
                row.updated_at = now
                expired += 1
            elif row.kind == MEMORY_KIND_TASK and row.updated_at and now - row.updated_at > _STALE_TASK_AGE:
                row.status = MEMORY_STATUS_ARCHIVED
                row.invalid_at = now
                row.updated_at = now
                demoted += 1

        # 同 key 去重：保留重要度高、更新近的
        by_key: dict[str, list[RagbaseMemoryItem]] = {}
        still = [
            r
            for r in active
            if r.status == MEMORY_STATUS_ACTIVE
        ]
        for r in still:
            key = r.normalized_key or memory_item_key(r.topic, r.content)
            by_key.setdefault(key, []).append(r)
        merged = 0
        candidates = 0
        for key, group in by_key.items():
            if len(group) < 2:
                continue
            candidates += 1
            group.sort(key=lambda x: (-int(x.importance or 0), -(x.updated_at.timestamp() if x.updated_at else 0)))
            keep = group[0]
            for other in group[1:]:
                # 内容包含关系才合并
                a = normalize_for_match(keep.content)
                b = normalize_for_match(other.content)
                if a and b and (a in b or b in a or a == b):
                    other.status = MEMORY_STATUS_SUPERSEDED
                    other.superseded_by = keep.id
                    other.invalid_at = now
                    other.updated_at = now
                    merged += 1
                else:
                    # 近似词重叠
                    overlap = self._token_overlap(keep.content, other.content)
                    if overlap >= 0.3:
                        other.status = MEMORY_STATUS_SUPERSEDED
                        other.superseded_by = keep.id
                        other.invalid_at = now
                        other.updated_at = now
                        merged += 1

        subject.forced_consolidated_at = now
        subject.consolidated_at = now
        subject.updated_at = now
        self.session.flush()
        self._rebuild_block()
        result: dict[str, Any] = {
            "merged": merged,
            "demoted": demoted,
            "expired": expired,
            "reviewed": reviewed,
            "candidates": candidates,
        }
        if merged == 0 and demoted == 0 and expired == 0:
            result["skipped"] = "no_candidates" if candidates == 0 else "model_declined"
        return result

    # ------------------------------------------------------------------ explicit / extract
    def MaybeRememberExplicit(self, query: str, *, session_id: str = "", message_id: str = "") -> dict | None:
        statement = detect_explicit_memory(query)
        if not statement:
            return None
        if not self.Effective():
            return None
        cfg = self.WorkspaceConfig()
        try:
            return self._write(
                cfg,
                kind=MEMORY_KIND_FACT,
                content=statement,
                topic="",
                importance=4,
                origin=MEMORY_ORIGIN_EXPLICIT,
                status=MEMORY_STATUS_ACTIVE,
                source_session_id=session_id,
                source_message_id=message_id,
            )
        except (MemoryDisabledError, MemorySensitiveError):
            return None

    def ScheduleExtraction(self, session_id: str, message_id: str = "", chat_model_id: str = "") -> bool:
        cfg = self.WorkspaceConfig()
        if not cfg.get("enabled") or not self.UserEnabled():
            return False
        if cfg.get("write_mode") != MEMORY_WRITE_AUTO:
            return False
        if not session_id:
            return False
        subject = self.EnsureSubject()
        pending = list(subject.pending_sessions or [])
        if session_id not in pending:
            pending.append(session_id)
        subject.pending_sessions = pending[-32:]
        meta = dict(subject.meta or {})
        meta["last_extract_request"] = {
            "session_id": session_id,
            "message_id": message_id,
            "chat_model_id": chat_model_id,
            "at": _utcnow().isoformat(),
        }
        subject.meta = meta
        subject.updated_at = _utcnow()
        self.session.flush()
        return True

    def RunExtraction(
        self,
        *,
        messages: list[dict[str, Any]],
        session_id: str = "",
        inferred: bool = True,
    ) -> list[dict[str, Any]]:
        """从对话消息中启发式抽取（无模型时的确定性回退）。"""
        cfg = self.WorkspaceConfig()
        if not cfg.get("enabled") or not self.UserEnabled():
            return []
        if cfg.get("write_mode") != MEMORY_WRITE_AUTO and not any(
            detect_explicit_memory(str(m.get("content") or "")) for m in messages
        ):
            # auto 关闭时只处理显式
            created = []
            for m in messages:
                if str(m.get("role") or "") != "user":
                    continue
                item = self.MaybeRememberExplicit(
                    str(m.get("content") or ""),
                    session_id=session_id,
                    message_id=str(m.get("id") or ""),
                )
                if item:
                    created.append(item)
            return created

        created: list[dict] = []
        patterns = [
            (MEMORY_KIND_PREFERENCE, re.compile(r"(?:我(?:更)?喜欢|偏好|请(?:用|以)|不要|别)(.{2,40})")),
            (MEMORY_KIND_PROFILE, re.compile(r"(?:我是|我叫|我在|我的职位|我做)(.{2,40})")),
            (MEMORY_KIND_TASK, re.compile(r"(?:正在|目前在|本周要|需要完成)(.{2,40})")),
            (MEMORY_KIND_FACT, re.compile(r"(?:我们用的是|生产库|环境是|用的)(.{2,40})")),
        ]
        for m in messages:
            if str(m.get("role") or "") != "user":
                continue
            text = str(m.get("content") or "").strip()
            if not text:
                continue
            explicit = detect_explicit_memory(text)
            if explicit:
                try:
                    item = self._write(
                        cfg,
                        kind=MEMORY_KIND_FACT,
                        content=explicit,
                        topic="",
                        importance=4,
                        origin=MEMORY_ORIGIN_EXPLICIT,
                        status=MEMORY_STATUS_ACTIVE,
                        source_session_id=session_id,
                        source_message_id=str(m.get("id") or ""),
                    )
                    created.append(item)
                except (MemoryDisabledError, MemorySensitiveError, MemoryConflictError):
                    pass
                continue
            if cfg.get("write_mode") != MEMORY_WRITE_AUTO:
                continue
            for kind, pat in patterns:
                match = pat.search(text)
                if not match:
                    continue
                content = sanitize_memory_content(match.group(0))
                if len(content) < 4:
                    continue
                fp = memory_fingerprint(content)
                if self._is_tombstoned(fp, str(m.get("id") or "")):
                    continue
                status = MEMORY_STATUS_PENDING if inferred else MEMORY_STATUS_ACTIVE
                try:
                    item = self._write(
                        cfg,
                        kind=kind,
                        content=content,
                        topic="",
                        importance=3,
                        origin=MEMORY_ORIGIN_EXTRACTED,
                        status=status,
                        source_session_id=session_id,
                        source_message_id=str(m.get("id") or ""),
                    )
                    created.append(item)
                except (MemoryDisabledError, MemorySensitiveError):
                    pass
                break
        subject = self._subject()
        if subject:
            subject.last_extracted_at = _utcnow()
            pending = [s for s in (subject.pending_sessions or []) if s != session_id]
            subject.pending_sessions = pending
            subject.updated_at = _utcnow()
            self.session.flush()
        return created

    # ------------------------------------------------------------------ internals
    def _write(
        self,
        cfg: dict[str, Any],
        *,
        kind: str,
        content: str,
        topic: str,
        importance: int,
        origin: str,
        status: str,
        source_session_id: str = "",
        source_message_id: str = "",
        expires_at: Any = None,
    ) -> dict[str, Any]:
        subject = self.EnsureSubject()
        content = sanitize_memory_content(content)
        if not content:
            raise ValueError("empty content")
        content = self._safe_content(content)
        topic = sanitize_memory_topic(topic)
        key = memory_item_key(topic, content)
        fp = memory_fingerprint(content)
        if self._is_tombstoned(fp, source_message_id):
            raise MemoryDisabledError("previously forgotten")

        # pending 不顶替 active：留给用户确认；确认时再做冲突检查
        if status != MEMORY_STATUS_PENDING:
            active = (
                self.session.query(RagbaseMemoryItem)
                .filter_by(
                    tenant_id=self.tenant_id,
                    user_id=self.user_id,
                    status=MEMORY_STATUS_ACTIVE,
                )
                .all()
            )
            norm = normalize_for_match(content)
            for existing in active:
                en = normalize_for_match(existing.content)
                if not en or not norm:
                    continue
                if en == norm or (norm in en and len(norm) >= 6):
                    return self._to_dict(existing)
                if en in norm and len(en) >= 6:
                    return self._supersede(
                        existing,
                        subject,
                        kind,
                        content,
                        topic,
                        key,
                        importance,
                        origin,
                        status,
                        source_session_id,
                        source_message_id,
                        expires_at,
                    )

            same = next((r for r in active if (r.normalized_key or "") == key and key), None)
            if same is not None:
                return self._supersede(
                    same,
                    subject,
                    kind,
                    content,
                    topic,
                    key,
                    importance,
                    origin,
                    status,
                    source_session_id,
                    source_message_id,
                    expires_at,
                )

        now = _utcnow()
        exp = None
        if expires_at:
            if isinstance(expires_at, datetime):
                exp = expires_at
            else:
                try:
                    exp = datetime.fromisoformat(str(expires_at).replace("Z", "+00:00")).replace(tzinfo=None)
                except Exception:
                    exp = None
        row = RagbaseMemoryItem(
            id=new_id(),
            tenant_id=self.tenant_id,
            user_id=self.user_id,
            subject_uuid=subject.id,
            kind=kind,
            content=content,
            topic=topic,
            normalized_key=key,
            importance=importance,
            origin=origin,
            status=status,
            source_session_id=source_session_id,
            source_message_id=source_message_id,
            valid_from=now,
            expires_at=exp,
            created_at=now,
            updated_at=now,
        )
        self.session.add(row)
        self.session.flush()
        if status == MEMORY_STATUS_ACTIVE:
            self._enforce_capacity(cfg)
            self._rebuild_block()
        return self._to_dict(row)

    def _supersede(
        self,
        old: RagbaseMemoryItem,
        subject: RagbaseMemorySubject,
        kind: str,
        content: str,
        topic: str,
        key: str,
        importance: int,
        origin: str,
        status: str,
        source_session_id: str,
        source_message_id: str,
        expires_at: Any,
    ) -> dict[str, Any]:
        now = _utcnow()
        new_id_ = new_id()
        old.status = MEMORY_STATUS_SUPERSEDED
        old.superseded_by = new_id_
        old.invalid_at = now
        old.updated_at = now
        exp = None
        if isinstance(expires_at, datetime):
            exp = expires_at
        row = RagbaseMemoryItem(
            id=new_id_,
            tenant_id=self.tenant_id,
            user_id=self.user_id,
            subject_uuid=subject.id,
            kind=kind,
            content=content,
            topic=topic or old.topic,
            normalized_key=key,
            importance=importance,
            origin=origin,
            status=status,
            source_session_id=source_session_id,
            source_message_id=source_message_id,
            replaces_id=old.id,
            valid_from=now,
            expires_at=exp,
            created_at=now,
            updated_at=now,
        )
        self.session.add(row)
        self.session.flush()
        if status == MEMORY_STATUS_ACTIVE:
            self._enforce_capacity(self.WorkspaceConfig())
            self._rebuild_block()
        return self._to_dict(row)

    def _enforce_capacity(self, cfg: dict[str, Any]) -> None:
        max_items = int(cfg.get("max_items") or DEFAULT_MEMORY_MAX_ITEMS)
        rows = (
            self.session.query(RagbaseMemoryItem)
            .filter_by(
                tenant_id=self.tenant_id,
                user_id=self.user_id,
                status=MEMORY_STATUS_ACTIVE,
            )
            .order_by(RagbaseMemoryItem.importance.asc(), RagbaseMemoryItem.updated_at.asc())
            .all()
        )
        overflow = len(rows) - max_items
        if overflow <= 0:
            return
        now = _utcnow()
        for row in rows[:overflow]:
            # 常驻条目尽量保留
            if is_resident_kind(row.kind) and row.importance >= 4:
                continue
            row.status = MEMORY_STATUS_ARCHIVED
            row.invalid_at = now
            row.updated_at = now
        self.session.flush()

    def _rebuild_block(self) -> None:
        subject = self._subject()
        if subject is None:
            return
        rows = (
            self.session.query(RagbaseMemoryItem)
            .filter_by(
                tenant_id=self.tenant_id,
                user_id=self.user_id,
                status=MEMORY_STATUS_ACTIVE,
            )
            .filter(RagbaseMemoryItem.kind.in_(list(RESIDENT_KINDS)))
            .order_by(RagbaseMemoryItem.importance.desc(), RagbaseMemoryItem.updated_at.desc())
            .limit(60)
            .all()
        )
        subject.block_text = render_memory_block([self._to_dict(r) for r in rows])
        subject.item_count = (
            self.session.query(RagbaseMemoryItem)
            .filter_by(
                tenant_id=self.tenant_id,
                user_id=self.user_id,
                status=MEMORY_STATUS_ACTIVE,
            )
            .count()
        )
        subject.updated_at = _utcnow()
        self.session.flush()

    def _lexical_select(
        self,
        query: str,
        candidates: list[RagbaseMemoryItem],
        *,
        max_items: int,
        require_query: bool = False,
    ) -> list[RagbaseMemoryItem]:
        q = (query or "").strip().lower()
        scored: list[tuple[float, RagbaseMemoryItem]] = []
        q_tokens = set(re.findall(r"[\w\u4e00-\u9fff]+", q))
        for row in candidates:
            if row.expires_at and row.expires_at <= _utcnow():
                continue
            text = f"{row.topic} {row.content}".lower()
            score = 0.0
            if not q:
                score = float(row.importance or 0)
            else:
                if q in text:
                    score += 3.0
                tokens = set(re.findall(r"[\w\u4e00-\u9fff]+", text))
                if q_tokens:
                    overlap = len(q_tokens & tokens) / max(1, len(q_tokens))
                    score += overlap * 4.0
                # 单字中文
                for ch in q:
                    if "\u4e00" <= ch <= "\u9fff" and ch in text:
                        score += 0.15
            score += float(row.importance or 0) * 0.2
            if require_query and score < 0.5:
                continue
            if score > 0 or (not require_query and not q):
                scored.append((score, row))
        scored.sort(key=lambda x: (-x[0],))
        return [r for _, r in scored[:max_items]]

    def _select_interests(
        self, query: str, interests: list[RagbaseMemoryItem]
    ) -> tuple[list[RagbaseMemoryItem], list[RagbaseMemoryItem]]:
        if not interests:
            return [], []
        selected = self._lexical_select(
            query, interests, max_items=MEMORY_RESIDENT_INTEREST_MAX_ITEMS
        )
        if not selected:
            selected = interests[:MEMORY_RESIDENT_INTEREST_MAX_ITEMS]
        # relevant = 真正被 query 命中的
        relevant = self._lexical_select(
            query, interests, max_items=MEMORY_RESIDENT_INTEREST_MAX_ITEMS, require_query=True
        )
        return selected, relevant

    def _safe_content(self, content: str) -> str:
        redacted, changed = redact_sensitive(content)
        if changed:
            if is_mostly_redacted(redacted):
                raise MemorySensitiveError("statement was sensitive material")
            return sanitize_memory_content(redacted)
        return content

    def _add_tombstone(
        self, topic: str, fingerprint: str, source_message_id: str, *, kind: str = "item"
    ) -> None:
        if not fingerprint and not topic:
            return
        subject = self.EnsureSubject()
        fp = fingerprint or memory_fingerprint(topic)
        exists = (
            self.session.query(RagbaseMemoryTombstone)
            .filter_by(tenant_id=self.tenant_id, subject_uuid=subject.id, key=fp)
            .first()
        )
        if exists:
            return
        self.session.add(
            RagbaseMemoryTombstone(
                id=new_id(),
                tenant_id=self.tenant_id,
                subject_uuid=subject.id,
                kind=kind,
                key=fp,
                content=topic or "",
                created_at=_utcnow(),
            )
        )
        # 控制上限
        rows = (
            self.session.query(RagbaseMemoryTombstone)
            .filter_by(tenant_id=self.tenant_id, subject_uuid=subject.id)
            .order_by(RagbaseMemoryTombstone.created_at.asc())
            .all()
        )
        overflow = len(rows) + 1 - MAX_MEMORY_TOMBSTONES
        if overflow > 0:
            for old in rows[:overflow]:
                self.session.delete(old)
        self.session.flush()

    def _is_tombstoned(self, fingerprint: str, source_message_id: str) -> bool:
        subject = self._subject()
        if subject is None:
            return False
        if fingerprint:
            hit = (
                self.session.query(RagbaseMemoryTombstone)
                .filter_by(tenant_id=self.tenant_id, subject_uuid=subject.id, key=fingerprint)
                .first()
            )
            if hit:
                return True
        # source_message_id 存在 content 字段不够，用 key 前缀不够；跳过 message 精确匹配除非存在
        return False

    def _topic_forgotten(self, key: str) -> bool:
        subject = self._subject()
        if subject is None or not key:
            return False
        rows = (
            self.session.query(RagbaseMemoryTombstone)
            .filter_by(tenant_id=self.tenant_id, subject_uuid=subject.id, kind="topic")
            .all()
        )
        for r in rows:
            if normalize_topic_key(r.content or "") == key or r.key == key:
                return True
        return False

    def _tombstone_everything(self) -> None:
        budget = MAX_MEMORY_TOMBSTONES
        for status in (
            MEMORY_STATUS_ACTIVE,
            MEMORY_STATUS_PENDING,
            MEMORY_STATUS_ARCHIVED,
            MEMORY_STATUS_SUPERSEDED,
        ):
            if budget <= 0:
                return
            rows, _ = self.ListItems(status=status, limit=min(budget, 200), offset=0)
            for item in rows:
                self._add_tombstone(
                    str(item.get("topic") or ""),
                    memory_fingerprint(str(item.get("content") or "")),
                    str(item.get("source_message_id") or ""),
                )
                budget -= 1
                if budget <= 0:
                    return

    def _token_overlap(self, a: str, b: str) -> float:
        ta = set(re.findall(r"[\w\u4e00-\u9fff]+", (a or "").lower()))
        tb = set(re.findall(r"[\w\u4e00-\u9fff]+", (b or "").lower()))
        if not ta or not tb:
            return 0.0
        return len(ta & tb) / max(len(ta | tb), 1)

    def _require(self, item_id: str) -> RagbaseMemoryItem:
        row = self.session.get(RagbaseMemoryItem, item_id)
        if row is None or row.tenant_id != self.tenant_id or row.user_id != self.user_id:
            raise MemoryNotFoundError("memory item not found")
        return row

    def _to_dict(self, row: RagbaseMemoryItem) -> dict[str, Any]:
        return {
            "id": row.id,
            "kind": row.kind,
            "content": row.content,
            "topic": row.topic or "",
            "importance": row.importance,
            "origin": row.origin,
            "status": row.status,
            "source_session_id": row.source_session_id or "",
            "source_message_id": row.source_message_id or "",
            "normalized_key": row.normalized_key or "",
            "replaces_id": row.replaces_id or "",
            "valid_from": row.valid_from.isoformat() if row.valid_from else (
                row.created_at.isoformat() if row.created_at else None
            ),
            "invalid_at": row.invalid_at.isoformat() if row.invalid_at else None,
            "expires_at": row.expires_at.isoformat() if row.expires_at else None,
            "superseded_by": row.superseded_by or "",
            "last_used_at": row.last_used_at.isoformat() if row.last_used_at else None,
            "use_count": row.use_count or 0,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        }


# 兼容旧调用名
def get_memory_service(session: Session, **kwargs: Any) -> MemoryService:
    return MemoryService(session, **kwargs)
