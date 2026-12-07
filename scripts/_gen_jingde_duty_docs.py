# -*- coding: utf-8 -*-
"""根据旌德县级权责清单，生成带审查问题的部门职责 Word 测试材料。"""

from __future__ import annotations

import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages"))

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Pt

from ingest.power_list_universal import parse_power_list_path

def _find_jingde_xlsx() -> Path:
    docs = ROOT / "docs"
    # 避免控制台/编码把中文路径写坏：用特征文件名搜索
    cands = [
        p
        for p in docs.rglob("*.xlsx")
        if p.is_file()
        and not p.name.startswith("~$")
        and "权责清单" in p.name
        and "旌德" in "".join(p.parts)
    ]
    if not cands:
        # 再宽松一点：只按文件名
        cands = [
            p
            for p in docs.rglob("*县级权责清单.xlsx")
            if p.is_file() and not p.name.startswith("~$")
        ]
    if not cands:
        raise FileNotFoundError("未找到旌德县级权责清单.xlsx")
    return sorted(cands, key=lambda p: len(str(p)))[0]


XLSX = _find_jingde_xlsx()
OUT_DIR = XLSX.parent.parent / "旌德县_职责审查测试材料"


def _set_run_font(run, *, size=12, bold=False):
    run.bold = bold
    run.font.size = Pt(size)
    run.font.name = "宋体"
    r = run._element
    rPr = r.get_or_add_rPr()
    rFonts = rPr.get_or_add_rFonts()
    rFonts.set(qn("w:eastAsia"), "宋体")


def add_title(doc: Document, text: str, *, size=16, bold=True, center=True):
    p = doc.add_paragraph()
    if center:
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run(text)
    _set_run_font(run, size=size, bold=bold)
    return p


def add_line(doc: Document, text: str, *, size=12, bold=False, indent=False):
    p = doc.add_paragraph()
    if indent:
        p.paragraph_format.first_line_indent = Pt(24)
    run = p.add_run(text)
    _set_run_font(run, size=size, bold=bold)
    return p


def pick_matters(items: list[dict], *, n: int, power_type: str | None = None) -> list[dict]:
    pool = items
    if power_type:
        typed = [i for i in items if (i.get("power_type") or "") == power_type]
        if typed:
            pool = typed
    # 优先短一点的事项名，便于写入职责表述
    ranked = sorted(pool, key=lambda x: len(x.get("matter_title") or ""))
    out = []
    seen = set()
    for it in ranked:
        title = (it.get("matter_title") or "").strip()
        if not title or title in seen:
            continue
        seen.add(title)
        out.append(it)
        if len(out) >= n:
            break
    return out


def write_duty_doc(
    path: Path,
    *,
    dept: str,
    year: str,
    sections: list[dict],
    footer_note: str,
):
    doc = Document()
    add_title(doc, f"{dept}", size=18)
    add_title(doc, f"{year}年部门职责清单（报送稿）", size=16)
    add_title(doc, "（供职责交叉联审测试）", size=12, bold=False)
    add_line(doc, "")
    add_line(doc, "说明：本材料依据县级权责清单事项改写为部门职责表述，仅用于联审功能验证。", size=10)
    add_line(doc, "")

    for sec in sections:
        add_line(doc, sec["heading"], size=14, bold=True)
        for i, line in enumerate(sec["lines"], start=1):
            add_line(doc, f"{i}. {line}", indent=True)
        add_line(doc, "")

    add_line(doc, "附：审查预期（测试标注，正式业务材料中不会出现）", size=11, bold=True)
    add_line(doc, footer_note, size=10)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(path)


