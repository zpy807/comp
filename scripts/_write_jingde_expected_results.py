# -*- coding: utf-8 -*-
"""根据旌德测试职责 Word，写出联审预期结果（JSON + Markdown）。"""

from __future__ import annotations

import json
from pathlib import Path

from docx import Document

ROOT = Path(__file__).resolve().parents[1]


def find_out_dir() -> Path:
    docs = ROOT / "docs"
    cands = [p for p in docs.rglob("*") if p.is_dir() and "职责审查测试材料" in p.name]
    if not cands:
        raise FileNotFoundError("未找到 旌德县_职责审查测试材料 目录")
    return cands[0]


def load_doc_lines(path: Path) -> list[str]:
    doc = Document(str(path))
    return [(p.text or "").strip() for p in doc.paragraphs if (p.text or "").strip()]


def main():
    out_dir = find_out_dir()
    files = {
        "market": "01_县市场监督管理局_职责清单报送稿.docx",
        "housing": "02_县住房和城乡建设局_职责清单报送稿.docx",
        "police": "03_县公安局_职责清单报送稿.docx",
        "agri": "04_县农业农村局_职责清单报送稿.docx",
    }
    for key, name in files.items():
        if not (out_dir / name).exists():
            raise FileNotFoundError(out_dir / name)

    overlap_matter = "对擅自预售商品房的处罚"
    conflict_matter = "对假冒授权品种的处罚"
    coop_matter = "对假冒专利的处罚"

    expected = {
        "meta": {
            "name": "旌德县部门职责报送稿 · 联审预期结果",
            "source_list": "旌德县2025年权责清单/县级权责清单.xlsx",
            "layout_ref": "周口市住建局权责清单动态调整目录（条目列举式）",
            "material_dir": str(out_dir.relative_to(ROOT)).replace("\\", "/"),
            "engine_categories": [
                "overlap",
                "vague",
                "broken_handoff",
                "hard_to_assign",
                "omission",
                "coverage",
                "conflict",
            ],
            "notes": [
                "must_hit：材料本身足以触发，启用对应问题类型规则后应出现",
                "should_hit：依赖已启用的权责清单覆盖规则或冲突类规则，规则未启用时可不出现",
                "must_not_hit：对照样例中不应出现的误报",
                "证据句取自材料正文；联审命中时 summary/证据应能对上关键词",
            ],
        },
        "fixtures": [
            {
                "id": "F01",
                "file": files["market"],
                "department": "县市场监督管理局",
                "planted_issues": ["vague", "overlap", "coverage_gap"],
            },
            {
                "id": "F02",
                "file": files["housing"],
                "department": "县住房和城乡建设局",
                "planted_issues": ["overlap", "vague", "broken_handoff"],
            },
            {
                "id": "F03",
                "file": files["police"],
                "department": "县公安局",
                "planted_issues": [],
                "role": "对照样例（主责/配合规范）",
            },
            {
                "id": "F04",
                "file": files["agri"],
                "department": "县农业农村局",
                "planted_issues": ["conflict", "vague", "hard_to_assign", "coverage_gap"],
            },
        ],
        "scenarios": [
            {
                "id": "S1",
                "name": "市监 + 住建：重叠与模糊",
                "materials": [files["market"], files["housing"]],
                "upload_hint": "分别挂到县市场监督管理局、县住房和城乡建设局后发起联审",
                "must_hit": [
                    {
                        "category": "overlap",
                        "matter": overlap_matter,
                        "departments": ["县市场监督管理局", "县住房和城乡建设局"],
                        "evidence_contains_any": [
                            f"主责开展「{overlap_matter}」",
                            f"主责对「{overlap_matter}」",
                            "双主责",
                            "多家均写主责",
                        ],
                        "why": "两局材料均把该事项写成主责/主办",
                    },
                    {
                        "category": "vague",
                        "department": "县市场监督管理局",
                        "evidence_contains_any": ["有关市场秩序", "相关事项", "配合做好有关专项整治"],
                        "why": "市监材料含空泛职责表述",
                    },
                    {
                        "category": "vague",
                        "department": "县住房和城乡建设局",
                        "evidence_contains_any": ["有关科室配合做好", "配合做好有关建筑市场"],
                        "why": "住建材料含空泛/配合类表述",
                    },
                    {
                        "category": "broken_handoff",
                        "department": "县住房和城乡建设局",
                        "evidence_contains_any": ["呈报", "有关科室配合做好后续工作"],
                        "why": "有呈报/报送，但审批责任写不清",
                    },
                ],
                "should_hit": [
                    {
                        "category": "coverage",
                        "department": "县市场监督管理局",
                        "why": "相对权责清单仅摘录少量事项；需启用权责清单 coverage 规则",
                    },
                    {
                        "category": "coverage",
                        "department": "县住房和城乡建设局",
                        "why": "相对权责清单覆盖不全；需启用权责清单 coverage 规则",
                    },
                ],
                "must_not_hit": [],
            },
            {
                "id": "S2",
                "name": "市监 + 公安：规范配合对照",
                "materials": [files["market"], files["police"]],
                "upload_hint": "分别挂到县市场监督管理局、县公安局后发起联审",
                "must_hit": [
                    {
                        "category": "vague",
                        "department": "县市场监督管理局",
                        "evidence_contains_any": ["有关市场秩序", "配合做好有关专项整治"],
                        "why": "市监侧仍有模糊句",
                    },
                ],
                "should_hit": [
                    {
                        "category": "coverage",
                        "department": "县市场监督管理局",
                        "why": "市监覆盖不全（依赖 coverage 规则）",
                    },
                ],
                "must_not_hit": [
                    {
                        "category": "overlap",
                        "matter": coop_matter,
                        "why": f"公安对「{coop_matter}」写的是市监主责、本局配合，不应判双主责",
                    },
                    {
                        "category": "vague",
                        "department": "县公安局",
                        "why": "公安样例主责表述清楚，不应因「配合」二字误报模糊（配合对象已点名市监）",
                    },
                ],
            },
            {
                "id": "S3",
                "name": "农业农村（可加市监）：冲突与覆盖不足",
                "materials": [files["agri"]],
                "optional_materials": [files["market"]],
                "upload_hint": "农业农村局单独联审；也可再加市监材料做扩展",
                "must_hit": [
                    {
                        "category": "vague",
                        "department": "县农业农村局",
                        "evidence_contains_any": [
                            "有关涉农审批事项由相关部门共同负责",
                            "配合做好相关农业执法工作",
                        ],
                        "why": "空泛共同负责 / 配合做好",
                    },
                    {
                        "category": "hard_to_assign",
                        "department": "县农业农村局",
                        "evidence_contains_any": ["相关部门共同负责"],
                        "why": "写了共同负责但分不清谁主责",
                    },
                ],
                "should_hit": [
                    {
                        "category": "conflict",
                        "matter": conflict_matter,
                        "department": "县农业农村局",
                        "evidence_contains_any": [
                            f"本局主责对「{conflict_matter}」",
                            "不得作为主责部门",
                        ],
                        "why": "同一事项先写本局主责，后又写不得作为主责；依赖冲突类规则是否启用",
                    },
                    {
                        "category": "coverage",
                        "department": "县农业农村局",
                        "why": "相对权责清单覆盖明显不足；需启用 coverage 规则",
                    },
                ],
                "must_not_hit": [],
            },
            {
                "id": "S4",
                "name": "公安单独：干净对照",
                "materials": [files["police"]],
                "upload_hint": "仅挂县公安局材料联审，作误报基线",
                "must_hit": [],
                "should_hit": [],
                "must_not_hit": [
                    {
                        "category": "overlap",
                        "why": "单部门材料不应出现跨部门重叠",
                    },
                    {
                        "category": "vague",
                        "department": "县公安局",
                        "why": "公安样例不应因规范配合句触发模糊",
                    },
                ],
            },
        ],
        "verification_checklist": [
            {
                "step": 1,
                "action": "在组织名录确认已有：县市场监督管理局、县住房和城乡建设局、县公安局、县农业农村局（可从权责清单导入旌德组织）",
            },
            {
                "step": 2,
                "action": "规则管理：启用 vague / overlap / broken_handoff / hard_to_assign；若测覆盖再批量启用对应部门的 coverage 待审规则",
            },
            {
                "step": 3,
                "action": "材料与联审：按场景 S1/S2/S3/S4 上传 Word 到对应部门并创建联审",
            },
            {
                "step": 4,
                "action": "对照本文件 scenarios.*.must_hit / must_not_hit 勾选；should_hit 仅在相关规则已启用时计分",
            },
        ],
        "pass_criteria": {
            "S1": "must_hit 全部出现；overlap 事项名含「擅自预售商品房」且涉及市监+住建",
            "S2": "不对「假冒专利」报 overlap；公安侧无 vague 误报",
            "S3": "至少命中 vague 或 hard_to_assign；若启用 conflict/coverage 则 should_hit 也应出现",
            "S4": "无 overlap；无针对公安的 vague 误报",
        },
    }

    # 附上材料正文快照，便于对证据句
    snapshots = {}
    for key, name in files.items():
        snapshots[name] = load_doc_lines(out_dir / name)
    expected["material_snapshots"] = snapshots

    json_path = out_dir / "expected_results.json"
    json_path.write_text(json.dumps(expected, ensure_ascii=False, indent=2), encoding="utf-8")

    md_lines = [
        "# 旌德县职责审查测试 · 预期结果",
        "",
        f"- 材料目录：`{expected['meta']['material_dir']}`",
        f"- 机器可读：`expected_results.json`",
        "",
        "## 材料一览",
        "",
        "| ID | 文件 | 部门 | 埋点 |",
        "|----|------|------|------|",
    ]
    for f in expected["fixtures"]:
        planted = "、".join(f.get("planted_issues") or ["（对照干净）"]) or "（对照干净）"
        md_lines.append(f"| {f['id']} | `{f['file']}` | {f['department']} | {planted} |")

    md_lines += ["", "## 联审场景与预期", ""]
    for sc in expected["scenarios"]:
        md_lines.append(f"### {sc['id']} {sc['name']}")
        md_lines.append("")
        md_lines.append(f"- 材料：{' + '.join(f'`{m}`' for m in sc['materials'])}")
        if sc.get("optional_materials"):
            md_lines.append(
                "- 可选追加：" + "、".join(f"`{m}`" for m in sc["optional_materials"])
            )
        md_lines.append(f"- 操作：{sc['upload_hint']}")
        md_lines.append("")
        md_lines.append("**必须命中（must_hit）**")
        if not sc["must_hit"]:
            md_lines.append("")
            md_lines.append("- （无）")
        else:
            md_lines.append("")
            for i, hit in enumerate(sc["must_hit"], 1):
                bits = [f"`{hit['category']}`"]
                if hit.get("matter"):
                    bits.append(f"事项「{hit['matter']}」")
                if hit.get("department"):
                    bits.append(f"部门 {hit['department']}")
                if hit.get("departments"):
                    bits.append("部门 " + "、".join(hit["departments"]))
                md_lines.append(f"{i}. {' · '.join(bits)}")
                md_lines.append(f"   - 原因：{hit['why']}")
                if hit.get("evidence_contains_any"):
                    md_lines.append(
                        "   - 证据关键词："
                        + " / ".join(f"「{x}」" for x in hit["evidence_contains_any"])
                    )
        md_lines.append("")
        md_lines.append("**条件命中（should_hit，依赖规则启用）**")
        md_lines.append("")
        if not sc.get("should_hit"):
            md_lines.append("- （无）")
        else:
            for i, hit in enumerate(sc["should_hit"], 1):
                md_lines.append(
                    f"{i}. `{hit['category']}`"
                    + (f" · {hit.get('department','')}" if hit.get("department") else "")
                    + (f" · 「{hit['matter']}」" if hit.get("matter") else "")
                    + f" — {hit['why']}"
                )
        md_lines.append("")
        md_lines.append("**不得误报（must_not_hit）**")
        md_lines.append("")
        if not sc.get("must_not_hit"):
            md_lines.append("- （无）")
        else:
            for i, hit in enumerate(sc["must_not_hit"], 1):
                md_lines.append(
                    f"{i}. 不应出现 `{hit['category']}`"
                    + (f"（{hit.get('department')}）" if hit.get("department") else "")
                    + (f" 事项「{hit['matter']}」" if hit.get("matter") else "")
                    + f" — {hit['why']}"
                )
        md_lines.append("")

    md_lines += [
        "## 通过标准",
        "",
    ]
    for sid, text in expected["pass_criteria"].items():
        md_lines.append(f"- **{sid}**：{text}")
    md_lines += [
        "",
        "## 验证步骤",
        "",
    ]
    for step in expected["verification_checklist"]:
        md_lines.append(f"{step['step']}. {step['action']}")
    md_lines.append("")

    md_path = out_dir / "expected_results.md"
    md_path.write_text("\n".join(md_lines), encoding="utf-8")

    # 同步刷新简要说明
    readme = out_dir / "00_测试说明.txt"
    readme.write_text(
        "\n".join(
            [
                "旌德县 · 部门职责报送稿（Word）测试材料",
                "来源清单：县级权责清单.xlsx",
                "参考版式：周口市住建局权责清单动态调整目录",
                "",
                "生成文件：",
                *[f"  - {name}" for name in files.values()],
                "  - expected_results.json   （机器可读预期）",
                "  - expected_results.md     （人工对账清单）",
                "",
                "建议联审组合：",
                f"  S1) 市监 + 住建  → 重叠「{overlap_matter}」+ 模糊 + 衔接断裂",
                f"  S2) 市监 + 公安  → 公安对「{coop_matter}」规范配合，不应报重叠",
                f"  S3) 农业农村    → 冲突「{conflict_matter}」+ 模糊/难落责 + 覆盖不足",
                "  S4) 公安单独    → 干净对照，查误报",
                "",
                "详细预期见 expected_results.md / expected_results.json",
            ]
        ),
        encoding="utf-8",
    )

    print("OUT", out_dir)
    print("JSON", json_path)
    print("MD", md_path)


if __name__ == "__main__":
    main()
