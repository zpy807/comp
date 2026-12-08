"""对照 Merge resolveParentChunks：图像孙块扩父 + 作用域 image_info。"""

from __future__ import annotations

import json
from pathlib import Path

from ragbase.chat_pipeline.into_chat import get_enriched_passage_for_chat
from ragbase.chat_pipeline.merge import resolve_parent_chunks
from ragbase.services.util import new_id
from ragbase.store.db import RagbaseChunk, RagbaseKnowledge, RagbaseKnowledgeBase, make_ragbase_session_factory


def test_resolve_image_grandchild_expands_parent_text(tmp_path: Path):
    SessionLocal = make_ragbase_session_factory(
        f"sqlite:///{(tmp_path / 'img.db').as_posix()}"
    )
    with SessionLocal() as session:
        kb_id = new_id()
        kid = new_id()
        parent_text_id = new_id()
        text_id = new_id()
        image_id = new_id()
        session.add(RagbaseKnowledgeBase(id=kb_id, name="kb", type="document", tenant_id=1))
        session.add(
            RagbaseKnowledge(
                id=kid,
                knowledge_base_id=kb_id,
                title="doc",
                file_name="a.md",
                source="local",
                channel="web",
                tenant_id=1,
            )
        )
        session.add(
            RagbaseChunk(
                id=parent_text_id,
                knowledge_id=kid,
                knowledge_base_id=kb_id,
                content="整章上下文\n\n![图](https://cdn/p.png)\n\n更多说明",
                chunk_index=0,
                chunk_type="parent_text",
                tenant_id=1,
            )
        )
        session.add(
            RagbaseChunk(
                id=text_id,
                knowledge_id=kid,
                knowledge_base_id=kb_id,
                content="![图](https://cdn/p.png)",
                chunk_index=1,
                chunk_type="text",
                parent_chunk_id=parent_text_id,
                tenant_id=1,
            )
        )
        session.add(
            RagbaseChunk(
                id=image_id,
                knowledge_id=kid,
                knowledge_base_id=kb_id,
                content="OCR-PANEL-88",
                chunk_index=2,
                chunk_type="image_ocr",
                parent_chunk_id=text_id,
                tenant_id=1,
                metadata_json={
                    "url": "https://cdn/p.png",
                    "image_info": json.dumps(
                        [
                            {
                                "url": "https://cdn/p.png",
                                "ocr_text": "OCR-PANEL-88",
                                "caption": "面板",
                            }
                        ],
                        ensure_ascii=False,
                    ),
                },
            )
        )
        session.commit()

        hits = [
            {
                "id": image_id,
                "content": "OCR-PANEL-88",
                "chunk_type": "image_ocr",
                "parent_chunk_id": text_id,
                "knowledge_id": kid,
                "image_info": json.dumps(
                    [{"url": "https://cdn/p.png", "ocr_text": "OCR-PANEL-88"}],
                    ensure_ascii=False,
                ),
                "score": 0.9,
            }
        ]
        out = resolve_parent_chunks(session, hits)
        assert len(out) == 1
        body = out[0]["content"]
        assert "整章上下文" in body
        assert "https://cdn/p.png" in body
        assert "OCR-PANEL-88" in body
        assert out[0].get("content_rewritten") is True
        # OCR 正文已并入 content 后，image_info 对应 ocr_text 应清空，避免 IntoChat 重复
        info = json.loads(out[0].get("image_info") or "[]")
        assert info
        assert info[0].get("ocr_text") in ("", None)


def test_resolve_text_child_scopes_image_info(tmp_path: Path):
    SessionLocal = make_ragbase_session_factory(
        f"sqlite:///{(tmp_path / 'img2.db').as_posix()}"
    )
    with SessionLocal() as session:
        kb_id = new_id()
        kid = new_id()
        parent_id = new_id()
        text_id = new_id()
        img_child = new_id()
        session.add(RagbaseKnowledgeBase(id=kb_id, name="kb", type="document", tenant_id=1))
        session.add(
            RagbaseKnowledge(
                id=kid,
                knowledge_base_id=kb_id,
                title="doc",
                file_name="a.md",
                source="local",
                channel="web",
                tenant_id=1,
            )
        )
        session.add(
            RagbaseChunk(
                id=parent_id,
                knowledge_id=kid,
                knowledge_base_id=kb_id,
                content="父块 ![a](https://a.png) ![b](https://b.png)",
                chunk_type="parent_text",
                chunk_index=0,
                tenant_id=1,
            )
        )
        session.add(
            RagbaseChunk(
                id=text_id,
                knowledge_id=kid,
                knowledge_base_id=kb_id,
                content="子块命中 ![a](https://a.png)",
                chunk_type="text",
                parent_chunk_id=parent_id,
                chunk_index=1,
                tenant_id=1,
            )
        )
        session.add(
            RagbaseChunk(
                id=img_child,
                knowledge_id=kid,
                knowledge_base_id=kb_id,
                content="A-OCR",
                chunk_type="image_ocr",
                parent_chunk_id=text_id,
                chunk_index=2,
                tenant_id=1,
                metadata_json={
                    "image_info": json.dumps(
                        [{"url": "https://a.png", "ocr_text": "A-OCR"}],
                        ensure_ascii=False,
                    )
                },
            )
        )
        session.commit()
        hits = [
            {
                "id": text_id,
                "content": "子块命中 ![a](https://a.png)",
                "chunk_type": "text",
                "parent_chunk_id": parent_id,
                "knowledge_id": kid,
                "score": 0.8,
            }
        ]
        out = resolve_parent_chunks(session, hits)[0]
        assert "父块" in out["content"]
        # 父块里 b.png 应被 prune 掉（不在作用域 image_info）
        assert "https://b.png" not in out["content"]
        assert "https://a.png" in out["content"]


def test_into_chat_passage_enriches_matched_image():
    passage = get_enriched_passage_for_chat(
        {
            "content": "见图 ![x](https://x.png)",
            "image_info": json.dumps(
                [{"url": "https://x.png", "caption": "示意图"}], ensure_ascii=False
            ),
            "chunk_type": "text",
        }
    )
    assert "示意图" in passage
    assert "Image caption" in passage
