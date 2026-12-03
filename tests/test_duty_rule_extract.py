"""文档抽规则：切分 / 挖掘 / 去重 / 入库待审。"""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def session_factory(tmp_path):
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from common.models import make_session_factory

    db = tmp_path / "extract.db"
    return make_session_factory(f"sqlite:///{db.as_posix()}")


def test_structure_aware_split_and_inheritance():
    from duty_engine.rule_extract import (
        classify_deontic,
        mine_clause_candidates,
        split_paragraph_spans,
    )

    text = (
        "第三条 值班人员应当遵守下列规定：\n"
        "（一）接到上级命令后十五分钟内完成兵力集结准备；\n"
        "（二）未经批准不得擅自离开值班岗位；\n"
        "（三）交接时双方核对装备器材清单并签字确认。\n\n"
        "参谋部应当主办年度军事训练计划审核，不得与后勤保障部同时写主责。"
    )
    spans = split_paragraph_spans(text, doc_id=1, chunk_id=1, ordinal=0)
    assert len(spans) >= 4
    # 枚举子项应带上引导句，从而继承「应当」
    enum = [s for s in spans if s.get("kind") == "item"]
    assert enum
    assert any("应当" in (s.get("parent_text") or "") or "应当" in s["text"] for s in enum)
    cands = mine_clause_candidates(spans)
    assert len(cands) >= 3
    assert any(c.get("deontic") == "prohibition" for c in cands)
    assert classify_deontic("不得擅自离开值班岗位") == "prohibition"


def test_pipeline_extracts_pending_suggestions(session_factory):
    from common.platform_models import KbChunk, KbDocument, KnowledgeBase
    from duty_engine.rule_extract import (
        dedupe_candidates,
        extract_atomic_rule_from_span,
        mine_clause_candidates,
        propose_rules_from_knowledge,
        split_paragraph_spans,
    )
    from org.service import OrgService

    text = (
        "参谋部应当主办年度军事训练计划审核，不得与后勤保障部同时写主责。\n\n"
        "各部门应配合做好有关工作，表述不得过于笼统。"
    )
    spans = split_paragraph_spans(text, doc_id=1, chunk_id=1, ordinal=0)
    assert len(spans) >= 2
    cands = mine_clause_candidates(spans)
    assert cands
    rules = [extract_atomic_rule_from_span(s, dept_names=["参谋部", "后勤保障部"]) for s in cands]
    deduped = dedupe_candidates(rules)
    assert deduped
    assert all(r["definition"].get("intent") for r in deduped)
    assert all(r["source_refs"] for r in deduped)
    assert all((r["definition"].get("detectors") or {}).get("deontic") for r in deduped)

    with session_factory() as session:
        org = OrgService(session)
        scene = org.ensure_scene("sx", "抽规则场景")
        root = org.create_node(scene.code, code="root", name="根", level_type="root")
        org.create_node(
            scene.code, code="staff", name="参谋部", level_type="department", parent_id=root.id
        )
        kb = KnowledgeBase(scene_id=scene.id, code="kb1", name="制度库")
        session.add(kb)
        session.flush()
        doc = KbDocument(kb_id=kb.id, title="职责制度", filename="a.txt", status="indexed")
        session.add(doc)
        session.flush()
        session.add(
            KbChunk(kb_id=kb.id, document_id=doc.id, ordinal=0, content=text)
        )
        session.commit()

        sugs = propose_rules_from_knowledge(session, scene_id=scene.id, actor="tester")
        session.commit()
        assert sugs
        pending = [s for s in sugs if s.status == "pending"]
        assert pending
        assert all(s.source == "knowledge_base" for s in pending)
        assert all(getattr(s, "proposed_owner_dept_id", None) for s in pending)
