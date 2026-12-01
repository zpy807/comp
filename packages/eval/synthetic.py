from __future__ import annotations

import csv
from pathlib import Path


def compare_synthetic(findings: list[dict], expected_csv: Path) -> dict:
    """
    压力场景打分：
    - must_hit=1：必须命中
    - must_hit=0：命中即算误报（false_positive）
    """
    rows = []
    with expected_csv.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))

    hit_required: list[str] = []
    miss_required: list[str] = []
    false_positive: list[str] = []
    true_negative: list[str] = []

    for row in rows:
        fid = row["finding_id"]
        cat = row["category"]
        matter = (row.get("matter") or row.get("severity") or "").strip()
        must = str(row.get("must_hit", "1")).strip() in {"1", "true", "True", "yes"}
        matched = _match(findings, cat, matter, row)
        if must:
            if matched:
                hit_required.append(fid)
            else:
                miss_required.append(fid)
        else:
            if matched:
                false_positive.append(fid)
            else:
                true_negative.append(fid)

    required_total = len(hit_required) + len(miss_required)
    forbid_total = len(false_positive) + len(true_negative)
    return {
        "required_total": required_total,
        "hit_required": hit_required,
        "miss_required": miss_required,
        "false_positive": false_positive,
        "true_negative": true_negative,
        "recall": (len(hit_required) / required_total) if required_total else 1.0,
        "precision_guard": (len(true_negative) / forbid_total) if forbid_total else 1.0,
        "pass": not miss_required and not false_positive,
        "found_total": len(findings),
    }


def _match(findings: list[dict], cat: str, matter: str, row: dict) -> bool:
    dept_a = (row.get("dept_a") or "").strip()
    dept_b = (row.get("dept_b") or "").strip()
    for f in findings:
        if f.get("category") != cat:
            continue
        fm = f.get("matter") or ""
        fs = f.get("summary") or ""
        depts = f.get("departments") or []
        if cat == "vague":
            if dept_a and dept_a in depts:
                return True
            if matter and (matter in fm or matter in fs):
                return True
            continue
        if cat == "overlap":
            if matter and matter in fm:
                # 负例 S07：采购 vs 财务争主——若命中且部门含财务处则算匹配到禁止项
                if dept_b == "财务处":
                    if "财务处" in depts and "采购中心" in depts:
                        return True
                    continue
                if dept_b and dept_b != dept_a:
                    if dept_a in depts and dept_b in depts:
                        return True
                    # 同部门近义争主（拟制/编制）也算
                    if dept_a and dept_a in depts:
                        return True
                if dept_a and dept_a in depts:
                    return True
            continue
        if cat in {"broken_handoff", "omission", "suspended"}:
            if matter and (matter in fm or matter in fs):
                if dept_a and depts and dept_a not in depts and cat == "suspended":
                    continue
                return True
    return False
