# -*- coding: utf-8 -*-
"""生成与具体地区无关的职责联审合成材料（段落式 Word）。"""

from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Pt

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "samples" / "synthetic-duty-review"


def _font(run, *, size=12, bold=False):
    run.bold = bold
    run.font.size = Pt(size)
    run.font.name = "宋体"
    rPr = run._element.get_or_add_rPr()
    rFonts = rPr.get_or_add_rFonts()
    rFonts.set(qn("w:eastAsia"), "宋体")


def add_title(doc, text, *, size=16, bold=True):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run(text)
    _font(run, size=size, bold=bold)


def add_line(doc, text, *, size=12, bold=False):
    p = doc.add_paragraph()
    run = p.add_run(text)
    _font(run, size=size, bold=bold)


def write_doc(path: Path, dept: str, sections: list[dict], note: str):
    doc = Document()
    add_title(doc, dept, size=18)
    add_title(doc, "部门职责清单（报送稿·合成测试）", size=14)
    add_line(doc, "说明：本材料为算法联调合成数据，不对应真实区划。", size=10)
    add_line(doc, "")
    for sec in sections:
        add_line(doc, sec["heading"], size=13, bold=True)
        for i, line in enumerate(sec["lines"], start=1):
            add_line(doc, f"{i}. {line}")
        add_line(doc, "")
    add_line(doc, "附：审查预期（测试标注）", size=11, bold=True)
    add_line(doc, note, size=10)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(path)


def main():
    OUT.mkdir(parents=True, exist_ok=True)

    # 甲局：模糊 + 与乙局双主责
    write_doc(
        OUT / "01_县甲局_职责清单报送稿.docx",
        "县甲局",
        [
            {
                "heading": "一、许可与监管",
                "lines": [
                    "本局主责办理「示例许可甲」相关审批与后续监管。",
                    "负责有关市场秩序和相关事项的综合协调工作。",
                ],
            },
            {
                "heading": "二、处罚",
                "lines": [
                    "本局主责对「对共享事项甲的处罚」实施行政处罚。",
                    "本局主责开展「对双主责争管事项的处罚」并组织查处相关违法行为。",
                    "配合做好有关专项整治等事项。",
                ],
            },
            {
                "heading": "三、其他",
                "lines": [
                    "承担县委、县政府交办的其他任务。",
                ],
            },
        ],
        "预期：模糊；与县乙局对「对双主责争管事项的处罚」重叠；交办其他任务不应当难定责。",
    )

    # 乙局：重叠 + 模糊 + 呈报无审批
    write_doc(
        OUT / "02_县乙局_职责清单报送稿.docx",
        "县乙局",
        [
            {
                "heading": "一、许可",
                "lines": [
                    "本局主责办理「示例许可乙」。",
                    "下级单位呈报建设项目相关材料后，由有关科室配合做好后续工作。",
                ],
            },
            {
                "heading": "二、处罚与监管",
                "lines": [
                    "本局主责对「对双主责争管事项的处罚」实施监督检查与处罚。",
                    "本局主责对「对乙局专属事项的处罚」实施行政处罚。",
                    "各部门配合做好有关建筑市场监管工作。",
                ],
            },
        ],
        "预期：与甲局重叠；模糊；呈报衔接断裂。",
    )

    # 丙局：规范配合对照（干净）
    write_doc(
        OUT / "03_县丙局_职责清单报送稿.docx",
        "县丙局",
        [
            {
                "heading": "一、处罚",
                "lines": [
                    "本局主责对「对丙局专属事项一的处罚」实施行政处罚。",
                    "本局主责对「对丙局专属事项二的处罚」实施行政处罚。",
                ],
            },
            {
                "heading": "二、协同",
                "lines": [
                    "对涉及甲局领域的「对共享事项甲的处罚」案件，由县甲局主责查处，本局配合提供必要保障。",
                    "承担县委、县政府交办的其他任务。",
                ],
            },
        ],
        "预期：较少；规范配合不应报重叠/模糊。",
    )

    # 丁局：冲突 + 难定责 + 模糊
    write_doc(
        OUT / "04_县丁局_职责清单报送稿.docx",
        "县丁局",
        [
            {
                "heading": "一、许可",
                "lines": [
                    "本局主责办理「示例许可丁」。",
                    "有关涉农审批事项由相关部门共同负责。",
                ],
            },
            {
                "heading": "二、处罚",
                "lines": [
                    "本局主责对「对口径冲突事项的处罚」实施行政处罚。",
                    "「对口径冲突事项的处罚」由乡镇综合执法机构主责，本局不得作为主责部门。",
                    "本局主责对「对丁局专属事项的处罚」实施行政处罚。",
                    "配合做好相关农业执法工作。",
                ],
            },
        ],
        "预期：冲突；模糊/难定责；覆盖不足。",
    )

    print(f"wrote fixtures to {OUT}")


if __name__ == "__main__":
    main()
