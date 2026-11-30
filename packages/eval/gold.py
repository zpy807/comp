from __future__ import annotations

import csv
from pathlib import Path


def compare_to_expected(findings: list[dict], expected_csv: Path) -> dict:
    """对照金标 CSV。无框架时 omission（纯框架格子）可不计入必中。"""
    expected_rows = []
    with expected_csv.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            expected_rows.append(row)

        found_categories = {(x.get("category"), x.get("matter", "")) for x in findings}
        hit = []
        miss = []
        for row in expected_rows:
            cat = row["category"]
            # 样例 CSV 第三列字段名是 severity，实际存的是事项标题
            matter = (row.get("matter") or row.get("severity") or "").strip()
            # 模糊项按类别+部门弱匹配
            matched = False
            for f in findings:
                if f.get("category") != cat:
                    continue
                if cat == "vague":
                    depts = f.get("departments") or []
                    if row.get("dept_a") in depts or matter in (f.get("matter") or "") or matter in (f.get("summary") or ""):
                        matched = True
                        break
                elif cat == "overlap":
                    if matter in (f.get("matter") or ""):
                        matched = True
                        break
                elif cat == "broken_handoff":
                    if matter in (f.get("matter") or "") or matter in (f.get("summary") or ""):
                        matched = True
                        break
                elif cat == "omission":
                    if matter in (f.get("matter") or ""):
                        matched = True
                        break
            if matched:
                hit.append(row["finding_id"])
            else:
                miss.append(row["finding_id"])
    return {
        "expected_total": len(expected_rows),
        "hit": hit,
        "miss": miss,
        "hit_count": len(hit),
        "found_total": len(findings),
        "found_categories_sample": list(found_categories)[:20],
    }
