# -*- coding: utf-8 -*-
"""
旌德风格 20 轮盲测：
1) 联审时只给材料，不读取 planted.sealed.json
2) 大模型分析产出 finding 后，再打开密封答案对照
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages"))

OUT = ROOT / "data" / "blind_jingde_20"
RULE_PACK = ROOT / "rules" / "v1_structural.yaml"
GEN = ROOT / "scripts" / "_gen_jingde_blind_20rounds.py"

CAT_ALIAS = {"coverage": {"coverage", "omission"}, "omission": {"coverage", "omission"}}


def _load_dotenv():
    env = ROOT / ".env"
    if not env.exists():
        return
    for line in env.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        k, v = k.strip(), v.strip().strip('"').strip("'")
        if k and k not in os.environ:
            os.environ[k] = v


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
        # 覆盖类海量，盲测 must_not 不盯 omission/coverage
        if f.category in {"omission"} and spec["category"] not in {"omission", "coverage"}:
            continue
        matter = spec.get("matter")
        if matter and matter not in (f.matter or "") and matter not in _blob(f):
            continue
        dept = spec.get("department")
        if dept and dept not in (f.departments or []) and dept not in _blob(f):
            continue
        return f
    return None


def _ensure_rounds():
    if (OUT / "manifest.json").exists() and len(list(OUT.glob("round_*"))) >= 20:
        return
    import runpy

    runpy.run_path(str(GEN), run_name="__main__")


def _ensure_org(session, org, scene, departments: list[str]):
    from common.models import OrgNode

    root = (
        session.query(OrgNode)
        .filter_by(scene_id=scene.id, level_type="root", enabled=True)
        .order_by(OrgNode.id)
        .first()
    )
    if root is None:
        root = org.create_node(scene.code, code="root", name="旌德盲测根", level_type="root")
        session.flush()
    existing = {
        n.name: n
        for n in session.query(OrgNode).filter_by(scene_id=scene.id, enabled=True).all()
    }
    for d in departments:
        if d not in existing:
            n = org.create_node(
                scene.code,
                code=f"n-{abs(hash(d)) % 10_000_000}",
                name=d,
                level_type="department",
                parent_id=root.id,
            )
            existing[d] = n
    session.flush()
    return existing


def main() -> int:
    _load_dotenv()
    # 盲测强制：真模型 oneshot；无密钥则失败（不偷偷改用标准答案）
    os.environ["DUTY_LLM_ENABLED"] = "1"
    os.environ["DUTY_AUDIT_AGENT_MODE"] = "agent"
    os.environ["DUTY_AUDIT_JUDGE_MODE"] = os.environ.get("DUTY_AUDIT_JUDGE_MODE") or "oneshot"
    os.environ["DUTY_HARD_RULE_FALLBACK"] = "0"  # 盲测不允许静默硬规则顶替大模型
    if not (os.getenv("DUTY_LLM_API_KEY") or os.getenv("DEEPSEEK_API_KEY")):
        print("FAIL: 盲测需要 DEEPSEEK_API_KEY / DUTY_LLM_API_KEY，拒绝在无模型时对照答案")
        return 2

    _ensure_rounds()

    from common.adapters import LocalFileStore
    from common.models import AuditReview, OrgScene, make_session_factory
    from ingest.duty_parser import DutyParserDispatcher
    from ingest.service import IngestService
    from orchestrator.pipeline import AuditPipeline
    from org.service import OrgService

    db = ROOT / "data" / "blind_jingde_20_run.db"
    if db.exists():
        db.unlink()
    SessionLocal = make_session_factory(f"sqlite:///{db.as_posix()}")
    file_store = LocalFileStore(ROOT / "data" / "files_blind20")
    results = []
    all_ok = True

    with SessionLocal() as session:
        org = OrgService(session)
        scene = org.ensure_scene("blind-jingde-20", "旌德盲测20轮")
        pipe = AuditPipeline(session, RULE_PACK)

        for rid in range(1, 21):
            rdir = OUT / f"round_{rid:02d}"
            index = json.loads((rdir / "materials_index.json").read_text(encoding="utf-8"))
            departments = index["departments"]
            nodes = _ensure_org(session, org, scene, departments)

            # —— 联审阶段：禁止读取 planted ——
            ingest = IngestService(session, DutyParserDispatcher(), file_store)
            material_ids = []
            file_dept = {}
            for fname in index["files"]:
                # 部门名从文件名解析：01_部门名_职责清单报送稿.docx
                dept = fname.split("_", 1)[1].rsplit("_职责清单", 1)[0]
                file_dept[fname] = dept
                node = nodes[dept]
                material, items, _, _ = ingest.ingest_for_org_node(
                    scene_id=scene.id,
                    scene_code=scene.code,
                    org_node_id=int(node.id),
                    path=rdir / "materials" / fname,
                    actor="blind-20",
                    replace=True,
                )
                session.flush()
                if not items:
                    raise RuntimeError(f"round {rid} 拆条失败 {fname}")
                material_ids.append(material.id)

            # S1：三部门交叉
            review = AuditReview(
                scene_id=scene.id,
                name=f"blind-R{rid:02d}-S1",
                material_ids=material_ids,
                status="ready",
            )
            session.add(review)
            session.flush()
            try:
                findings = pipe.run_review(review.id, actor="blind-20")
                session.commit()
            except Exception as exc:
                session.rollback()
                all_ok = False
                results.append(
                    {
                        "round": rid,
                        "scenario": f"R{rid:02d}-S1",
                        "passed": False,
                        "error": str(exc),
                    }
                )
                print(f"R{rid:02d}-S1 FAIL agent_error: {exc}")
                continue

            session.refresh(review)
            # —— 审完后再打开密封答案 ——
            planted = json.loads((rdir / "planted.sealed.json").read_text(encoding="utf-8"))
            sc = next(s for s in planted["scenarios"] if s["id"].endswith("-S1"))

            must_miss = []
            for spec in sc.get("must_hit") or []:
                if not any(_match_hit(f, spec) for f in findings):
                    must_miss.append(spec)
            must_not_fail = []
            for spec in sc.get("must_not_hit") or []:
                bad = _match_must_not(findings, spec)
                if bad is not None:
                    must_not_fail.append(
                        {"spec": spec, "hit": {"cat": bad.category, "matter": bad.matter, "sum": bad.summary}}
                    )

            # S2：干净部门单独
            clean_file = index["files"][2]
            clean_dept = file_dept[clean_file]
            clean_mat_id = None
            for mid, fname in zip(material_ids, index["files"]):
                if fname == clean_file:
                    clean_mat_id = mid
                    break
            review2 = AuditReview(
                scene_id=scene.id,
                name=f"blind-R{rid:02d}-S2",
                material_ids=[clean_mat_id],
                status="ready",
            )
            session.add(review2)
            session.flush()
            findings2 = pipe.run_review(review2.id, actor="blind-20")
            session.commit()
            sc2 = next(s for s in planted["scenarios"] if s["id"].endswith("-S2"))
            for spec in sc2.get("must_not_hit") or []:
                bad = _match_must_not(findings2, spec)
                if bad is not None:
                    must_not_fail.append(
                        {
                            "spec": spec,
                            "hit": {"cat": bad.category, "matter": bad.matter, "sum": bad.summary},
                            "scenario": "S2",
                        }
                    )

            passed = not must_miss and not must_not_fail
            all_ok = all_ok and passed
            row = {
                "round": rid,
                "passed": passed,
                "model_version": review.model_version,
                "source_kinds": sorted({f.source_kind for f in findings}),
                "finding_count": len(findings),
                "must_miss": must_miss,
                "must_not_fail": must_not_fail,
                "brief": [
                    {
                        "cat": f.category,
                        "matter": f.matter,
                        "deps": f.departments,
                        "sum": (f.summary or "")[:100],
                    }
                    for f in findings
                    if f.category
                    in {"overlap", "vague", "broken_handoff", "hard_to_assign", "conflict"}
                ][:20],
            }
            results.append(row)
            print(
                f"R{rid:02d} {'PASS' if passed else 'FAIL'} "
                f"findings={len(findings)} model={review.model_version} "
                f"miss={len(must_miss)} bad={len(must_not_fail)}"
            )
            if not passed:
                if must_miss:
                    print("  must_miss:", json.dumps(must_miss, ensure_ascii=False)[:500])
                if must_not_fail:
                    print("  must_not_fail:", json.dumps(must_not_fail, ensure_ascii=False)[:500])

    out_path = OUT / "blind_last_results.json"
    out_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print("========")
    print(f"pass_blind_jingde_20: {all_ok}")
    print(f"detail: {out_path}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
