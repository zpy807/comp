# -*- coding: utf-8 -*-
"""多格式权责清单：旌德 xlsx + 周口 docx/pdf。"""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
JINGDE = ROOT / "docs" / "职责清单_实验数据" / "旌德县2025年权责清单" / "县级权责清单.xlsx"
ZHOUKOU = (
    ROOT
    / "docs"
    / "职责清单_实验数据"
    / "职权调整实例_周口市住建局"
    / "周口市住建局_2017完整分册与2018申报"
)
OUTLINE_DOCX = ZHOUKOU / "01_2017年依据" / "01_附件1_住建局权责清单动态调整目录_368项.docx"
RICH_DOCX = ZHOUKOU / "01_2017年依据" / "02_附件6_住建局保留的权责清单及流程图.docx"
OUTLINE_PDF = ZHOUKOU / "03_2018年公布结果" / "02_调整目录_356项_原15至51页.pdf"


@pytest.fixture()
def session_factory(tmp_path):
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from common.models import make_session_factory

    return make_session_factory(f"sqlite:///{(tmp_path / 'mf.db').as_posix()}")


def test_outline_docx_zhoukou():
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from ingest.power_list_universal import parse_power_list_document

    if not OUTLINE_DOCX.exists():
        pytest.skip("周口大纲 docx 不在仓库")
    parsed = parse_power_list_document(OUTLINE_DOCX)
    assert parsed["format"] == "outline"
    assert parsed["org_sections"]
    assert "住建" in parsed["org_sections"][0]["primary"] or "住房" in parsed["org_sections"][0]["primary"]
    parents = [i for i in parsed["items"] if not i.get("is_sub_item")]
    # 目录宣称 368 项，允许轻微偏差（标题噪声）
    assert len(parents) >= 300
    assert any(i.get("power_type") == "行政许可" for i in parents)
    assert any(i.get("power_type") == "行政处罚" for i in parents)
    assert any(i.get("is_sub_item") for i in parsed["items"])


def test_rich_table_docx_zhoukou():
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from ingest.power_list_universal import parse_power_list_document

    if not RICH_DOCX.exists():
        pytest.skip("周口富表 docx 不在仓库")
    parsed = parse_power_list_document(RICH_DOCX)
    assert parsed["format"] == "rich_table"
    parents = [i for i in parsed["items"] if not i.get("is_sub_item")]
    assert len(parents) >= 50
    assert any(i.get("basis") for i in parents)
    assert any(i.get("office_name") for i in parents)
    assert parsed.get("offices")


def test_outline_pdf_zhoukou():
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from ingest.power_list_universal import parse_power_list_document

    if not OUTLINE_PDF.exists():
        pytest.skip("周口调整目录 pdf 不在仓库")
    parsed = parse_power_list_document(OUTLINE_PDF)
    parents = [i for i in parsed["items"] if not i.get("is_sub_item")]
    assert len(parents) >= 200
    assert parsed["org_sections"]


@pytest.mark.skipif(not ZHOUKOU.exists(), reason="周口目录不在仓库")
def test_directory_merge_and_bootstrap(session_factory, tmp_path):
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from common.adapters import LocalFileStore
    from common.models import OrgNode, RuleSuggestion
    from ingest.power_list_bootstrap import bootstrap_from_power_list
    from ingest.power_list_universal import parse_power_list_path
    from org.service import OrgService

    merged = parse_power_list_path(ZHOUKOU)
    assert merged["org_sections"]
    assert len(merged["items"]) >= 300

    with session_factory() as session:
        org = OrgService(session)
        scene = org.ensure_scene("zk-zj", "周口住建")
        result = bootstrap_from_power_list(
            session,
            scene=scene,
            path=ZHOUKOU,
            file_store=LocalFileStore(tmp_path / "files"),
            actor="tester",
            ingest_items=True,
            extract_rules=True,
            replace_materials=True,
        )
        session.commit()
        assert result["org"]["created"] >= 1
        assert result["parse"]["parent_count"] >= 200
        assert result["rules"]["pending"] >= 1
        depts = (
            session.query(OrgNode)
            .filter_by(scene_id=scene.id, enabled=True, level_type="department")
            .count()
        )
        assert depts >= 1
        pending = (
            session.query(RuleSuggestion)
            .filter_by(scene_id=scene.id, status="pending", source="power_list")
            .count()
        )
        assert pending >= 1


@pytest.mark.skipif(not JINGDE.exists(), reason="旌德 xlsx 不在仓库")
def test_jingde_still_works_via_universal():
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from ingest.power_list_universal import parse_power_list_document

    parsed = parse_power_list_document(JINGDE)
    assert parsed["format"] == "xlsx_sections"
    assert len(parsed["org_sections"]) == 29
    parents = [i for i in parsed["items"] if not i.get("is_sub_item")]
    assert len(parents) == 3443
