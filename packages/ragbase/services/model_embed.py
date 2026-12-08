"""按知识库绑定的向量模型生成 embedding；远程失败或本地模型回退 bag_embedding。"""

from __future__ import annotations

from sqlalchemy.orm import Session

from ragbase.models.runtime.factory import get_embedder
from ragbase.services.util import bag_embedding
from ragbase.store.db import RagbaseKnowledgeBase, RagbaseModel


def kb_has_real_embedding(session: Session, kb: RagbaseKnowledgeBase | None) -> bool:
    """是否绑了可远程调用的向量模型。本地 / local-embedding / 无 base_url 算假向量。"""
    if kb is None:
        return False
    model_id = (getattr(kb, "embedding_model_id", None) or "local-embedding").strip()
    row = session.get(RagbaseModel, model_id) if model_id else None
    if row is None or row.deleted_at is not None:
        return False
    params = row.parameters or {}
    base_url = str(params.get("base_url") or "").strip()
    if row.source == "local" or row.id == "local-embedding" or not base_url:
        return False
    return True


def embed_text_for_kb(session: Session, kb: RagbaseKnowledgeBase | None, text: str) -> list[float]:
    """优先用 KB 的 embedding_model_id；无远程 base_url 则走 runtime，否则 bag_embedding。"""
    if not text:
        return bag_embedding("")
    model_id = (getattr(kb, "embedding_model_id", None) or "local-embedding").strip()
    row = session.get(RagbaseModel, model_id) if model_id else None
    if row is None or row.deleted_at is not None:
        return bag_embedding(text)
    params = row.parameters or {}
    base_url = str(params.get("base_url") or "").strip()
    if row.source == "local" or row.id == "local-embedding" or not base_url:
        dim = int((params.get("embedding_parameters") or {}).get("dimension") or 64)
        return bag_embedding(text, dim=dim)
    try:
        vecs = get_embedder(row).embed(text)
        if vecs and vecs[0]:
            return list(vecs[0])
    except Exception:
        pass
    return bag_embedding(text)
