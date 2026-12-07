# -*- coding: utf-8 -*-
"""权责清单部门层级推断：青溪样例纠偏与 mock。"""

from __future__ import annotations

from duty_engine.power_list_org_hierarchy import (
    _looks_like_county_gov,
    _looks_like_office,
    _looks_like_township_gov,
    _looks_like_work_department,
    _mock_hierarchy_rows,
    _normalize_hierarchy_rows,
)

QINGXI = [
    "青溪县人民政府",
    "青溪县人民政府办公室",
    "青溪县发展和改革委员会",
    "青溪县教育体育局",
    "青溪县教育体育局基础教育股",
    "青溪县教育体育局教师管理股",
    "青溪县财政局",
    "青溪县财政局预算股",
    "青溪镇人民政府",
    "青溪镇党政办公室",
]

EXPECTED = {
    "青溪县人民政府": "",
    "青溪县人民政府办公室": "青溪县人民政府",
    "青溪县发展和改革委员会": "青溪县人民政府",
    "青溪县教育体育局": "青溪县人民政府",
    "青溪县教育体育局基础教育股": "青溪县教育体育局",
    "青溪县教育体育局教师管理股": "青溪县教育体育局",
    "青溪县财政局": "青溪县人民政府",
    "青溪县财政局预算股": "青溪县财政局",
    "青溪镇人民政府": "青溪县人民政府",
    "青溪镇党政办公室": "青溪镇人民政府",
}


def _parents(rows: list[dict[str, str]]) -> dict[str, str]:
    return {r["name"]: r["parent_name"] for r in rows}


def test_qingxi_role_heuristics():
    assert _looks_like_county_gov("青溪县人民政府")
    assert not _looks_like_county_gov("青溪县人民政府办公室")
    assert _looks_like_work_department("青溪县人民政府办公室")
    assert _looks_like_work_department("青溪县发展和改革委员会")
    assert _looks_like_office("青溪县教育体育局基础教育股")
    assert _looks_like_township_gov("青溪镇人民政府")
    assert _looks_like_office("青溪镇党政办公室")
    assert not _looks_like_work_department("青溪镇党政办公室")


def test_qingxi_normalize_repairs_bad_llm_tree():
    bad = [
        {"name": "青溪县人民政府", "parent_name": "", "level_type": "department"},
        {"name": "青溪县人民政府办公室", "parent_name": "", "level_type": "department"},
        {
            "name": "青溪县发展和改革委员会",
            "parent_name": "青溪县教育体育局",
            "level_type": "department",
        },
        {
            "name": "青溪县教育体育局",
            "parent_name": "青溪县发展和改革委员会",
            "level_type": "department",
        },
        {
            "name": "青溪县教育体育局基础教育股",
            "parent_name": "",
            "level_type": "office",
        },
        {
            "name": "青溪县教育体育局教师管理股",
            "parent_name": "青溪县财政局",
            "level_type": "office",
        },
        {
            "name": "青溪县财政局",
            "parent_name": "青溪县发展和改革委员会",
            "level_type": "department",
        },
        {"name": "青溪县财政局预算股", "parent_name": "", "level_type": "office"},
        {"name": "青溪镇人民政府", "parent_name": "", "level_type": "department"},
        {
            "name": "青溪镇党政办公室",
            "parent_name": "青溪县人民政府",
            "level_type": "office",
        },
    ]
    rows = _normalize_hierarchy_rows(bad, set(QINGXI))
    assert rows is not None
    assert _parents(rows) == EXPECTED
    by_name = {r["name"]: r for r in rows}
    assert by_name["青溪县教育体育局基础教育股"]["level_type"] == "office"
    assert by_name["青溪镇党政办公室"]["level_type"] == "office"


def test_qingxi_mock_hierarchy_matches_gold():
    rows = _normalize_hierarchy_rows(_mock_hierarchy_rows(QINGXI), set(QINGXI))
    assert rows is not None
    assert _parents(rows) == EXPECTED
