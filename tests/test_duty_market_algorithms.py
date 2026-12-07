"""市场调研可吸收算法：硬规则真空、近义归一、冲突分型、字段溯源。"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages"))

from duty_engine.cluster import cluster_items
from duty_engine.graph import DutyGraphEngine
from duty_engine.provenance import enrich_evidence, parse_source_ref
from duty_engine.rules import StructuralRuleEngine
from duty_engine.semantic import SemanticChannel
from duty_engine.synonyms import near_duplicate, normalize_matter


def _item(**kwargs):
    defaults = {
        "id": kwargs.get("id", 1),
        "department_name": "参谋部",
        "office_name": "作战处",
        "matter_title": "事项",
        "duty_text": "负责某项工作。",
        "role": "主办",
        "source_ref": "all-duties.csv#row=2",
    }
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


def test_raci_vacuum_multi_dept_no_lead():
    """对标 Squillify/Agensi：同一事项多家写入但 0 主责 → 真空。"""
    items = [
        _item(id=1, department_name="A部", matter_title="应急电源保障", role="不明"),
        _item(id=2, department_name="B部", matter_title="应急电源保障", role="未明确"),
    ]
    findings = StructuralRuleEngine().run(items, enable_cluster=False)
    vacuum = [f for f in findings if f.category == "hard_to_assign" and f.conflict_type == "真空"]
    assert vacuum, findings
    assert set(vacuum[0].departments) == {"A部", "B部"}
    assert vacuum[0].evidence[0].get("source_display")


def test_catchall_other_tasks_not_vacuum():
    """交办其他任务类套话：即使两家都写不明，也不报真空难定责。"""
    items = [
        _item(
            id=1,
            department_name="甲局",
            matter_title="承担县委、县政府交办的其他任务",
            duty_text="承担县委、县政府交办的其他任务。",
            role="不明",
        ),
        _item(
            id=2,
            department_name="丙局",
            matter_title="承担县委、县政府交办的其他任务",
            duty_text="承担县委、县政府交办的其他任务。",
            role="不明",
        ),
    ]
    findings = StructuralRuleEngine().run(items, enable_cluster=False)
    vacuum = [f for f in findings if f.category == "hard_to_assign"]
    assert vacuum == []


def test_raci_multi_lead_conflict_types():
    """对标 Leena：主责对立 / 一般与例外未写清。"""
    engine = StructuralRuleEngine()
    opposed = [
        _item(id=1, department_name="参谋部", matter_title="年度计划", duty_text="负责统筹拟制并下达。", role="主办"),
        _item(id=2, department_name="训练局", matter_title="年度计划", duty_text="负责统筹拟制并组织下达。", role="主办"),
    ]
    f1 = engine.run(opposed, enable_cluster=False)
    overlap = [f for f in f1 if f.category == "overlap"]
    assert overlap and overlap[0].conflict_type == "主责对立"

    exceptionish = [
        _item(id=3, department_name="A", matter_title="公务用车", duty_text="原则上由本局统一调度。", role="主办"),
        _item(id=4, department_name="B", matter_title="公务用车", duty_text="必须由本处自行保障，不得外借。", role="主办"),
    ]
    f2 = engine.run(exceptionish, enable_cluster=False)
    overlap2 = [f for f in f2 if f.category == "overlap"]
    assert overlap2 and overlap2[0].conflict_type == "一般要求与例外未写清"


def test_synonym_near_duplicate_and_cluster():
    """说法不同、实为一事：近义归一应并组。"""
    assert near_duplicate("年度军事训练计划统筹拟制", "军事训练计划统筹拟制")
    assert "训练计划" in normalize_matter("年度军事训练计划统筹拟制")
    items = [
        _item(id=1, department_name="参谋部", matter_title="年度军事训练计划统筹拟制", role="主办"),
        _item(id=2, department_name="训练局", matter_title="军事训练计划统筹拟制", role="主办"),
    ]
    clusters = cluster_items(items, threshold=0.55, enabled=True)
    assert len(clusters) == 1
    hits = SemanticChannel().run(items)
    overlap = [h for h in hits if h.category == "overlap"]
    assert overlap
    assert set(overlap[0].departments) == {"参谋部", "训练局"}


def test_ban_lead_conflict_variants():
    """「不得作为本局主责 / 不得由本局作为主责」应判冲突，不当模糊。"""
    from ingest.docx_parser import _infer_role

    assert _infer_role("「甲事项」不得作为本局主责事项，由相关部门依法实施。") == "不得主责"
    assert _infer_role("「甲事项」不得由本局作为主责实施。") == "不得主责"
    items = [
        _item(
            id=1,
            department_name="农业农村局",
            matter_title="甲事项",
            duty_text="本局主责对「甲事项」实施行政处罚。",
            role="主责",
        ),
        _item(
            id=2,
            department_name="农业农村局",
            matter_title="甲事项",
            duty_text="「甲事项」不得作为本局主责事项，由相关部门依法实施。",
            role="不得主责",
        ),
    ]
    findings = StructuralRuleEngine().run(items, enable_cluster=False)
    assert any(f.category == "conflict" and "甲事项" in f.matter for f in findings)
    assert not any(f.category == "vague" for f in findings)


def test_weak_vague_you_guan_bumen():
    """弱信号：有关部门 / 相关警务应检出模糊。"""
    items = [
        _item(
            id=1,
            department_name="县公安局",
            matter_title="必要时协调有关部门处理相关警务保障事项",
            duty_text="必要时协调有关部门处理相关警务保障事项。",
            role="不明",
        ),
        _item(
            id=2,
            department_name="县公安局",
            matter_title="对某违法行为的处罚",
            duty_text="本局主责对「对某违法行为的处罚」实施行政处罚。",
            role="主责",
        ),
    ]
    findings = StructuralRuleEngine().run(items, enable_cluster=False)
    vague = [f for f in findings if f.category == "vague"]
    assert vague
    assert any("有关部门" in (f.summary or "") or "相关警务" in (f.summary or "") for f in vague)


def test_matter_title_you_guan_not_vague():
    """事项名自带「有关部门」但正文是清晰主责句 → 不报模糊。"""
    items = [
        _item(
            id=1,
            department_name="县人社局",
            matter_title="对阻挠有关部门监督检查的处罚",
            duty_text="本局主责办理「对阻挠有关部门监督检查的处罚」。",
            role="主责",
        )
    ]
    findings = StructuralRuleEngine().run(items, enable_cluster=False)
    assert not any(f.category == "vague" for f in findings)


def test_field_level_provenance_parse():
    """字段级溯源框：文件 + 表/行可解析。"""
    p = parse_source_ref("参谋部-职责清单.docx#table=1&row=3")
    assert p["source_file"].endswith(".docx")
    assert p["locator"]["table"] == "1"
    assert p["locator"]["row"] == 3
    assert "表1" in p["display"] and "第3行" in p["display"]

    ev = enrich_evidence({"source_ref": "all-duties.csv#row=23", "text": "示例原文"})
    assert ev["source_file"] == "all-duties.csv"
    assert ev["source_locator"]["row"] == 23


def test_graph_vacuum_and_multi_lead():
    g = DutyGraphEngine()
    vacuum_items = [
        _item(id=1, department_name="A", matter_title="空白事项", role="不明"),
        _item(id=2, department_name="B", matter_title="空白事项", role="不明"),
    ]
    hits = g.run(vacuum_items)
    assert any(h.strategy == "graph_vacuum" for h in hits)

    multi = [
        _item(id=3, department_name="参谋部", matter_title="同事项", role="主办"),
        _item(id=4, department_name="训练局", matter_title="同事项", role="主办"),
    ]
    hits2 = g.run(multi)
    assert any(h.strategy == "graph_multi_lead" for h in hits2)
