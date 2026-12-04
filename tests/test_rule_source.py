# -*- coding: utf-8 -*-
"""规则来源三入口：归一与展示文案。"""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def rule_source():
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from duty_engine import rule_source as rs

    return rs


def test_canonicalize_three_buckets(rule_source):
    rs = rule_source
    assert rs.canonicalize_rule_source("manual") == "manual"
    assert rs.canonicalize_rule_source("knowledge_base") == "knowledge_extract"
    assert rs.canonicalize_rule_source("power_list") == "knowledge_extract"
    assert rs.canonicalize_rule_source("feedback_flywheel") == "feedback"
    assert rs.rule_source_label("power_list") == "知识库/清单抽取"
    assert rs.rule_source_label("feedback_flywheel") == "联审反馈提炼"
    assert "待审台" in rs.rule_source_hint("knowledge_base")
    assert "不自动生效" in rs.rule_source_hint("feedback")


def test_resolve_prefers_provenance_over_default_manual(rule_source):
    rs = rule_source
    got = rs.resolve_rule_source(
        source="manual",
        definition={"provenance": {"entry": "knowledge_base"}},
    )
    assert got == "knowledge_extract"


def test_accept_writes_source_on_rule(tmp_path, monkeypatch):
    db = tmp_path / "src.db"
    monkeypatch.setenv("DUTY_DB_URL", f"sqlite:///{db.as_posix()}")
    monkeypatch.setenv("DUTY_LLM_ENABLED", "0")
    import importlib
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    sys.path.insert(0, str(ROOT))
    for mod in ("apps.api.main", "apps.api.duty_routes"):
        if mod in sys.modules:
            del sys.modules[mod]
    import apps.api.main as main_mod

    importlib.reload(main_mod)
    from fastapi.testclient import TestClient

    client = TestClient(main_mod.app)
    h = {"Authorization": "Bearer admin"}
    assert client.post(
        "/api/scenes", json={"code": "src-sc", "name": "来源场景"}, headers=h
    ).status_code == 200
    root = client.post(
        "/api/scenes/src-sc/org-nodes",
        json={"code": "root", "name": "根", "level_type": "root"},
        headers=h,
    ).json()
    dept = client.post(
        "/api/scenes/src-sc/org-nodes",
        json={
            "code": "staff",
            "name": "参谋部",
            "level_type": "department",
            "parent_id": root["id"],
        },
        headers=h,
    ).json()

    # 人工直接新建正式规则
    created = client.post(
        "/api/scenes/src-sc/rules",
        json={
            "name": "空话盯梢",
            "check_type": "vague",
            "owner_dept_id": dept["id"],
            "scope_level": "department",
            "scope_dept_ids": [dept["id"]],
            "definition": {
                "intent": "盯空话",
                "decide": "出现有关/相关且无主责则命中",
                "look_for": ["有关"],
            },
            "enabled": True,
        },
        headers=h,
    )
    assert created.status_code == 200, created.text
    rule = created.json()
    assert rule["source"] == "manual"
    assert rule["source_label"] == "人工"
    assert "直接生效" in rule["source_hint"]

    # 待审草稿接受后继承来源
    from common.models import make_session_factory
    from duty_engine.rule_propose import create_suggestion, decide_suggestion

    sf = make_session_factory(f"sqlite:///{db.as_posix()}")
    with sf() as session:
        from common.models import OrgScene

        scene = session.query(OrgScene).filter_by(code="src-sc").one()
        sug = create_suggestion(
            session,
            scene_id=scene.id,
            source="feedback_flywheel",
            check_type="vague",
            proposed_scope_level="department",
            proposed_scope_dept_ids=[dept["id"]],
            proposed_scope_all_in_level=False,
            definition={
                "intent": "反馈提炼空话",
                "decide": "命中空话",
                "look_for": ["有关"],
                "pass_example": "参谋部主办",
                "fail_example": "做好有关工作",
                "evidence_need": "引用原文",
            },
            source_refs=[{"ref": "finding:1", "quote": "做好有关工作"}],
            support_stats={"display_name": "反馈空话规则"},
            proposed_owner_dept_id=dept["id"],
            proposed_rule_key="反馈空话规则",
        )
        session.flush()
        decide_suggestion(session, sug.id, action="accept", actor="admin")
        session.commit()
        accepted_id = sug.accepted_rule_id

    listed = client.get("/api/scenes/src-sc/rules", headers=h).json()
    accepted = next(r for r in listed if r["id"] == accepted_id)
    assert accepted["source"] == "feedback"
    assert accepted["source_label"] == "联审反馈提炼"
    assert "不自动生效" in accepted["source_hint"]
