#!/usr/bin/env python3
"""陆军样例竖切：名录导入 → 职责入库 → 无框架互核 → 报告 → 对照金标。"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages"))

from common.adapters import LocalFileStore
from common.models import AuditBatch, make_session_factory
from eval.gold import compare_to_expected
from ingest.csv_parser import CsvDutyParser
from ingest.service import IngestService
from orchestrator.pipeline import AuditPipeline
from org.service import OrgService
from report.builder import ReportBuilder

SAMPLE = ROOT / "docs" / "samples" / "army-military-region"
ORG_CSV = SAMPLE / "org" / "organization-directory.csv"
DUTIES_CSV = SAMPLE / "ground-truth" / "all-duties.csv"
EXPECTED = SAMPLE / "ground-truth" / "expected-findings.csv"
RULE_PACK = ROOT / "rules" / "v1_structural.yaml"
DATA = ROOT / "data"
OUT = DATA / "reports"


def main() -> int:
    DATA.mkdir(exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    db_path = DATA / "duty_platform_slice.db"
    if db_path.exists():
        try:
            db_path.unlink()
        except PermissionError:
            db_path = DATA / f"duty_platform_slice_{os.getpid()}.db"

    SessionLocal = make_session_factory(f"sqlite:///{db_path.as_posix()}")
    with SessionLocal() as session:
        org = OrgService(session)
        # 步骤1：场景 + 名录（明确不挂框架）
        scene = org.ensure_scene(
            "army-military-region",
            "示例·某陆军军区",
            framework_mounted=False,
        )
        dept_count = org.import_directory_csv(scene, ORG_CSV)

        batch = AuditBatch(
            scene_id=scene.id,
            name="陆军样例-无框架互核",
            framework_mounted=False,
            rule_pack_version="v1",
        )
        session.add(batch)
        session.flush()

        # 步骤2：接入拆条
        ingest = IngestService(session, CsvDutyParser(), LocalFileStore(DATA / "files"))
        material, items, warnings, _diff = ingest.ingest_file(
            scene_id=scene.id,
            scene_code=scene.code,
            batch_id=batch.id,
            path=DUTIES_CSV,
        )

        # 步骤3：无框架互核
        pipeline = AuditPipeline(session, RULE_PACK)
        findings = pipeline.run_batch(batch.id)

        # 步骤4：报告
        report = ReportBuilder(session).build_markdown(batch.id)
        report_path = OUT / f"batch_{batch.id}_report.md"
        report_path.write_text(report, encoding="utf-8")

        finding_dicts = [
            {
                "category": f.category,
                "matter": f.matter,
                "summary": f.summary,
                "departments": list(f.departments or []),
            }
            for f in findings
        ]
        score = compare_to_expected(finding_dicts, EXPECTED)
        # 无框架时 F02 覆盖遗漏允许未命中
        required_miss_ok = set(score["miss"]) <= {"F02"}
        summary = {
            "scene": "army-military-region",
            "framework_mounted": False,
            "departments": dept_count,
            "material": material.filename,
            "items": len(items),
            "warnings": warnings,
            "findings": len(findings),
            "finding_categories": sorted({f.category for f in findings}),
            "report_path": str(report_path),
            "gold": score,
            "pass_no_framework_slice": required_miss_ok
            and "F01" in score["hit"]
            and "F10" in score["hit"]
            and "F11" in score["hit"],
        }
        session.commit()

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["pass_no_framework_slice"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
