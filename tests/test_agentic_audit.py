"""企业级 agentic 审核：多通道、融合、预检、金标不回退。"""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "docs" / "samples" / "army-military-region"
ORG_CSV = SAMPLE / "org" / "organization-directory.csv"
DUTIES_CSV = SAMPLE / "ground-truth" / "all-duties.csv"
EXPECTED = SAMPLE / "ground-truth" / "expected-findings.csv"


def _run_army(session, tmp_path):
    from common.adapters import LocalFileStore
    from common.models import AuditBatch
    from eval.gold import compare_to_expected
    from ingest.csv_parser import CsvDutyParser
    from ingest.service import IngestService
    from orchestrator.pipeline import AuditPipeline
    from org.service import OrgService

    org = OrgService(session)
    scene = org.ensure_scene("army-military-region", "示例·某陆军军区", False)
    org.import_directory_csv(scene, ORG_CSV)
    batch = AuditBatch(scene_id=scene.id, name="agentic", rule_pack_version="v1")
    session.add(batch)
    session.flush()
    IngestService(session, CsvDutyParser(), LocalFileStore(tmp_path / "files")).ingest_file(
        scene_id=scene.id,
        scene_code=scene.code,
        batch_id=batch.id,
        path=DUTIES_CSV,
    )
    findings = AuditPipeline(session, ROOT / "rules" / "v1_structural.yaml").run_batch(batch.id)
    score = compare_to_expected(
        [
            {
                "category": f.category,
                "matter": f.matter,
                "summary": f.summary,
                "departments": list(f.departments or []),
            }
            for f in findings
        ],
        EXPECTED,
    )
    return batch, findings, score


def test_agentic_gold_no_regression(tmp_path):
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from common.models import make_session_factory

    SessionLocal = make_session_factory(f"sqlite:///{(tmp_path / 'a.db').as_posix()}")
    with SessionLocal() as session:
        batch, findings, score = _run_army(session, tmp_path)
        assert "F01" in score["hit"]
        assert "F02" in score["hit"]
        assert "F10" in score["hit"]
        assert "F11" in score["hit"]
        # 金标硬项全中；含糊弱匹配后 miss 应为空
        assert score["miss"] == []
        # 弱语义误报重叠应被压掉
        soft_overlap = [
            f
            for f in findings
            if f.category == "overlap"
            and not ({"structural", "graph"} & set(f.channels or []))
            and f.confidence == "low"
        ]
        assert soft_overlap == []
        # 同事项含糊优先，不再叠一条悬空
        vague_matters = {f.matter for f in findings if f.category == "vague"}
        suspended_dup = [
            f for f in findings if f.category == "suspended" and f.matter in vague_matters
        ]
        assert suspended_dup == []
        # 多通道痕迹；风险等级由大模型/案情判定，不再按「重叠」类型强制为红
        overlap = [f for f in findings if f.category == "overlap"]
        assert overlap
        assert overlap[0].channels and len(overlap[0].channels) >= 2
        assert overlap[0].strategy_trace
        assert overlap[0].severity in {"red", "yellow"}
        assert overlap[0].needs_human
        assert overlap[0].review_hint
        # 预检与编排轨迹
        assert batch.precheck_report and batch.precheck_report.get("ready") is True
        stages = [s["stage"] for s in (batch.pipeline_trace or [])]
        for need in ("precheck", "structural_rules", "graph_check", "semantic_cluster", "fuse"):
            assert need in stages
        session.commit()


def test_dual_channel_raises_confidence(tmp_path):
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from common.models import DutyItem
    from duty_engine.fusion import fuse_hits
    from duty_engine.types import StrategyHit

    hits = [
        StrategyHit(
            finding_key="overlap:训练计划",
            category="overlap",
            matter="训练计划",
            summary="结构：双主",
            departments=["A", "B"],
            channel="structural",
            confidence="high",
            score=0.98,
            strategy="structural_rules",
        ),
        StrategyHit(
            finding_key="overlap:训练计划",
            category="overlap",
            matter="训练计划",
            summary="图谱：双主",
            departments=["A", "B"],
            channel="graph",
            confidence="high",
            score=0.95,
            strategy="graph_multi_lead",
        ),
        StrategyHit(
            finding_key="overlap:训练计划",
            category="overlap",
            matter="训练计划",
            summary="智能体：双主，影响大",
            departments=["A", "B"],
            channel="agent",
            confidence="high",
            severity="red",
            score=0.96,
            strategy="audit_agent",
        ),
    ]
    fused = fuse_hits(hits)
    assert len(fused) == 1
    assert fused[0].confidence == "high"
    assert "agent" in set(fused[0].channels)
    assert fused[0].severity == "red"


