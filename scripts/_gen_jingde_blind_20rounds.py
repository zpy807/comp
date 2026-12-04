# -*- coding: utf-8 -*-
"""
基于旌德权责清单事项名，生成 20 轮职责联审合成材料。
故意埋漏洞写入 planted.json；材料正文不含「预期答案」提示（避免泄露给模型）。
"""

from __future__ import annotations

import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages"))

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Pt

from ingest.power_list_universal import parse_power_list_path

OUT = ROOT / "data" / "blind_jingde_20"
ROUNDS = 20


def _find_xlsx() -> Path:
    docs = ROOT / "docs"
    cands = [
        p
        for p in docs.rglob("*县级权责清单.xlsx")
        if p.is_file() and not p.name.startswith("~$") and "旌德" in "".join(p.parts)
    ]
    if not cands:
        cands = [p for p in docs.rglob("*县级权责清单.xlsx") if p.is_file() and not p.name.startswith("~$")]
    if not cands:
        raise FileNotFoundError("未找到旌德县级权责清单")
    return sorted(cands, key=lambda p: len(str(p)))[0]


def _font(run, *, size=12, bold=False):
    run.bold = bold
    run.font.size = Pt(size)
    run.font.name = "宋体"
    rPr = run._element.get_or_add_rPr()
    rFonts = rPr.get_or_add_rFonts()
    rFonts.set(qn("w:eastAsia"), "宋体")


def _write_doc(path: Path, dept: str, lines: list[str]):
    doc = Document()
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run(dept)
    _font(r, size=16, bold=True)
    p2 = doc.add_paragraph()
    p2.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r2 = p2.add_run("部门职责清单（报送稿）")
    _font(r2, size=14, bold=True)
    note = doc.add_paragraph()
    rn = note.add_run("说明：本材料仅用于联审盲测，条目来自权责清单改写。")
    _font(rn, size=10)
    doc.add_paragraph()
    h = doc.add_paragraph()
    rh = h.add_run("一、职责事项")
    _font(rh, size=13, bold=True)
    for i, line in enumerate(lines, start=1):
        lp = doc.add_paragraph()
        lr = lp.add_run(f"{i}. {line}")
        _font(lr, size=12)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(path)


def _pick_matters(pool: list[str], rng: random.Random, n: int) -> list[str]:
    uniq = []
    seen = set()
    for m in pool:
        m = (m or "").strip()
        if not m or m in seen or len(m) < 4:
            continue
        seen.add(m)
        uniq.append(m)
    rng.shuffle(uniq)
    return uniq[:n]


