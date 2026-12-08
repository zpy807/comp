# -*- coding: utf-8 -*-
"""分块包与入库/预览接口对齐测试。"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from ragbase.api.knowledge_mgmt_routes import mount_knowledge_mgmt
from ragbase.api.v1_routes import mount_ragbase_v1
from ragbase.chunker import (
    DEFAULT_CHUNK_OVERLAP,
    DEFAULT_CHUNK_SIZE,
    CharsForTokenLimit,
    DeriveParentChildConfigs,
    NormalizeSplitterConfig,
    ProfileDocument,
    SelectStrategy,
    Split,
    SplitParentChild,
    SplitWithDiagnostics,
    SplitterConfig,
    StrategyAuto,
    StrategyLegacy,
    TierHeading,
    TierLegacy,
    build_splitter_config_from_chunking,
    ensure_defaults,
)
from ragbase.store.db import RagbaseChunk, make_ragbase_session_factory


def _heading_doc() -> str:
    parts = [
        "# 第一章 概述",
        "",
        "这是第一章的介绍段落，说明系统背景与目标。",
        "",
        "## 1.1 背景",
        "",
        "背景内容足够长，用来保证标题策略能切出多段。" * 3,
        "",
        "## 1.2 目标",
        "",
        "目标内容也写长一点，避免整篇挤成一块。" * 3,
        "",
        "# 第二章 设计",
        "",
        "第二章正文，包含更多说明文字以确保文档足够大。" * 4,
        "",
        "## 2.1 架构",
        "",
        "架构小节内容。" * 5,
        "",
        "# 第三章 实现",
        "",
        "第三章内容。" * 6,
    ]
    return "\n".join(parts)


def test_defaults_and_normalize():
    cfg = NormalizeSplitterConfig(SplitterConfig())
    assert cfg.chunk_size == DEFAULT_CHUNK_SIZE == 512
    assert cfg.chunk_overlap == DEFAULT_CHUNK_OVERLAP == 80
    assert cfg.separators == ["\n\n", "\n", "。"]

    # 显式 chunk_size + overlap=0 要保留 0
    cfg2 = NormalizeSplitterConfig(SplitterConfig(chunk_size=256, chunk_overlap=0))
    assert cfg2.chunk_size == 256
    assert cfg2.chunk_overlap == 0

    built = build_splitter_config_from_chunking(
        {"chunk_size": 400, "strategy": "auto", "languages": ["zh"]}
    )
    assert built.chunk_size == 400
    assert built.strategy == "auto"
    assert built.languages == ["zh"]


def test_auto_heading_path():
    text = _heading_doc()
    profile = ProfileDocument(text)
    chain = SelectStrategy(profile)
    assert TierHeading in chain
    assert chain[-1] == TierLegacy

    chunks, diag = SplitWithDiagnostics(
        text, SplitterConfig(chunk_size=200, chunk_overlap=20, strategy=StrategyAuto)
    )
    assert chunks
    assert diag.selected_tier == TierHeading
    assert any(c.context_header for c in chunks)
    # 面包屑另存在 ContextHeader；EmbeddingContent 会拼在正文前，正文仍是原文切片
    for c in chunks:
        if c.context_header:
            emb = c.EmbeddingContent()
            assert emb.startswith(c.context_header)
            assert c.end - c.start == len(c.content)


def test_legacy_fallback():
    text = "plain paragraph without structure. " * 40
    chunks, diag = SplitWithDiagnostics(
        text, SplitterConfig(chunk_size=120, chunk_overlap=20, strategy=StrategyLegacy)
    )
    assert chunks
    assert diag.selected_tier == TierLegacy
    assert diag.tier_chain == [TierLegacy]


def test_parent_child():
    text = _heading_doc() + "\n\n" + ("补充说明段落。" * 80)
    base = NormalizeSplitterConfig(
        SplitterConfig(chunk_size=512, chunk_overlap=80, strategy="heading")
    )
    parent_cfg, child_cfg = DeriveParentChildConfigs(base, 800, 200)
    assert parent_cfg.chunk_size == 800
    assert child_cfg.chunk_size == 200
    assert child_cfg.chunk_overlap == 200 // 5
    assert parent_cfg.strategy == "heading"
    assert child_cfg.strategy == "heading"

    result = SplitParentChild(text, parent_cfg, child_cfg)
    assert result.children
    # 多数情况下会有父块；若某父块只产出相同子块则跳过冗余父块
    for child in result.children:
        if child.parent_index >= 0:
            assert child.parent_index < len(result.parents)


def test_token_limit_clamp():
    cfg = ensure_defaults(
        SplitterConfig(chunk_size=5000, chunk_overlap=100, token_limit=100, languages=["en"])
    )
    budget = CharsForTokenLimit(100, "en")
    assert budget == int(100 * 4.0 * 0.9)
    assert cfg.chunk_size == budget
    assert cfg.chunk_overlap <= cfg.chunk_size // 2

    text = ("word " * 2000).strip()
    chunks = Split(text, cfg)
    assert chunks
    for c in chunks:
        # 正文本身受预算约束（ContextHeader 另计）
        assert len(c.content) <= budget + 50  # 略留余量给边界


def _app(tmp_path: Path):
    from ragbase.services.quota import reset_tenant_quota

    reset_tenant_quota()
    SessionLocal = make_ragbase_session_factory(
        f"sqlite:///{(tmp_path / 'chunker.db').as_posix()}"
    )
    app = FastAPI()
    mount_ragbase_v1(app, SessionLocal, tmp_path)
    mount_knowledge_mgmt(app, SessionLocal, tmp_path)
    return app, SessionLocal


def test_preview_http(tmp_path: Path):
    app, _ = _app(tmp_path)
    c = TestClient(app)
    resp = c.post(
        "/api/v1/chunker/preview",
        json={
            "text": _heading_doc(),
            "chunking_config": {
                "chunk_size": 200,
                "chunk_overlap": 20,
                "strategy": "auto",
                "languages": ["zh"],
            },
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["selected_tier"] in ("heading", "heuristic", "legacy")
    assert data["tier_chain"]
    assert data["chunks"]
    assert "stats" in data
    assert data["stats"]["count"] >= 1

    empty = c.post("/api/v1/chunker/preview", json={"text": "  ", "chunking_config": {}})
    assert empty.status_code == 400

    huge = c.post(
        "/api/v1/chunker/preview",
        json={"text": "x" * (64 * 1024 + 1), "chunking_config": {}},
    )
    assert huge.status_code == 413


def test_process_knowledge_parent_child(tmp_path: Path):
    app, SessionLocal = _app(tmp_path)
    c = TestClient(app)

    created = c.post(
        "/api/v1/knowledge-bases",
        json={"name": "pc-kb", "type": "document"},
    )
    assert created.status_code == 200
    kb_id = created.json()["data"]["id"]

    upd = c.put(
        f"/api/v1/knowledge-bases/{kb_id}",
        json={
            "chunking_config": {
                "chunk_size": 256,
                "chunk_overlap": 40,
                "strategy": "heading",
                "enable_parent_child": True,
                "parent_chunk_size": 600,
                "child_chunk_size": 180,
            }
        },
    )
    assert upd.status_code == 200

    content = _heading_doc() + "\n\n" + ("细节说明。" * 100)
    up = c.post(
        f"/api/v1/knowledge-bases/{kb_id}/knowledge/file",
        files={"file": ("doc.md", content.encode("utf-8"), "text/markdown")},
    )
    assert up.status_code == 200, up.text
    kid = up.json()["data"]["id"]
    assert up.json()["data"]["parse_status"] == "completed"

    with SessionLocal() as session:
        rows = (
            session.query(RagbaseChunk)
            .filter_by(knowledge_id=kid)
            .filter(RagbaseChunk.deleted_at.is_(None))
            .all()
        )
        parents = [r for r in rows if r.chunk_type == "parent_text"]
        children = [r for r in rows if r.chunk_type == "text"]
        assert children, "至少要有可检索的子块"
        # 父块不进向量
        for p in parents:
            assert not (p.embedding or [])
        # 子块有 embedding；有父时挂 parent_chunk_id
        for ch in children:
            assert ch.embedding
            if ch.parent_chunk_id:
                assert any(p.id == ch.parent_chunk_id for p in parents)
            # context_header 列已落库（可能为空字符串）
            assert hasattr(ch, "context_header")
