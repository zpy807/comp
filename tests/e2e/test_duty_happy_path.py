"""
职责审核全流程端到端（API 级）。

覆盖：建树 → 配规则 → 造材料/条目 → 联审 → 人审 → 定稿 → 报告校验。
"""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db = tmp_path / "e2e.db"
    monkeypatch.setenv("DUTY_DB_URL", f"sqlite:///{db.as_posix()}")
    monkeypatch.setenv("DUTY_LLM_ENABLED", "0")
    # 报告目录走临时目录：通过 DUTY 数据目录环境若存在则用；否则依赖应用默认
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setenv("DUTY_DATA_DIR", str(data))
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

    return TestClient(main_mod.app), tmp_path


def test_duty_happy_path_create_org_upload_review_finalize_report(client):
    client, tmp_path = client
    headers = {"Authorization": "Bearer admin"}

    r = client.post(
        "/api/scenes",
        json={"code": "e2e-army", "name": "E2E军区", "framework_mounted": False},
        headers=headers,
    )
    assert r.status_code == 200, r.text

    root = client.post(
        "/api/scenes/e2e-army/org-nodes",
        json={"code": "root", "name": "E2E军区", "level_type": "root"},
        headers=headers,
    ).json()
    a = client.post(
        "/api/scenes/e2e-army/org-nodes",
        json={
            "code": "staff",
            "name": "参谋部",
            "level_type": "department",
            "parent_id": root["id"],
        },
        headers=headers,
    ).json()
    b = client.post(
        "/api/scenes/e2e-army/org-nodes",
        json={
            "code": "train",
            "name": "训练局",
            "level_type": "department",
            "parent_id": root["id"],
        },
        headers=headers,
    ).json()

    rule = client.post(
        "/api/scenes/e2e-army/rules",
        json={
            "rule_key": "overlap.star",
            "check_type": "overlap",
            "scope_level": "*",
            "enabled": True,
            "owner_dept_id": a["id"],
            "definition": {},
        },
        headers=headers,
    )
    assert rule.status_code == 200, rule.text

    # 用服务层写入带出处的材料（避免解析器依赖），再走联审 API
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from common.models import DutyItem, Material, make_session_factory
    import os

    SessionLocal = make_session_factory(os.environ["DUTY_DB_URL"])
    with SessionLocal() as session:
        from common.models import OrgScene

        scene = session.query(OrgScene).filter_by(code="e2e-army").one()
        ma = Material(
            scene_id=scene.id,
            org_node_id=a["id"],
            org_path=a["path"],
            level_type="department",
            filename="a.docx",
            storage_path="a",
            status="parsed",
            department_name="参谋部",
        )
        mb = Material(
            scene_id=scene.id,
            org_node_id=b["id"],
            org_path=b["path"],
            level_type="department",
            filename="b.docx",
            storage_path="b",
            status="parsed",
            department_name="训练局",
        )
        session.add_all([ma, mb])
        session.flush()
        matter = "年度军事训练计划统筹拟制"
        session.add_all(
            [
                DutyItem(
                    scene_id=scene.id,
                    material_id=ma.id,
                    org_node_id=a["id"],
                    department_name="参谋部",
                    matter_title=matter,
                    duty_text="参谋部主办该计划",
                    role="主办",
                    source_ref="a.docx#1",
                ),
                DutyItem(
                    scene_id=scene.id,
                    material_id=mb.id,
                    org_node_id=b["id"],
                    department_name="训练局",
                    matter_title=matter,
                    duty_text="训练局主办该计划",
                    role="主办",
                    source_ref="b.docx#1",
                ),
            ]
        )
        session.commit()
        mid_a, mid_b = ma.id, mb.id

    # 未选手动归属时，按文件名自动建/归部门，仍应入库
    auto = client.post(
        "/api/materials",
        data={"scene_code": "e2e-army"},
        files={"file": ("x.csv", b"a,b\n1,2\n", "text/csv")},
        headers=headers,
    )
    assert auto.status_code == 200, auto.text
    assert auto.json().get("org_node_id")

    created = client.post(
        "/api/reviews",
        json={"scene_code": "e2e-army", "name": "E2E联审", "material_ids": [mid_a, mid_b]},
        headers=headers,
    )
    assert created.status_code == 200, created.text
    review_id = created.json()["id"]

    ran = client.post(f"/api/reviews/{review_id}/run", headers=headers)
    assert ran.status_code == 200, ran.text
    assert ran.json()["finding_count"] >= 1

    findings = client.get(f"/api/reviews/{review_id}/findings", headers=headers).json()
    # 强制人审未完成不能定稿
    blocked = client.post(f"/api/reviews/{review_id}/finalize", headers=headers)
    assert blocked.status_code == 400

    for f in findings:
        d = client.post(
            f"/api/findings/{f['id']}/decision",
            json={"status": "accepted", "note": "确认"},
            headers=headers,
        )
        assert d.status_code == 200, d.text

    fin = client.post(f"/api/reviews/{review_id}/finalize", headers=headers)
    assert fin.status_code == 200, fin.text
    assert fin.json()["status"] == "finalized"
    assert fin.json()["manifest_sha256"]

    rep = client.get(f"/api/reviews/{review_id}/report", headers=headers)
    assert rep.status_code == 200, rep.text
    body = rep.json()
    assert body["verified"] is True
    assert "仅内部审核使用" in body["markdown"]

    ver = client.post(f"/api/reviews/{review_id}/report:verify", headers=headers)
    assert ver.status_code == 200
    assert ver.json()["ok"] is True