def main():
    if not XLSX.exists():
        raise SystemExit(f"找不到清单：{XLSX}")

    parsed = parse_power_list_path(XLSX)
    parents = [i for i in parsed["items"] if not i.get("is_sub_item")]
    by_dept: dict[str, list[dict]] = defaultdict(list)
    for i in parents:
        d = (i.get("department_name") or "").strip()
        if d:
            by_dept[d].append(i)

    # 选几个事项量大、类型丰富的部门
    preferred = [
        "县市场监督管理局",
        "县公安局",
        "县住房和城乡建设局",
        "县农业农村局",
        "县交通运输局",
        "县发展和改革委员会",
    ]
    depts = [d for d in preferred if d in by_dept]
    if len(depts) < 4:
        # 兜底：按数量取前几个
        depts = [d for d, _ in sorted(by_dept.items(), key=lambda x: -len(x[1]))[:5]]

    mkt, police, housing, agri = depts[0], depts[1], depts[2], depts[3]

    mkt_items = by_dept[mkt]
    police_items = by_dept[police]
    housing_items = by_dept[housing]
    agri_items = by_dept[agri]

    # 选可复用事项：行政处罚/许可各若干
    mkt_pen = pick_matters(mkt_items, n=6, power_type="行政处罚")
    mkt_lic = pick_matters(mkt_items, n=3, power_type="行政许可")
    police_pen = pick_matters(police_items, n=5, power_type="行政处罚")
    housing_pen = pick_matters(housing_items, n=5, power_type="行政处罚")
    housing_lic = pick_matters(housing_items, n=3, power_type="行政许可")
    agri_pen = pick_matters(agri_items, n=5, power_type="行政处罚")
    agri_lic = pick_matters(agri_items, n=2, power_type="行政许可")

    # 人为制造「重叠」：同一事项两边都写主责
    overlap_a = (mkt_pen[0]["matter_title"] if mkt_pen else "食品安全违法行为查处")
    # 找一个住建侧事项名，再在市监材料里也写成主责；同时两边共用一个尽量像跨部门的表述
    overlap_shared = "建设工程质量安全监督检查"
    # 若清单里没有完全同名，用住建真实事项 + 市监也写同一句
    if housing_pen:
        overlap_shared = housing_pen[0]["matter_title"]

    # —— 文档1：市场监管局（含模糊、与住建重叠、部分覆盖）——
    write_duty_doc(
        OUT_DIR / f"01_{mkt}_职责清单报送稿.docx",
        dept=mkt,
        year="2025",
        sections=[
            {
                "heading": "一、行政许可与监管职责",
                "lines": [
                    f"本局主责办理「{(mkt_lic[0]['matter_title'] if mkt_lic else '食品经营许可')}」相关审批与后续监管。",
                    f"对「{(mkt_lic[1]['matter_title'] if len(mkt_lic) > 1 else '计量标准器具核准')}」依法实施许可管理。",
                    "负责有关市场秩序和相关事项的综合协调工作。",  # 模糊
                ],
            },
            {
                "heading": "二、行政处罚职责",
                "lines": [
                    f"本局主责对「{mkt_pen[0]['matter_title']}」实施行政处罚。",
                    f"本局主责对「{mkt_pen[1]['matter_title']}」实施行政处罚。" if len(mkt_pen) > 1 else "依法查处市场违法经营行为。",
                    f"本局主责对「{mkt_pen[2]['matter_title']}」实施行政处罚。" if len(mkt_pen) > 2 else "依法查处广告违法行为。",
                    # 故意与住建局重叠：把住建事项写成市监主责
                    f"本局主责开展「{overlap_shared}」并组织查处相关违法行为。",
                    "配合做好有关专项整治等事项。",  # 模糊
                ],
            },
            {
                "heading": "三、其他工作",
                "lines": [
                    "承担县委、县政府交办的其他任务。",
                    # 故意不写部分清单高频事项 → 覆盖缺口（由联审对照权责清单发现）
                ],
            },
        ],
        footer_note=(
            f"预期问题：1）模糊（“有关/相关/配合做好”）；"
            f"2）与{housing}对「{overlap_shared}」双主责重叠；"
            f"3）相对权责清单覆盖不全（仅摘录少量事项）。"
            f"清单样例事项含：{overlap_a}。"
        ),
    )

    # —— 文档2：住建局（含与市监重叠、衔接断裂）——
    write_duty_doc(
        OUT_DIR / f"02_{housing}_职责清单报送稿.docx",
        dept=housing,
        year="2025",
        sections=[
            {
                "heading": "一、行政许可职责",
                "lines": [
                    f"本局主责办理「{(housing_lic[0]['matter_title'] if housing_lic else '建筑工程施工许可证核发')}」。",
                    f"本局主责办理「{(housing_lic[1]['matter_title'] if len(housing_lic) > 1 else '商品房预售许可')}」。",
                    "下级单位呈报建设项目相关材料后，由有关科室配合做好后续工作。",  # 衔接断裂+模糊
                ],
            },
            {
                "heading": "二、行政处罚与监管职责",
                "lines": [
                    f"本局主责对「{overlap_shared}」实施监督检查与处罚。",  # 与市监重叠
                    f"本局主责对「{housing_pen[1]['matter_title']}」实施行政处罚。" if len(housing_pen) > 1 else "依法查处违法建设行为。",
                    f"本局主责对「{housing_pen[2]['matter_title']}」实施行政处罚。" if len(housing_pen) > 2 else "依法查处工程质量违法行为。",
                    "各部门配合做好有关建筑市场监管工作。",  # 模糊、无主责
                ],
            },
        ],
        footer_note=(
            f"预期问题：1）与{mkt}对「{overlap_shared}」双主责重叠；"
            f"2）模糊；3）申报/呈报与审批衔接表述不清。"
        ),
    )

    # —— 文档3：公安局（相对清晰，作对照）——
    write_duty_doc(
        OUT_DIR / f"03_{police}_职责清单报送稿.docx",
        dept=police,
        year="2025",
        sections=[
            {
                "heading": "一、治安与行政处罚职责",
                "lines": [
                    f"本局主责对「{police_pen[0]['matter_title']}」实施行政处罚。" if police_pen else "本局主责查处违反治安管理行为。",
                    f"本局主责对「{police_pen[1]['matter_title']}」实施行政处罚。" if len(police_pen) > 1 else "本局主责管理户政业务。",
                    f"本局主责对「{police_pen[2]['matter_title']}」实施行政处罚。" if len(police_pen) > 2 else "本局主责道路交通安全执法。",
                    f"本局主责对「{police_pen[3]['matter_title']}」实施行政处罚。" if len(police_pen) > 3 else "本局主责消防监督检查相关执法。",
                ],
            },
            {
                "heading": "二、协同事项",
                "lines": [
                    f"对涉及市场监管领域的「{(mkt_pen[0]['matter_title'] if mkt_pen else '食品安全')}」案件，由{mkt}主责查处，本局配合提供必要警务保障。",  # 正确：配合而非主责
                    "承担县委、县政府交办的其他任务。",
                ],
            },
        ],
        footer_note="预期问题：较少；作为对照样例（主责/配合表述相对规范）。",
    )

    # —— 文档4：农业农村局（遗漏主责、冲突口径）——
    conflict_matter = agri_pen[0]["matter_title"] if agri_pen else "农药经营违法行为查处"
    write_duty_doc(
        OUT_DIR / f"04_{agri}_职责清单报送稿.docx",
        dept=agri,
        year="2025",
        sections=[
            {
                "heading": "一、行政许可职责",
                "lines": [
                    f"本局主责办理「{(agri_lic[0]['matter_title'] if agri_lic else '拖拉机和联合收割机登记')}」。",
                    "有关涉农审批事项由相关部门共同负责。",  # 模糊 + 难定责
                ],
            },
            {
                "heading": "二、行政处罚职责",
                "lines": [
                    f"本局主责对「{conflict_matter}」实施行政处罚。",
                    # 冲突：同一事项后面又写不得由本局主责 / 或改成配合
                    f"「{conflict_matter}」由乡镇综合执法机构主责，本局不得作为主责部门。",
                    f"本局主责对「{agri_pen[1]['matter_title']}」实施行政处罚。" if len(agri_pen) > 1 else "依法查处农产品质量安全违法行为。",
                    "配合做好相关农业执法工作。",  # 模糊
                ],
            },
            {
                "heading": "三、其他",
                "lines": [
                    # 故意大段缺失清单事项 → 覆盖不足
                    "负责本系统内部事务管理。",
                ],
            },
        ],
        footer_note=(
            f"预期问题：1）对「{conflict_matter}」主责与不得主责冲突；"
            f"2）模糊/难定责；3）相对权责清单覆盖明显不足。"
        ),
    )

    # 清单对照说明（txt，方便测试人员）
    readme = OUT_DIR / "00_测试说明.txt"
    lines = [
        "旌德县 · 部门职责报送稿（Word）测试材料",
        f"来源清单：{XLSX.name}",
        f"参考版式：周口市住建局权责清单动态调整目录（条目列举式）",
        "",
        "生成文件：",
    ]
    for p in sorted(OUT_DIR.glob("*.docx")):
        lines.append(f"  - {p.name}")
    lines += [
        "",
        "建议联审组合：",
        f"  1) {mkt} + {housing}  → 重点看重叠「{overlap_shared}」、模糊表述",
        f"  2) {mkt} + {police}   → 对照规范配合写法",
        f"  3) {agri} 单独/与{mkt} → 看冲突、覆盖不足",
        "",
        "部门事项规模（清单主项）：",
    ]
    for d in (mkt, housing, police, agri):
        types = Counter((i.get("power_type") or "") for i in by_dept[d])
        lines.append(f"  - {d}: {len(by_dept[d])} 项；类型分布 {dict(types.most_common(5))}")
    readme.write_text("\n".join(lines), encoding="utf-8")

    # 同步写出预期结果（供联审对账）
    try:
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "write_jingde_expected",
            ROOT / "scripts" / "_write_jingde_expected_results.py",
        )
        mod = importlib.util.module_from_spec(spec)
        assert spec and spec.loader
        spec.loader.exec_module(mod)
        mod.main()
    except Exception as exc:  # noqa: BLE001
        print("WARN expected_results:", exc)

    print("OUT_DIR", OUT_DIR)
    for p in sorted(OUT_DIR.glob("*")):
        print(" ", p.name, p.stat().st_size if p.is_file() else "")


if __name__ == "__main__":
    main()
