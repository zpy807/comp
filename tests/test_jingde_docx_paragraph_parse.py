"""旌德段落式职责 Word：拆条角色 + 结构硬规则命中。"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages"))

from duty_engine.rules import StructuralRuleEngine
from ingest.docx_parser import DocxDutyParser, parse_duty_paragraphs

MATERIAL_DIR = ROOT / "docs" / "职责清单_实验数据" / "旌德县_职责审查测试材料"
RULE_PACK = ROOT / "rules" / "v1_structural.yaml"


def _as_items(rows: list[dict]):
    out = []
    for i, row in enumerate(rows, start=1):
        out.append(
            SimpleNamespace(
                id=i,
                department_name=row.get("department_name") or "",
                office_name="",
                matter_title=row.get("matter_title") or "",
                duty_text=row.get("duty_text") or "",
                role=row.get("role") or "不明",
                source_ref=row.get("source_ref") or f"t#{i}",
            )
        )
    return out


def test_parse_paragraph_police_support_not_lead():
    rows = parse_duty_paragraphs(
        [
            "县公安局",
            "一、协同事项",
            "1. 对涉及市场监管领域的「对假冒专利的处罚」案件，由县市场监督管理局主责查处，本局配合提供必要警务保障。",
        ],
        department="县公安局",
        source="x.docx",
    )
    assert len(rows) == 1
    assert rows[0]["matter_title"] == "对假冒专利的处罚"
    assert rows[0]["role"] == "配合"


def test_parse_real_jingde_docx_and_detect():
    path = MATERIAL_DIR / "01_县市场监督管理局_职责清单报送稿.docx"
    if not path.exists():
        return
    rows = DocxDutyParser().parse(path, department_hint="县市场监督管理局")
    assert len(rows) >= 5
    assert any(r["matter_title"] == "对擅自预售商品房的处罚" and r["role"] == "主责" for r in rows)
    housing = MATERIAL_DIR / "02_县住房和城乡建设局_职责清单报送稿.docx"
    h_rows = DocxDutyParser().parse(housing, department_hint="县住房和城乡建设局")
    items = _as_items(rows + h_rows)
    findings = StructuralRuleEngine(RULE_PACK).run(items, enable_cluster=False)
    cats = {f.category for f in findings}
    assert "overlap" in cats
    assert "vague" in cats
    assert "broken_handoff" in cats
    overlap = [f for f in findings if f.category == "overlap"]
    assert any("擅自预售商品房" in f.matter for f in overlap)


def test_agri_conflict_and_hard_to_assign():
    path = MATERIAL_DIR / "04_县农业农村局_职责清单报送稿.docx"
    if not path.exists():
        return
    rows = DocxDutyParser().parse(path, department_hint="县农业农村局")
    findings = StructuralRuleEngine(RULE_PACK).run(_as_items(rows), enable_cluster=False)
    assert any(f.category == "conflict" for f in findings)
    assert any(f.category == "hard_to_assign" for f in findings)
    assert any(f.category == "vague" for f in findings)
