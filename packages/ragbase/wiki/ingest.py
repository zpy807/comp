"""Wiki 入库流水线（Scope A：同步友好）。

阶段对应 Ragbase：
1. candidates（Pass0）— 抽实体/概念候选
2. write pages — 简化后的 cite+reduce，一次 LLM 写出页面
3. finalize — 重建链接、保证 summary 页、清空目录
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Callable

from sqlalchemy.orm import Session

from common.models import _utcnow
from ragbase.services.util import new_id
from ragbase.store.db import (
    RagbaseChunk,
    RagbaseKnowledge,
    RagbaseKnowledgeBase,
    RagbaseWikiFolder,
    RagbaseWikiIssue,
    RagbaseWikiPage,
    RagbaseWikiPageRevision,
    RagbaseWikiPendingOp,
)
from ragbase.wiki.prompts import (
    GRANULARITY_GUIDANCE,
    WIKI_CANDIDATE_SLUG_PROMPT,
    WIKI_PAGES_WRITE_PROMPT,
)
from ragbase.wiki.slug import is_valid_page_type, slugify, suggest_slug

logger = logging.getLogger(__name__)

ChatFn = Callable[[list[dict[str, str]]], str]

TASK_INGEST = "wiki:ingest"
TASK_FINALIZE = "wiki:finalize"


def should_run_wiki(kb: Any) -> bool:
    """indexing_strategy.wiki_enabled 开着，且 wiki_config.auto_generate 不是 false。"""
    if kb is None:
        return False
    indexing = getattr(kb, "indexing_strategy", None) or {}
    if not indexing.get("wiki_enabled"):
        return False
    cfg = getattr(kb, "wiki_config", None) or {}
    auto = cfg.get("auto_generate")
    if auto is False:
        return False
    return True


def _granularity(kb: Any) -> str:
    cfg = (getattr(kb, "wiki_config", None) or {}) if kb else {}
    g = str(cfg.get("extraction_granularity") or "standard").strip().lower()
    if g not in GRANULARITY_GUIDANCE:
        return "standard"
    return g


def _doc_text(session: Session, knowledge_id: str) -> str:
    chunks = (
        session.query(RagbaseChunk)
        .filter_by(knowledge_id=knowledge_id)
        .filter(RagbaseChunk.deleted_at.is_(None))
        .order_by(RagbaseChunk.chunk_index)
        .all()
    )
    parts = [c.content for c in chunks if (c.content or "").strip()]
    return "\n\n".join(parts)


def _parse_json_blob(text: str) -> dict[str, Any]:
    raw = (text or "").strip()
    if not raw:
        return {}
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        m = re.search(r"\{[\s\S]*\}", raw)
        if not m:
            return {}
        try:
            return json.loads(m.group(0))
        except json.JSONDecodeError:
            return {}


def enqueue_wiki_ingest(
    session: Session,
    *,
    knowledge_base_id: str,
    knowledge_id: str,
    process_now: bool = True,
    chat_fn: ChatFn | None = None,
) -> dict[str, Any]:
    """写入 pending，并可选立即同步处理。"""
    op = RagbaseWikiPendingOp(
        id=new_id(),
        knowledge_base_id=knowledge_base_id,
        knowledge_id=knowledge_id,
        task_type=TASK_INGEST,
        status="pending",
        fail_count=0,
        payload={},
    )
    session.add(op)
    session.flush()
    result: dict[str, Any] = {"pending_id": op.id, "status": "pending"}
    if process_now:
        try:
            result = process_wiki_ingest(session, op.id, chat_fn=chat_fn) or result
        except Exception as exc:  # noqa: BLE001
            logger.warning("wiki ingest sync failed: %s", exc)
            op.status = "failed"
            op.fail_count = int(op.fail_count or 0) + 1
            op.updated_at = _utcnow()
            result = {"pending_id": op.id, "status": "failed", "error": str(exc)}
    return result


def process_wiki_ingest(
    session: Session,
    pending_id: str,
    *,
    chat_fn: ChatFn | None = None,
) -> dict[str, Any]:
    """处理单条 wiki:ingest：candidates → write pages → 排队 finalize。"""
    op = session.get(RagbaseWikiPendingOp, pending_id)
    if op is None:
        return {"status": "missing"}
    if op.status == "done":
        return {"status": "done", "pending_id": op.id}

    kb = session.get(RagbaseKnowledgeBase, op.knowledge_base_id)
    if kb is None or not should_run_wiki(kb):
        op.status = "skipped"
        op.updated_at = _utcnow()
        return {"status": "skipped", "pending_id": op.id}

    kn = session.get(RagbaseKnowledge, op.knowledge_id)
    if kn is None or kn.deleted_at is not None:
        op.status = "skipped"
        op.updated_at = _utcnow()
        return {"status": "skipped", "reason": "knowledge_gone", "pending_id": op.id}

    if chat_fn is None:
        op.status = "skipped"
        op.updated_at = _utcnow()
        return {"status": "skipped", "reason": "no_chat_fn", "pending_id": op.id}

    op.status = "processing"
    op.updated_at = _utcnow()
    session.flush()

    content = _doc_text(session, op.knowledge_id)
    gran = _granularity(kb)
    language = "zh-CN"

    # —— Pass0：候选 slug ——
    cand_prompt = WIKI_CANDIDATE_SLUG_PROMPT.format(
        content=content[:12000],
        language=language,
        granularity=gran,
        granularity_guidance=GRANULARITY_GUIDANCE[gran],
    )
    cand_raw = chat_fn([{"role": "user", "content": cand_prompt}])
    candidates = _parse_json_blob(cand_raw)

    # —— write pages：一次调用产出页面列表 ——
    write_prompt = WIKI_PAGES_WRITE_PROMPT.format(
        content=content[:12000],
        candidates=json.dumps(candidates, ensure_ascii=False)[:8000],
        knowledge_id=op.knowledge_id,
        language=language,
        granularity=gran,
    )
    pages_raw = chat_fn([{"role": "user", "content": write_prompt}])
    pages_payload = _parse_json_blob(pages_raw)
    pages = list(pages_payload.get("pages") or [])

    from ragbase.services.wiki import WikiService

    wiki = WikiService(session)
    written = 0
    for item in pages:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        page_type = str(item.get("page_type") or "entity").strip()
        if not is_valid_page_type(page_type):
            page_type = "entity"
        slug = str(item.get("slug") or "").strip() or suggest_slug(title=title, page_type=page_type)
        body = str(item.get("content") or "")
        summary = str(item.get("summary") or "")
        aliases = item.get("aliases") if isinstance(item.get("aliases"), list) else []
        source_refs = item.get("source_refs")
        if not isinstance(source_refs, list) or not source_refs:
            source_refs = [op.knowledge_id]
        try:
            wiki.UpsertPageBySlug(
                knowledge_base_id=op.knowledge_base_id,
                slug=slug,
                title=title or slug,
                content=body,
                summary=summary,
                page_type=page_type,
                aliases=[str(a) for a in aliases],
                source_refs=[str(r) for r in source_refs],
                edit_source="pipeline",
                tenant_id=int(getattr(kb, "tenant_id", 1) or 1),
            )
            written += 1
        except Exception as exc:  # noqa: BLE001
            logger.warning("wiki write page %s failed: %s", slug, exc)

    # 保证有 summary/<knowledge_id>
    summary_slug = f"summary/{slugify(op.knowledge_id) or op.knowledge_id}"
    existing = wiki.GetPageBySlug(op.knowledge_base_id, summary_slug)
    if existing is None:
        wiki.UpsertPageBySlug(
            knowledge_base_id=op.knowledge_base_id,
            slug=summary_slug,
            title=getattr(kn, "title", None) or summary_slug,
            content=f"# {getattr(kn, 'title', '') or 'Document'}\n\n{content[:2000]}",
            summary=(getattr(kn, "title", None) or "document summary")[:200],
            page_type="summary",
            source_refs=[op.knowledge_id],
            edit_source="pipeline",
            tenant_id=int(getattr(kb, "tenant_id", 1) or 1),
        )
        written += 1

    op.status = "done"
    op.updated_at = _utcnow()
    session.flush()

    # finalize 任务
    fin = RagbaseWikiPendingOp(
        id=new_id(),
        knowledge_base_id=op.knowledge_base_id,
        knowledge_id=op.knowledge_id,
        task_type=TASK_FINALIZE,
        status="pending",
        payload={"from_ingest": op.id},
    )
    session.add(fin)
    session.flush()
    finalize_wiki(session, fin.id)

    return {
        "status": "done",
        "pending_id": op.id,
        "pages_written": written,
        "finalize_id": fin.id,
    }


def finalize_wiki(session: Session, pending_id: str) -> dict[str, Any]:
    """finalize：重建链接、清理空目录。"""
    op = session.get(RagbaseWikiPendingOp, pending_id)
    if op is None:
        return {"status": "missing"}
    if op.status == "done":
        return {"status": "done"}

    from ragbase.services.wiki import WikiService

    wiki = WikiService(session)
    try:
        wiki.RebuildLinks(op.knowledge_base_id)
        wiki.PruneEmptyFolders(op.knowledge_base_id)
        op.status = "done"
        op.updated_at = _utcnow()
        session.flush()
        return {"status": "done", "pending_id": op.id}
    except Exception as exc:  # noqa: BLE001
        op.status = "failed"
        op.fail_count = int(op.fail_count or 0) + 1
        op.updated_at = _utcnow()
        logger.warning("wiki finalize failed: %s", exc)
        return {"status": "failed", "error": str(exc), "pending_id": op.id}


def recover_pending_wiki_tasks(
    session_factory,
    *,
    chat_fn: ChatFn | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    """应用启动时扫一遍未完成的 wiki pending。"""
    done = 0
    failed = 0
    with session_factory() as session:
        rows = (
            session.query(RagbaseWikiPendingOp)
            .filter(RagbaseWikiPendingOp.status.in_(["pending", "processing", "failed"]))
            .order_by(RagbaseWikiPendingOp.created_at.asc())
            .limit(max(1, limit))
            .all()
        )
        for row in rows:
            try:
                if row.task_type == TASK_FINALIZE:
                    result = finalize_wiki(session, row.id)
                else:
                    result = process_wiki_ingest(session, row.id, chat_fn=chat_fn)
                if (result or {}).get("status") == "done":
                    done += 1
                elif (result or {}).get("status") == "failed":
                    failed += 1
            except Exception:  # noqa: BLE001
                failed += 1
        session.commit()
    return {"recovered": done, "failed": failed}


def clear_wiki_for_knowledge(session: Session, kb_id: str, knowledge_id: str) -> None:
    """删文档时清掉它的 summary 页，并从 source_refs 摘掉该文档。"""
    summary_slug = f"summary/{slugify(knowledge_id) or knowledge_id}"
    pages = (
        session.query(RagbaseWikiPage)
        .filter_by(knowledge_base_id=kb_id)
        .filter(RagbaseWikiPage.deleted_at.is_(None))
        .all()
    )
    now = _utcnow()
    for page in pages:
        if page.slug == summary_slug or page.slug == f"summary/{knowledge_id}":
            page.deleted_at = now
            page.updated_at = now
            continue
        refs = list(page.source_refs or [])
        new_refs = [r for r in refs if not str(r).startswith(knowledge_id)]
        if len(new_refs) != len(refs):
            page.source_refs = new_refs
            page.updated_at = now
    session.query(RagbaseWikiPendingOp).filter_by(
        knowledge_base_id=kb_id, knowledge_id=knowledge_id
    ).delete(synchronize_session=False)
    session.flush()


def clear_wiki_for_knowledge_base(session: Session, kb_id: str) -> None:
    """删知识库时清掉该库全部 wiki 数据。"""
    now = _utcnow()
    session.query(RagbaseWikiPage).filter_by(knowledge_base_id=kb_id).update(
        {"deleted_at": now, "updated_at": now}, synchronize_session=False
    )
    session.query(RagbaseWikiFolder).filter_by(knowledge_base_id=kb_id).update(
        {"deleted_at": now, "updated_at": now}, synchronize_session=False
    )
    session.query(RagbaseWikiIssue).filter_by(knowledge_base_id=kb_id).update(
        {"deleted_at": now, "updated_at": now}, synchronize_session=False
    )
    session.query(RagbaseWikiPageRevision).filter_by(knowledge_base_id=kb_id).delete(
        synchronize_session=False
    )
    session.query(RagbaseWikiPendingOp).filter_by(knowledge_base_id=kb_id).delete(
        synchronize_session=False
    )
    session.flush()