def test_duty_happy_path_two_scenes_isolated(client):
    client, _ = client
    headers = {"Authorization": "Bearer admin"}
    client.post(
        "/api/scenes",
        json={"code": "s-a", "name": "A", "framework_mounted": False},
        headers=headers,
    )
    client.post(
        "/api/scenes",
        json={"code": "s-b", "name": "B", "framework_mounted": False},
        headers=headers,
    )
    client.post(
        "/api/scenes/s-a/org-nodes",
        json={"code": "r", "name": "A根", "level_type": "root"},
        headers=headers,
    )
    client.post(
        "/api/scenes/s-b/org-nodes",
        json={"code": "r", "name": "B根", "level_type": "root"},
        headers=headers,
    )
    ta = client.get("/api/scenes/s-a/org-tree", headers=headers).json()
    tb = client.get("/api/scenes/s-b/org-tree", headers=headers).json()
    assert ta[0]["name"] == "A根"
    assert tb[0]["name"] == "B根"


def test_duty_happy_path_suggest_flywheel_topics(client):
    """P7～P9：挖规则拒/收 → 联审驳回 → 飞轮建议不确认不变 → 确认后收回 → 主题缺口。"""
    client, _ = client
    headers = {"Authorization": "Bearer admin"}
    scene = "e2e-enh"
    assert (
        client.post(
            "/api/scenes",
            json={"code": scene, "name": "增强联调", "framework_mounted": False},
            headers=headers,
        ).status_code
        == 200
    )
    root = client.post(
        f"/api/scenes/{scene}/org-nodes",
        json={"code": "root", "name": "根", "level_type": "root"},
        headers=headers,
    ).json()
    a = client.post(
        f"/api/scenes/{scene}/org-nodes",
        json={
            "code": "staff",
            "name": "参谋部",
            "level_type": "department",
            "parent_id": root["id"],
        },
        headers=headers,
    ).json()
    b = client.post(
        f"/api/scenes/{scene}/org-nodes",
        json={
            "code": "log",
            "name": "后勤",
            "level_type": "department",
            "parent_id": root["id"],
        },
        headers=headers,
    ).json()

    # P7：无出处失败闸门；有出处先拒再收
    bad = client.post(
        f"/api/scenes/{scene}/rule-suggestions:propose",
        json={"matters": ["营区消防设施维护与演练组织"], "source_refs": []},
        headers=headers,
    )
    assert bad.status_code == 200, bad.text
    assert bad.json()["suggestions"][0]["status"] == "failed_gate"

    rej = client.post(
        f"/api/scenes/{scene}/rule-suggestions:propose",
        json={
            "matters": ["不该上线的事项"],
            "source_refs": [{"ref": "kb:reject"}],
            "scope_level": "*",
            "owner_dept_id": a["id"],
        },
        headers=headers,
    )
    assert rej.status_code == 200
    rid = rej.json()["suggestions"][0]["id"]
    assert (
        client.post(
            f"/api/rule-suggestions/{rid}/decide",
            json={"action": "reject", "note": "范围不对"},
            headers=headers,
        ).status_code
        == 200
    )

    acc = client.post(
        f"/api/scenes/{scene}/rule-suggestions:propose",
        json={
            "matters": ["营区消防设施维护与演练组织"],
            "source_refs": [{"ref": "kb:fire", "excerpt": "应组织消防演练"}],
            "scope_level": "*",
            "owner_dept_id": a["id"],
        },
        headers=headers,
    )
    assert acc.status_code == 200, acc.text
    sid = acc.json()["suggestions"][0]["id"]
    assert (
        client.post(
            f"/api/rule-suggestions/{sid}/decide",
            json={"action": "accept"},
            headers=headers,
        ).status_code
        == 200
    )
    rules = client.get(f"/api/scenes/{scene}/rules", headers=headers).json()
    cov = [r for r in rules if r.get("check_type") == "coverage" and r.get("enabled")]
    assert cov

    # P9：主题缺口 → 有覆盖规则后不应再是缺口
    topic = client.post(
        f"/api/scenes/{scene}/work-topics",
        json={"title": "营区消防设施维护与演练组织"},
        headers=headers,
    )
    assert topic.status_code == 200, topic.text
    assert topic.json()["status"] == "covered"
    gaps = client.get(
        f"/api/scenes/{scene}/work-topics",
        params={"gaps_only": True},
        headers=headers,
    ).json()
    assert not any(g["title"].startswith("营区消防") for g in gaps)

    # 造不含消防事项的材料，联审应出覆盖遗漏
    import os
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from common.models import DutyItem, Material, OrgScene, ReviewRule, make_session_factory

    SessionLocal = make_session_factory(os.environ["DUTY_DB_URL"])
    with SessionLocal() as session:
        sc = session.query(OrgScene).filter_by(code=scene).one()
        ma = Material(
            scene_id=sc.id,
            org_node_id=a["id"],
            org_path=a["path"],
            level_type="department",
            filename="a.docx",
            storage_path="a",
            status="parsed",
            department_name="参谋部",
        )
        mb = Material(
            scene_id=sc.id,
            org_node_id=b["id"],
            org_path=b["path"],
            level_type="department",
            filename="b.docx",
            storage_path="b",
            status="parsed",
            department_name="后勤",
        )
        session.add_all([ma, mb])
        session.flush()
        session.add_all(
            [
                DutyItem(
                    scene_id=sc.id,
                    material_id=ma.id,
                    org_node_id=a["id"],
                    department_name="参谋部",
                    matter_title="战备值班",
                    duty_text="战备",
                    role="主办",
                    source_ref="a#1",
                ),
                DutyItem(
                    scene_id=sc.id,
                    material_id=mb.id,
                    org_node_id=b["id"],
                    department_name="后勤",
                    matter_title="被装保障",
                    duty_text="被装",
                    role="主办",
                    source_ref="b#1",
                ),
            ]
        )
        session.commit()
        mid_a, mid_b = ma.id, mb.id
        rule_before = (
            session.query(ReviewRule)
            .filter_by(scene_id=sc.id, check_type="coverage", enabled=True)
            .one()
        )
        matters_before = list((rule_before.definition or {}).get("coverage_matters") or [])
        rule_id = rule_before.id

    created = client.post(
        "/api/reviews",
        json={"scene_code": scene, "name": "增强联审", "material_ids": [mid_a, mid_b]},
        headers=headers,
    )
    assert created.status_code == 200, created.text
    review_id = created.json()["id"]
    ran = client.post(f"/api/reviews/{review_id}/run", headers=headers)
    assert ran.status_code == 200, ran.text
    findings = client.get(f"/api/reviews/{review_id}/findings", headers=headers).json()
    cov_findings = [f for f in findings if f.get("source_kind") == "coverage_rule"]
    assert cov_findings

    # 驳回带理由 → 记入经验
    for f in cov_findings:
        d = client.post(
            f"/api/findings/{f['id']}/decision",
            json={"status": "rejected", "note": "本单位不适用"},
            headers=headers,
        )
        assert d.status_code == 200, d.text

    fb = client.get(f"/api/scenes/{scene}/feedback-events", headers=headers)
    assert fb.status_code == 200
    assert len(fb.json()) >= 1

    # P8：promote 只出建议，正式规则不变
    promo = client.post(
        f"/api/scenes/{scene}/feedback:promote",
        json={"min_count": 1},
        headers=headers,
    )
    assert promo.status_code == 200, promo.text
    assert promo.json()["count"] >= 1
    assert promo.json()["suggestion_ids"]
    sug_id = promo.json()["suggestion_ids"][0]

    with SessionLocal() as session:
        still = session.get(ReviewRule, rule_id)
        assert still.enabled
        assert list((still.definition or {}).get("coverage_matters") or []) == matters_before

    # 不确认再开一次审，覆盖规则仍生效
    created2 = client.post(
        "/api/reviews",
        json={"scene_code": scene, "name": "再审", "material_ids": [mid_a, mid_b]},
        headers=headers,
    )
    assert created2.status_code == 200
    ran2 = client.post(f"/api/reviews/{created2.json()['id']}/run", headers=headers)
    assert ran2.status_code == 200
    findings2 = client.get(
        f"/api/reviews/{created2.json()['id']}/findings", headers=headers
    ).json()
    assert any(f.get("source_kind") == "coverage_rule" for f in findings2)

    # 确认飞轮建议 → 收回覆盖事项后规则停用
    decide = client.post(
        f"/api/rule-suggestions/{sug_id}/decide",
        json={"action": "accept", "note": "收回不适用项"},
        headers=headers,
    )
    assert decide.status_code == 200, decide.text
    with SessionLocal() as session:
        after = session.get(ReviewRule, rule_id)
        assert after is None or not after.enabled

    # 停用经验接口可用（另建一条再 disable）
    created3 = client.post(
        "/api/reviews",
        json={"scene_code": scene, "name": "经验停用", "material_ids": [mid_a, mid_b]},
        headers=headers,
    )
    # 规则已停用，本审可能没有覆盖 finding；接口仍应可列 feedback
    assert created3.status_code == 200
    events = client.get(f"/api/scenes/{scene}/feedback-events", headers=headers).json()
    if events:
        dis = client.post(
            f"/api/feedback-events/{events[0]['id']}/disable",
            headers=headers,
        )
        assert dis.status_code == 200
        assert dis.json()["promotion_status"] == "disabled"
