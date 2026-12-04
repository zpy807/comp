"""合成材料：智能体联审 must_hit / must_not_hit（普适，不绑真实区划）。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages"))

FIXTURE_DIR = ROOT / "docs" / "samples" / "synthetic-duty-review"
EXPECTED = FIXTURE_DIR / "expected_results.json"
RULE_PACK = ROOT / "rules" / "v1_structural.yaml"
GEN = ROOT / "scripts" / "_gen_synthetic_duty_fixtures.py"

CAT_ALIAS = {"coverage": {"coverage", "omission"}, "omission": {"coverage", "omission"}}


def _ensure_fixtures():
    need = [
        "01_县甲局_职责清单报送稿.docx",
        "02_县乙局_职责清单报送稿.docx",
        "03_县丙局_职责清单报送稿.docx",
        "04_县丁局_职责清单报送稿.docx",
    ]
    if all((FIXTURE_DIR / n).exists() for n in need):
        return
    import runpy

    runpy.run_path(str(GEN), run_name="__main__")


def _cats(c: str) -> set[str]:
    return CAT_ALIAS.get(c, {c})


def _blob(f) -> str:
    parts = [f.summary or "", f.matter or "", " ".join(f.departments or [])]
    for ev in f.evidence or []:
        if isinstance(ev, dict):
            parts.append(str(ev.get("text") or ""))
        else:
            parts.append(str(ev))
    return "\n".join(parts)


def _match_hit(f, spec: dict) -> bool:
    if f.category not in _cats(spec["category"]):
        return False
    matter = spec.get("matter")
    if matter and matter not in (f.matter or "") and matter not in _blob(f):
        return False
    dept = spec.get("department")
    if dept and dept not in (f.departments or []) and dept not in _blob(f):
        return False
    want = spec.get("departments") or []
    if want:
        have = set(f.departments or [])
        blob = _blob(f)
        if not all(d in have or d in blob for d in want):
            return False
    keys = spec.get("evidence_contains_any") or []
    if keys and not any(k in _blob(f) for k in keys):
        return False
    return True


def _match_must_not(findings, spec: dict):
    for f in findings:
        if f.category not in _cats(spec["category"]):
            continue
        matter = spec.get("matter")
        if matter and matter not in (f.matter or "") and matter not in _blob(f):
            continue
        dept = spec.get("department")
        if dept and dept not in (f.departments or []) and dept not in _blob(f):
            continue
        return f
    return None


@pytest.fixture(scope="module")
def expected():
    _ensure_fixtures()
    return json.loads(EXPECTED.read_text(encoding="utf-8"))


def _run_scenario(session, *, scene, org, pipe, file_store, file_dept, scenario):
    from common.models import AuditReview
    from ingest.duty_parser import DutyParserDispatcher
    from ingest.service import IngestService

    ingest = IngestService(session, DutyParserDispatcher(), file_store)
    material_ids = []
    for fname in scenario["materials"]:
        dept = file_dept[fname]
        # 按名找节点
        tree = org.get_org_tree(scene.code, only_enabled=True)

        def walk(ns):
            for n in ns:
                if n.get("name") == dept:
                    return n
                hit = walk(n.get("children") or [])
                if hit:
                    return hit
            return None

        node = walk(tree)
        assert node, dept
        material, items, _, _ = ingest.ingest_for_org_node(
            scene_id=scene.id,
            scene_code=scene.code,
            org_node_id=int(node["id"]),
            path=FIXTURE_DIR / fname,
            actor="synth-test",
            replace=True,
        )
        session.flush()
        assert items, f"拆条失败: {fname}"
        material_ids.append(material.id)

    review = AuditReview(
        scene_id=scene.id,
        name=f"synth-{scenario['id']}",
        material_ids=material_ids,
        status="ready",
    )
    session.add(review)
    session.flush()
    findings = pipe.run_review(review.id, actor="synth-test")
    session.commit()
    return findings, review


def test_synthetic_scenarios_pass(tmp_path, monkeypatch, expected):
    monkeypatch.setenv("DUTY_LLM_ENABLED", "1")
    monkeypatch.setenv("DUTY_AUDIT_AGENT_MODE", "mock")
    monkeypatch.setenv("DUTY_HARD_RULE_FALLBACK", "1")
    monkeypatch.delenv("DUTY_LLM_API_KEY", raising=False)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)

    from common.adapters import LocalFileStore
    from common.models import make_session_factory
    from orchestrator.pipeline import AuditPipeline
    from org.service import OrgService

    SessionLocal = make_session_factory(f"sqlite:///{(tmp_path / 'synth.db').as_posix()}")
    file_dept = {fx["file"]: fx["department"] for fx in expected["fixtures"]}
    failures = []

    with SessionLocal() as session:
        org = OrgService(session)
        scene = org.ensure_scene("synth-duty", "合成联审场景")
        root = org.create_node(scene.code, code="root", name="合成市", level_type="root")
        for dept in ["县甲局", "县乙局", "县丙局", "县丁局"]:
            org.create_node(
                scene.code,
                code=dept,
                name=dept,
                level_type="department",
                parent_id=root.id,
            )
        session.flush()
        pipe = AuditPipeline(session, RULE_PACK)
        store = LocalFileStore(tmp_path / "files")

        for sc in expected["scenarios"]:
            findings, review = _run_scenario(
                session,
                scene=scene,
                org=org,
                pipe=pipe,
                file_store=store,
                file_dept=file_dept,
                scenario=sc,
            )
            session.refresh(review)
            assert review.model_version.startswith("mock") or review.model_version == "hard_rule_fallback"

            for spec in sc.get("must_hit") or []:
                if not any(_match_hit(f, spec) for f in findings):
                    failures.append(
                        {
                            "scenario": sc["id"],
                            "type": "must_miss",
                            "spec": spec,
                            "briefs": [
                                {
                                    "cat": f.category,
                                    "matter": f.matter,
                                    "deps": f.departments,
                                    "sum": (f.summary or "")[:100],
                                }
                                for f in findings
                                if f.category
                                in {
                                    "overlap",
                                    "vague",
                                    "broken_handoff",
                                    "hard_to_assign",
                                    "conflict",
                                }
                            ],
                        }
                    )
            for spec in sc.get("must_not_hit") or []:
                bad = _match_must_not(findings, spec)
                if bad is not None:
                    failures.append(
                        {
                            "scenario": sc["id"],
                            "type": "must_not_fail",
                            "spec": spec,
                            "hit": {
                                "cat": bad.category,
                                "matter": bad.matter,
                                "deps": bad.departments,
                                "sum": bad.summary,
                            },
                        }
                    )

    assert not failures, json.dumps(failures, ensure_ascii=False, indent=2)
