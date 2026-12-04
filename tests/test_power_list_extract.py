# -*- coding: utf-8 -*-
"""权责清单：解析 / 建组织 / 抽规则。"""

from __future__ import annotations

from pathlib import Path

import openpyxl
import pytest

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "docs" / "职责清单_实验数据" / "旌德县2025年权责清单" / "县级权责清单.xlsx"


@pytest.fixture()
def session_factory(tmp_path):
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from common.models import make_session_factory

    db = tmp_path / "power.db"
    return make_session_factory(f"sqlite:///{db.as_posix()}")


@pytest.fixture()
def tiny_xlsx(tmp_path: Path) -> Path:
    path = tmp_path / "tiny_power.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "清单"
    ws["A1"] = "附件"
    ws["A2"] = "示例县级权责清单"
    ws.append(["序号", "事项类型", "事项名称", "子项", "备注"])
    ws.merge_cells("A4:E4")
    ws["A4"] = "一、县发展和改革委员会（县粮食和物资储备局、县国防动员办公室）"
    ws.append([1, "行政许可", "固定资产投资项目节能审查", "", ""])
    ws.append(
        [
            2,
            "行政许可",
            "人防审批",
            "新建民用建筑同步修建防空地下室审批|新建民用建筑易地修建防空地下室审批",
            "",
        ]
    )
    ws.merge_cells("A7:E7")
    ws["A7"] = "二、县教育体育局"
    ws.append([1, "行政处罚", "对违规办学的处罚", "对甲的处罚,对乙的处罚", ""])
    ws.append([2, "行政许可", "固定资产投资项目节能审查", "", "跨部门同名样例"])
    wb.save(path)
    return path


def test_parse_dept_header_and_sub_items():
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from ingest.xlsx_duty_parser import parse_dept_header, split_sub_items

    info = parse_dept_header("一、县发展和改革委员会（县粮食和物资储备局、县国防动员办公室）")
    assert info["primary"] == "县发展和改革委员会"
    assert "县粮食和物资储备局" in info["aliases"]
    assert "县国防动员办公室" in info["aliases"]
    assert split_sub_items("甲|乙|丙") == ["甲", "乙", "丙"]
    assert split_sub_items("甲,乙") == ["甲", "乙"]


def test_tiny_xlsx_parse_org_and_rules(session_factory, tiny_xlsx, tmp_path):
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from common.adapters import LocalFileStore
    from ingest.power_list_bootstrap import bootstrap_from_power_list
    from ingest.xlsx_duty_parser import XlsxDutyParser
    from org.service import OrgService

    parsed = XlsxDutyParser().parse_workbook(tiny_xlsx)
    assert len(parsed["org_sections"]) == 2
    assert parsed["org_sections"][0]["primary"] == "县发展和改革委员会"
    parents = [i for i in parsed["items"] if not i.get("is_sub_item")]
    assert len(parents) == 4
    assert any(i.get("is_sub_item") for i in parsed["items"])

    with session_factory() as session:
        org = OrgService(session)
        scene = org.ensure_scene("jd-tiny", "旌德样例")
        assert not org.has_department_nodes(scene)
        result = bootstrap_from_power_list(
            session,
            scene=scene,
            path=tiny_xlsx,
            file_store=LocalFileStore(tmp_path / "files"),
            actor="tester",
            ingest_items=True,
            extract_rules=True,
        )
        session.commit()

        assert result["org"]["built"] is True
        assert result["org"]["created"] == 2
        assert result["parse"]["parent_count"] == 4
        assert result["parse"]["dept_count"] == 2
        # 每条主项一条覆盖规则（4）+ 至少 1 条跨部门同名 overlap
        assert result["rules"]["report"]["extraction"]["coverage_matters"] == 4
        assert result["rules"]["report"]["extraction"]["overlap_matters"] >= 1
        assert result["rules"]["pending"] >= 5
        assert result["rules"]["failed_gate"] == 0

        tree = org.get_org_tree(scene.code)
        assert tree
        depts = tree[0]["children"]
        assert len(depts) == 2
        fagh = next(d for d in depts if d["name"] == "县发展和改革委员会")
        assert "县粮食和物资储备局" in fagh["aliases"]


@pytest.mark.skipif(not SAMPLE.exists(), reason="旌德实验 Excel 不在仓库")
def test_jingde_sample_counts():
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from ingest.xlsx_duty_parser import XlsxDutyParser

    parsed = XlsxDutyParser().parse_workbook(SAMPLE)
    assert len(parsed["org_sections"]) == 29
    parents = [i for i in parsed["items"] if not i.get("is_sub_item")]
    assert len(parents) == 3443
    depts = {i["department_name"] for i in parents}
    assert len(depts) == 29


@pytest.mark.skipif(not SAMPLE.exists(), reason="旌德实验 Excel 不在仓库")
def test_jingde_bootstrap_org_and_rules(session_factory, tmp_path):
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from common.adapters import LocalFileStore
    from common.models import DutyItem, OrgNode, RuleSuggestion
    from ingest.power_list_bootstrap import bootstrap_from_power_list
    from org.service import OrgService

    with session_factory() as session:
        org = OrgService(session)
        scene = org.ensure_scene("jd2025", "旌德县2025")
        result = bootstrap_from_power_list(
            session,
            scene=scene,
            path=SAMPLE,
            file_store=LocalFileStore(tmp_path / "files"),
            actor="tester",
            ingest_items=True,
            extract_rules=True,
            replace_materials=True,
        )
        session.commit()

        assert result["org"]["created"] == 29
        assert result["parse"]["parent_count"] == 3443
        assert result["parse"]["dept_count"] == 29
        # 逐项：覆盖规则应接近主项数，绝不能再退化成「每部门几条」
        cov = result["rules"]["report"]["extraction"]["coverage_matters"]
        assert cov >= 3400, cov
        assert result["rules"]["pending"] >= 3400
        assert result["rules"]["failed_gate"] == 0
        assert result["rules"]["report"]["extraction"]["overlap_matters"] >= 1

        dept_nodes = (
            session.query(OrgNode)
            .filter_by(scene_id=scene.id, enabled=True, level_type="department")
            .count()
        )
        assert dept_nodes == 29
        item_count = session.query(DutyItem).filter_by(scene_id=scene.id).count()
        assert item_count == result["parse"]["item_count"]
        pending = (
            session.query(RuleSuggestion)
            .filter_by(scene_id=scene.id, status="pending", source="power_list")
            .count()
        )
        assert pending == result["rules"]["pending"]
        # 抽样：覆盖规则 definition 只挂单事项，不再整包几百条
        sample = (
            session.query(RuleSuggestion)
            .filter_by(scene_id=scene.id, status="pending", source="power_list", check_type="coverage")
            .first()
        )
        assert sample is not None
        matters = (sample.definition or {}).get("coverage_matters") or []
        assert len(matters) == 1
