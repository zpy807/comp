# -*- coding: utf-8 -*-
"""把 batch_16 三份材料入库并开一次联审，供网页报告审核联调。"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages"))

os.environ.setdefault("DUTY_LLM_ENABLED", "1")
os.environ.setdefault("DUTY_AUDIT_AGENT_MODE", "agent")
os.environ.setdefault("DUTY_HARD_RULE_ASSIST", "0")
os.environ.setdefault("DUTY_HARD_RULE_FALLBACK", "0")
if os.getenv("DEEPSEEK_API_KEY") and not os.getenv("DUTY_LLM_API_KEY"):
    os.environ["DUTY_LLM_API_KEY"] = os.environ["DEEPSEEK_API_KEY"]
    os.environ.setdefault("DUTY_LLM_BASE_URL", "https://api.deepseek.com/v1")
    os.environ.setdefault("DUTY_LLM_MODEL", "deepseek-chat")

BATCH = ROOT / "docs" / "职责清单_实验数据" / "旌德县_职责审查测试材料" / "test" / "batch_16"
RULE_PACK = ROOT / "rules" / "v1_structural.yaml"


def main() -> int:
    from common.adapters import LocalFileStore
    from common.models import AuditReview, make_session_factory
    from ingest.duty_parser import DutyParserDispatcher
    from ingest.service import IngestService
    from orchestrator.pipeline import AuditPipeline
    from org.service import OrgService

    expected = json.loads((BATCH / "expected.json").read_text(encoding="utf-8"))
    file_dept = {fx["file"]: fx["department"] for fx in expected["fixtures"]}
    departments = list(dict.fromkeys(file_dept.values()))

    db = ROOT / "data" / "duty_platform.db"
    SessionLocal = make_session_factory(f"sqlite:///{db.as_posix()}")
    file_store = LocalFileStore(ROOT / "data" / "files")

    with SessionLocal() as session:
        org = OrgService(session)
        scene = org.ensure_scene("web-demo", "网页联调（旌德样例）")
        root = (
            session.query(__import__("common.models", fromlist=["OrgNode"]).OrgNode)
            .filter_by(scene_id=scene.id, level_type="root", enabled=True)
            .order_by(__import__("common.models", fromlist=["OrgNode"]).OrgNode.id)
            .first()
        )
        from common.models import OrgNode

        if root is None:
            root = org.create_node(scene.code, code="root", name="网页联调根", level_type="root")
            session.flush()
        existing = {
            n.name: n for n in session.query(OrgNode).filter_by(scene_id=scene.id, enabled=True).all()
        }
        for d in departments:
            if d not in existing:
                existing[d] = org.create_node(
                    scene.code,
                    code=f"n-{abs(hash(d)) % 10_000_000}",
                    name=d,
                    level_type="department",
                    parent_id=root.id,
                )
        session.flush()

        ingest = IngestService(session, DutyParserDispatcher(), file_store)
        material_ids = []
        for fname, dept in file_dept.items():
            material, items, warnings, _ = ingest.ingest_for_org_node(
                scene_id=scene.id,
                scene_code=scene.code,
                org_node_id=int(existing[dept].id),
                path=BATCH / fname,
                actor="web-seed",
                replace=True,
            )
            session.flush()
            material_ids.append(int(material.id))
            print(f"ingested {fname} -> {dept} items={len(items)} warn={warnings}")

        review = AuditReview(
            scene_id=scene.id,
            name="网页联调-batch16三类型组合",
            material_ids=material_ids,
            status="ready",
        )
        session.add(review)
        session.flush()
        pipe = AuditPipeline(session, RULE_PACK)
        findings = pipe.run_review(review.id, actor="web-seed")
        session.commit()
        print(
            json.dumps(
                {
                    "scene_code": scene.code,
                    "review_id": review.id,
                    "finding_count": len(findings),
                    "model_version": review.model_version,
                    "categories": sorted({f.category for f in findings}),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
