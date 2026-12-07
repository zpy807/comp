# -*- coding: utf-8 -*-
"""旌德测试材料：入库 → 联审 → 对照 expected_results.json（must_hit / must_not_hit）。"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages"))

from common.adapters import LocalFileStore
from common.models import AuditReview, Finding, OrgScene, make_session_factory
from ingest.duty_parser import DutyParserDispatcher
from ingest.service import IngestService
from orchestrator.pipeline import AuditPipeline
from org.service import OrgService

SCENE_CODE = "org-mx8ixqqk"
RULE_PACK = ROOT / "rules" / "v1_structural.yaml"
EXPECTED = ROOT / "docs" / "职责清单_实验数据" / "旌德县_职责审查测试材料" / "expected_results.json"
MATERIAL_DIR = EXPECTED.parent
DB_URL = f"sqlite:///{(ROOT / 'data' / 'duty_platform.db').as_posix()}"

# should_hit 里 coverage 与引擎 omission（coverage_rule）等价
CAT_ALIAS = {"coverage": {"coverage", "omission"}, "omission": {"coverage", "omission"}}


def _cats(expected_cat: str) -> set[str]:
    return CAT_ALIAS.get(expected_cat, {expected_cat})


def _finding_blob(f: Finding) -> str:
    parts = [f.summary or "", f.matter or "", " ".join(f.departments or [])]
    for ev in f.evidence or []:
        if isinstance(ev, dict):
            parts.append(str(ev.get("text") or ""))
            parts.append(str(ev.get("duty_text") or ""))
            parts.append(str(ev.get("source_display") or ""))
        else:
            parts.append(str(ev))
    return "\n".join(parts)


def _match_hit(f: Finding, spec: dict) -> bool:
    if f.category not in _cats(spec["category"]):
        return False
    matter = spec.get("matter")
    if matter and matter not in (f.matter or "") and matter not in _finding_blob(f):
        return False
    dept = spec.get("department")
    if dept:
        depts = list(f.departments or [])
        blob = _finding_blob(f)
        if dept not in depts and dept not in blob:
            return False
    want_depts = spec.get("departments") or []
    if want_depts:
        have = set(f.departments or [])
        if not set(want_depts).issubset(have):
            # 摘要里也可能点名部门
            blob = _finding_blob(f)
            if not all(d in blob or d in have for d in want_depts):
                return False
    keys = spec.get("evidence_contains_any") or []
    if keys:
        blob = _finding_blob(f)
        if not any(k in blob for k in keys):
            return False
    return True


def _match_must_not(findings: list[Finding], spec: dict) -> Finding | None:
    """返回误中的 finding；无则 None。"""
    for f in findings:
        if f.category not in _cats(spec["category"]):
            continue
        matter = spec.get("matter")
        if matter and matter not in (f.matter or "") and matter not in _finding_blob(f):
            continue
        dept = spec.get("department")
        if dept:
            depts = list(f.departments or [])
            if dept not in depts and dept not in _finding_blob(f):
                continue
        want_depts = spec.get("departments") or []
        if want_depts:
            have = set(f.departments or [])
            blob = _finding_blob(f)
            if not any(d in have or d in blob for d in want_depts):
                continue
        return f
    return None


def _resolve_dept_node(org: OrgService, scene_code: str, dept_name: str):
    nodes = org.get_org_tree(scene_code, only_enabled=True)

    def walk(ns):
        for n in ns:
            if n.get("name") == dept_name:
                return n
            hit = walk(n.get("children") or [])
            if hit:
                return hit
        return None

    return walk(nodes)


def _file_to_dept(expected: dict) -> dict[str, str]:
    return {fx["file"]: fx["department"] for fx in expected["fixtures"]}


def run_scenario(session, *, scene, org, pipe, file_store, file_dept, scenario: dict) -> dict:
    ingest = IngestService(session, DutyParserDispatcher(), file_store)
    material_ids: list[int] = []
    ingest_info: list[dict] = []
    for fname in scenario["materials"]:
        dept = file_dept[fname]
        node = _resolve_dept_node(org, scene.code, dept)
        if node is None:
            raise RuntimeError(f"组织树找不到部门：{dept}")
        path = MATERIAL_DIR / fname
        if not path.exists():
            raise FileNotFoundError(path)
        material, items, warnings, _ = ingest.ingest_for_org_node(
            scene_id=scene.id,
            scene_code=scene.code,
            org_node_id=int(node["id"]),
            path=path,
            actor="jingde-expected-check",
            replace=True,
        )
        session.flush()
        material_ids.append(material.id)
        ingest_info.append(
            {
                "file": fname,
                "dept": dept,
                "material_id": material.id,
                "items": len(items),
                "warnings": warnings,
                "roles": sorted({i.role for i in items}),
                "matters": [i.matter_title for i in items],
            }
        )

    review = AuditReview(
        scene_id=scene.id,
        name=f"expected-{scenario['id']}",
        material_ids=material_ids,
        status="ready",
    )
    session.add(review)
    session.flush()
    findings = pipe.run_review(review.id, actor="jingde-expected-check")
    session.commit()
    session.refresh(review)

    must_ok = []
    must_miss = []
    for spec in scenario.get("must_hit") or []:
        hit = next((f for f in findings if _match_hit(f, spec)), None)
        if hit:
            must_ok.append({"spec": spec, "finding_key": hit.finding_key})
        else:
            must_miss.append(spec)

    must_not_fail = []
    for spec in scenario.get("must_not_hit") or []:
        bad = _match_must_not(findings, spec)
        if bad is not None:
            must_not_fail.append(
                {
                    "spec": spec,
                    "finding_key": bad.finding_key,
                    "summary": bad.summary,
                    "departments": bad.departments,
                }
            )

    should_ok = []
    should_miss = []
    for spec in scenario.get("should_hit") or []:
        hit = next((f for f in findings if _match_hit(f, spec)), None)
        if hit:
            should_ok.append({"spec": spec, "finding_key": hit.finding_key})
        else:
            should_miss.append(spec)

    passed = not must_miss and not must_not_fail
    return {
        "id": scenario["id"],
        "name": scenario["name"],
        "passed": passed,
        "ingest": ingest_info,
        "review_id": review.id,
        "model_version": review.model_version,
        "judge_mode": next(
            (
                t.get("judge_mode")
                for t in reversed(review.pipeline_trace or [])
                if t.get("stage") == "fuse" and t.get("judge_mode")
            ),
            next(
                (
                    "hard_rule_fallback"
                    if t.get("stage") == "hard_rule_fallback"
                    else "audit_agent"
                    for t in (review.pipeline_trace or [])
                    if t.get("stage") in {"audit_agent", "hard_rule_fallback"}
                ),
                "",
            ),
        ),
        "source_kinds": sorted({f.source_kind for f in findings if f.source_kind}),
        "finding_count": len(findings),
        "finding_categories": sorted({f.category for f in findings}),
        "findings_brief": [
            {
                "key": f.finding_key,
                "category": f.category,
                "matter": f.matter,
                "departments": f.departments,
                "summary": (f.summary or "")[:120],
            }
            for f in findings
            if f.category
            in {"overlap", "vague", "broken_handoff", "hard_to_assign", "conflict", "omission", "coverage"}
        ][:40],
        "must_ok": must_ok,
        "must_miss": must_miss,
        "must_not_fail": must_not_fail,
        "should_ok": should_ok,
        "should_miss": should_miss,
    }


def main() -> int:
    # 默认 mock 智能体主路径（无密钥也可复现）；要真模型可设 DUTY_AUDIT_AGENT_MODE=agent + API Key
    os.environ.setdefault("DUTY_LLM_ENABLED", "1")
    os.environ.setdefault("DUTY_AUDIT_AGENT_MODE", "mock")
    os.environ.setdefault("DUTY_HARD_RULE_FALLBACK", "1")

    expected = json.loads(EXPECTED.read_text(encoding="utf-8"))
    file_dept = _file_to_dept(expected)
    SessionLocal = make_session_factory(DB_URL)
    results = []
    with SessionLocal() as session:
        org = OrgService(session)
        scene = session.query(OrgScene).filter_by(code=SCENE_CODE).one_or_none()
        if scene is None:
            print(f"FAIL: scene {SCENE_CODE} 不存在，请先导入旌德组织")
            return 2
        pipe = AuditPipeline(session, RULE_PACK)
        file_store = LocalFileStore(ROOT / "data" / "files")
        for sc in expected["scenarios"]:
            print(f"\n=== {sc['id']} {sc['name']} ===")
            try:
                r = run_scenario(
                    session,
                    scene=scene,
                    org=org,
                    pipe=pipe,
                    file_store=file_store,
                    file_dept=file_dept,
                    scenario=sc,
                )
            except Exception as exc:
                session.rollback()
                print(f"ERROR: {exc}")
                results.append({"id": sc["id"], "passed": False, "error": str(exc)})
                continue
            results.append(r)
            status = "PASS" if r["passed"] else "FAIL"
            print(
                f"{status} findings={r['finding_count']} cats={r['finding_categories']} "
                f"judge={r.get('judge_mode')} model={r.get('model_version')} sources={r.get('source_kinds')}"
            )
            for info in r["ingest"]:
                print(
                    f"  ingest {info['file']}: items={info['items']} roles={info['roles']} matters={info['matters']}"
                )
            if r["must_miss"]:
                print("  must_miss:")
                for m in r["must_miss"]:
                    print(f"    - {m}")
            if r["must_not_fail"]:
                print("  must_not_fail:")
                for m in r["must_not_fail"]:
                    print(f"    - {m}")
            if r["should_miss"]:
                print("  should_miss (non-blocking):")
                for m in r["should_miss"]:
                    print(f"    - {m.get('category')} {m.get('department') or m.get('matter')}")
            # 打印关键命中便于调试
            for b in r["findings_brief"]:
                if b["category"] != "omission":
                    print(
                        f"  hit [{b['category']}] {b['matter']} | {b['departments']} | {b['summary']}"
                    )

    out_path = ROOT / "data" / "jingde_expected_check_last.json"
    out_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    all_pass = all(r.get("passed") for r in results)
    print("\n========")
    print(f"pass_jingde_expected: {all_pass}")
    print(f"detail: {out_path}")
    return 0 if all_pass else 1


if __name__ == "__main__":
    raise SystemExit(main())