def test_soft_only_forces_human():
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from duty_engine.fusion import fuse_hits
    from duty_engine.types import StrategyHit

    hits = [
        StrategyHit(
            finding_key="overlap:某事",
            category="overlap",
            matter="某事",
            summary="仅语义",
            departments=["A", "B"],
            channel="semantic",
            confidence="medium",
            score=0.7,
            strategy="semantic_overlap",
        )
    ]
    fused = fuse_hits(hits)
    assert len(fused) == 1
    assert fused[0].needs_human is True
    assert fused[0].confidence in {"medium", "low"}
    # 没有大模型给出的风险等级时，不按问题类型抬成红
    assert fused[0].severity == "yellow"


def test_severity_follows_llm_not_category():
    """同一问题类型也可被模型判黄或判红，融合只认模型给出的等级。"""
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from duty_engine.fusion import fuse_hits
    from duty_engine.types import StrategyHit

    yellow_hit = StrategyHit(
        finding_key="conflict:口径",
        category="conflict",
        matter="口径",
        summary="表述略有出入，影响有限",
        departments=["A"],
        channel="agent",
        confidence="high",
        severity="yellow",
        score=0.9,
        strategy="audit_agent",
    )
    red_hit = StrategyHit(
        finding_key="vague:空话",
        category="vague",
        matter="空话",
        summary="多部门都写空话，出事难追责",
        departments=["A", "B", "C"],
        channel="agent",
        confidence="high",
        severity="red",
        score=0.9,
        strategy="audit_agent",
    )
    fused = fuse_hits([yellow_hit, red_hit])
    by_cat = {f.category: f.severity for f in fused}
    assert by_cat["conflict"] == "yellow"
    assert by_cat["vague"] == "red"


def test_drop_low_soft_overlap_and_vague_suspended_dup():
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from duty_engine.fusion import fuse_hits
    from duty_engine.types import StrategyHit

    hits = [
        StrategyHit(
            finding_key="overlap:误报",
            category="overlap",
            matter="干部选拔任用审核",
            summary="弱语义误报",
            departments=["政治工作部", "后勤保障部"],
            channel="semantic",
            confidence="low",
            score=0.4,
            strategy="semantic_overlap",
        ),
        StrategyHit(
            finding_key="suspended:有关工作",
            category="suspended",
            matter="配合做好有关工作",
            summary="只有配合",
            departments=["政治工作部"],
            channel="structural",
            confidence="high",
            score=0.95,
            strategy="structural_rules",
        ),
        StrategyHit(
            finding_key="vague:有关工作",
            category="vague",
            matter="配合做好有关工作",
            summary="表述含糊",
            departments=["政治工作部"],
            channel="structural",
            confidence="medium",
            score=0.7,
            strategy="structural_rules",
        ),
    ]
    fused = fuse_hits(hits)
    assert all(f.category != "overlap" for f in fused)
    assert any(f.category == "vague" for f in fused)
    assert all(f.category != "suspended" for f in fused)


def test_precheck_blocks_empty_batch(tmp_path):
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from common.models import AuditBatch, make_session_factory
    from orchestrator.pipeline import AuditPipeline
    from org.service import OrgService

    SessionLocal = make_session_factory(f"sqlite:///{(tmp_path / 'e.db').as_posix()}")
    with SessionLocal() as session:
        scene = OrgService(session).ensure_scene("x", "空场景", False)
        batch = AuditBatch(scene_id=scene.id, name="empty")
        session.add(batch)
        session.flush()
        findings = AuditPipeline(session, ROOT / "rules" / "v1_structural.yaml").run_batch(batch.id)
        assert findings == []
        assert batch.precheck_report and batch.precheck_report.get("ready") is False
        session.commit()


def test_report_contains_strategy_sections(tmp_path):
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from common.models import make_session_factory
    from report.builder import ReportBuilder

    SessionLocal = make_session_factory(f"sqlite:///{(tmp_path / 'r.db').as_posix()}")
    with SessionLocal() as session:
        batch, findings, _ = _run_army(session, tmp_path)
        md = ReportBuilder(session).build_markdown(batch.id)
        assert "仅内部审核使用" in md
        assert "策略编排轨迹" in md
        assert "接入预检" in md
        assert "复核建议" in md or any(f.review_hint for f in findings)
        assert "机器只提问" in md
        session.commit()