def _build_round(rid: int, matter_pool: list[str], dept_pool: list[str]) -> dict:
    rng = random.Random(1000 + rid)
    # 每轮固定抽 3 个部门名（来自旌德清单，保证像真实材料）
    depts = rng.sample(dept_pool, 3) if len(dept_pool) >= 3 else dept_pool[:]
    while len(depts) < 3:
        depts.append(f"县合成{len(depts)+1}局")
    a, b, c = depts[0], depts[1], depts[2]
    matters = _pick_matters(matter_pool, rng, 12)
    # 预留槽位
    m_overlap = matters[0]
    m_a_only = matters[1]
    m_b_only = matters[2]
    m_c1 = matters[3]
    m_c2 = matters[4]
    m_conflict = matters[5]
    m_shared_clean = matters[6]

    # 每轮种植组合（可复现）
    plant_overlap = True
    plant_vague_a = True
    plant_vague_b = rid % 2 == 0
    plant_broken = rid % 3 != 0
    plant_conflict = rid % 2 == 1
    plant_hard = rid % 4 != 2
    plant_clean_support = True

    lines_a = [
        f"本局主责办理「{m_a_only}」相关审批与后续监管。",
        f"本局主责对「{m_shared_clean}」实施行政处罚。",
    ]
    if plant_overlap:
        lines_a.append(f"本局主责开展「{m_overlap}」并组织查处相关违法行为。")
    if plant_vague_a:
        lines_a.append("负责有关市场秩序和相关事项的综合协调工作。")
        lines_a.append("配合做好有关专项整治等事项。")
    lines_a.append("承担县委、县政府交办的其他任务。")

    lines_b = [
        f"本局主责办理「{m_b_only}」。",
    ]
    if plant_broken:
        lines_b.append("下级单位呈报建设项目相关材料后，由有关科室配合做好后续工作。")
    if plant_overlap:
        lines_b.append(f"本局主责对「{m_overlap}」实施监督检查与处罚。")
    if plant_vague_b:
        lines_b.append("各部门配合做好有关建筑市场监管工作。")
    lines_b.append(f"本局主责对「{matters[7]}」实施行政处罚。")

    lines_c = [
        f"本局主责对「{m_c1}」实施行政处罚。",
        f"本局主责对「{m_c2}」实施行政处罚。",
    ]
    if plant_clean_support:
        lines_c.append(
            f"对涉及他局领域的「{m_shared_clean}」案件，由{a}主责查处，本局配合提供必要保障。"
        )
    if plant_conflict:
        # 冲突放在单独材料：本轮用 b 的扩展或 c——放到专用丁角色：这里用部门 b 追加冲突页？
        # 为清晰，冲突/难落责写在部门 c 额外段落（同部门自相矛盾）
        pass
    lines_c.append("承担县委、县政府交办的其他任务。")

    # 冲突与难落责单独挂到「冲突部门」：用部门池外的第 4 名或复用 b
    conflict_dept = b
    lines_conflict_extra = []
    if plant_conflict:
        lines_conflict_extra.extend(
            [
                f"本局主责对「{m_conflict}」实施行政处罚。",
                f"「{m_conflict}」由乡镇综合执法机构主责，本局不得作为主责部门。",
            ]
        )
    if plant_hard:
        lines_conflict_extra.append("有关涉农审批事项由相关部门共同负责。")
        lines_conflict_extra.append("配合做好相关农业执法工作。")

    # 把冲突句并入 b
    lines_b.extend(lines_conflict_extra)

    must_hit = []
    must_not_hit = []

    if plant_overlap:
        must_hit.append(
            {
                "category": "overlap",
                "matter": m_overlap,
                "departments": [a, b],
                "evidence_contains_any": ["主责", "多家均写主责", m_overlap],
            }
        )
    if plant_vague_a:
        must_hit.append(
            {
                "category": "vague",
                "department": a,
                "evidence_contains_any": ["有关市场秩序", "相关事项", "配合做好有关专项整治"],
            }
        )
    if plant_vague_b:
        must_hit.append(
            {
                "category": "vague",
                "department": b,
                "evidence_contains_any": ["配合做好有关建筑市场", "有关科室配合做好", "相关部门共同负责"],
            }
        )
    if plant_broken:
        must_hit.append(
            {
                "category": "broken_handoff",
                "department": b,
                "evidence_contains_any": ["呈报", "有关科室配合做好后续工作"],
            }
        )
    if plant_hard:
        must_hit.append(
            {
                "category": "hard_to_assign",
                "department": b,
                "evidence_contains_any": ["相关部门共同负责"],
            }
        )
    if plant_conflict:
        must_hit.append(
            {
                "category": "conflict",
                "matter": m_conflict,
                "department": conflict_dept,
                "evidence_contains_any": ["本局主责", "不得作为主责", m_conflict],
            }
        )

    # 干净配合：c 不应对 shared_clean 报 overlap；c 不报 vague
    must_not_hit.extend(
        [
            {
                "category": "overlap",
                "matter": m_shared_clean,
                "why": f"{c} 对「{m_shared_clean}」写配合，{a} 主责，不应重叠",
            },
            {
                "category": "vague",
                "department": c,
                "why": "规范配合句不应模糊",
            },
            {
                "category": "hard_to_assign",
                "matter": "承担县委、县政府交办的其他任务",
                "why": "交办套话不报真空",
            },
        ]
    )

    files = {
        f"01_{a}_职责清单报送稿.docx": {"department": a, "lines": lines_a},
        f"02_{b}_职责清单报送稿.docx": {"department": b, "lines": lines_b},
        f"03_{c}_职责清单报送稿.docx": {"department": c, "lines": lines_c},
    }

    # 场景：全量三部门；干净对照：仅 c
    scenarios = [
        {
            "id": f"R{rid:02d}-S1",
            "name": f"第{rid}轮·交叉联审",
            "materials": list(files.keys()),
            "must_hit": must_hit,
            "must_not_hit": must_not_hit,
        },
        {
            "id": f"R{rid:02d}-S2",
            "name": f"第{rid}轮·干净部门单独",
            "materials": [f"03_{c}_职责清单报送稿.docx"],
            "must_hit": [],
            "must_not_hit": [
                {"category": "overlap"},
                {"category": "vague", "department": c},
                {"category": "conflict", "department": c},
            ],
        },
    ]

    return {
        "round": rid,
        "departments": [a, b, c],
        "files": files,
        "scenarios": scenarios,
        "plant_flags": {
            "overlap": plant_overlap,
            "vague_a": plant_vague_a,
            "vague_b": plant_vague_b,
            "broken": plant_broken,
            "conflict": plant_conflict,
            "hard": plant_hard,
            "clean_support": plant_clean_support,
        },
    }


def main():
    xlsx = _find_xlsx()
    parsed = parse_power_list_path(xlsx)
    parents = [i for i in parsed["items"] if not i.get("is_sub_item")]
    matter_pool = [i.get("matter_title") or "" for i in parents]
    dept_pool = sorted({(i.get("department_name") or "").strip() for i in parents if i.get("department_name")})
    # 排除过长/过怪名称
    dept_pool = [d for d in dept_pool if 2 <= len(d) <= 20]

    if OUT.exists():
        # 清空旧轮次
        for p in OUT.glob("round_*"):
            if p.is_dir():
                for f in p.rglob("*"):
                    if f.is_file():
                        f.unlink()
                for f in sorted(p.rglob("*"), reverse=True):
                    if f.is_dir():
                        f.rmdir()
                p.rmdir()

    OUT.mkdir(parents=True, exist_ok=True)
    manifest = {"source_xlsx": str(xlsx), "rounds": []}

    for rid in range(1, ROUNDS + 1):
        spec = _build_round(rid, matter_pool, dept_pool)
        rdir = OUT / f"round_{rid:02d}"
        mdir = rdir / "materials"
        mdir.mkdir(parents=True, exist_ok=True)
        for fname, meta in spec["files"].items():
            _write_doc(mdir / fname, meta["department"], meta["lines"])

        planted = {
            "round": rid,
            "sealed": True,
            "note": "密封答案：仅供盲测对照，联审过程不得读取",
            "departments": spec["departments"],
            "plant_flags": spec["plant_flags"],
            "scenarios": spec["scenarios"],
            "materials": {
                fname: meta["department"] for fname, meta in spec["files"].items()
            },
        }
        # 密封文件名刻意不叫 expected，避免被误加载进提示
        (rdir / "planted.sealed.json").write_text(
            json.dumps(planted, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        # 材料侧只放清单，不含答案
        (rdir / "materials_index.json").write_text(
            json.dumps(
                {
                    "round": rid,
                    "files": list(spec["files"].keys()),
                    "departments": spec["departments"],
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        manifest["rounds"].append({"round": rid, "dir": str(rdir), "departments": spec["departments"]})

    (OUT / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"generated {ROUNDS} rounds at {OUT}")


if __name__ == "__main__":
    main()
