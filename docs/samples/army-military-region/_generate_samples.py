#!/usr/bin/env python3
"""生成「示例·某陆军军区」职责清单智能审核用输入样例（虚构模拟数据）。"""

from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Cm, Pt
from pptx import Presentation
from pptx.util import Inches, Pt as PptPt
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

ROOT = Path(__file__).resolve().parent
ORG = ROOT / "org"
DUTIES = ROOT / "duties"
GT = ROOT / "ground-truth"

# ---------------------------------------------------------------------------
# 组织与职责数据（全部为模拟示例）
# ---------------------------------------------------------------------------

ORG_NAME = "示例·某陆军军区"

DEPARTMENTS = [
    {
        "code": "CZB",
        "name": "参谋部",
        "kind": "军区机关",
        "parent": ORG_NAME,
        "mission": "组织作战筹划、战备值班、军事训练统筹与机关业务协调。",
    },
    {
        "code": "ZGB",
        "name": "政治工作部",
        "kind": "军区机关",
        "parent": ORG_NAME,
        "mission": "组织党的建设、宣传教育、干部人事与群众工作。",
    },
    {
        "code": "HQB",
        "name": "后勤保障部",
        "kind": "军区机关",
        "parent": ORG_NAME,
        "mission": "组织军需、营房、运输、卫生等后勤保障。",
    },
    {
        "code": "ZBB",
        "name": "装备保障部",
        "kind": "军区机关",
        "parent": ORG_NAME,
        "mission": "组织装备调配、维修保障、器材供应与装备安全管理。",
    },
    {
        "code": "XLJ",
        "name": "训练局",
        "kind": "军区机关",
        "parent": ORG_NAME,
        "mission": "组织部队训练计划、考核评估与训练资源保障协调。",
    },
    {
        "code": "JJZ",
        "name": "纪检监察组",
        "kind": "军区机关",
        "parent": ORG_NAME,
        "mission": "履行纪律检查与监察职责，监督执纪问责。",
    },
    {
        "code": "JGS",
        "name": "机关事务局",
        "kind": "军区机关",
        "parent": ORG_NAME,
        "mission": "保障军区机关日常运行、会议接待与办公区管理。",
    },
]

UNITS = [
    {
        "code": "HCL",
        "name": "示例·云岭合成旅",
        "kind": "下属部队",
        "parent": ORG_NAME,
        "mission": "担负合成作战与战备值班任务（化名单位）。",
    },
    {
        "code": "BZL",
        "name": "示例·清河保障旅",
        "kind": "下属部队",
        "parent": ORG_NAME,
        "mission": "担负区域综合保障任务（化名单位）。",
    },
    {
        "code": "XLD",
        "name": "示例·苍山训练基地",
        "kind": "下属单位",
        "parent": ORG_NAME,
        "mission": "保障驻训演练与教学训练场地（化名单位）。",
    },
]

# 表头统一，便于解析对齐
HEADERS = ["序号", "部门名称", "内设机构", "事项名称", "职责内容", "责任角色", "设定依据（模拟）", "备注"]

# 各部门职责行：故意埋入重叠 / 遗漏 / 含糊 / 衔接断裂
DUTY_ROWS: dict[str, list[list[str]]] = {
    "参谋部": [
        ["1", "参谋部", "作战处", "战备值班组织", "组织军区战备值班体系运行，检查下级值班落实情况。", "主办", "模拟·部门职责依据摘录第3条", ""],
        ["2", "参谋部", "作战处", "年度军事训练计划统筹拟制", "负责统筹拟制军区年度军事训练计划，并下达执行。", "主办", "模拟·部门职责依据摘录第5条", "【故意重叠】"],
        ["3", "参谋部", "情报处", "战场态势综合研判", "汇总分析战场与周边态势信息，提出研判意见。", "主办", "模拟·部门职责依据摘录第6条", ""],
        ["4", "参谋部", "信息保障处", "指挥信息系统运行维护", "组织指挥信息系统日常运行维护与应急处置。", "主办", "模拟·部门职责依据摘录第8条", ""],
        ["5", "参谋部", "综合处", "有关军事工作协调", "配合做好有关军事工作协调事项。", "配合", "模拟·内部惯例", "【故意含糊】"],
        ["6", "参谋部", "作战处", "重大演训方案审批", "对军区重大演训方案进行审核把关并提出审批意见。", "主办", "模拟·部门职责依据摘录第7条", ""],
    ],
    "政治工作部": [
        ["1", "政治工作部", "组织处", "基层党组织建设指导", "指导所属单位基层党组织建设与党员教育管理。", "主办", "模拟·部门职责依据摘录第11条", ""],
        ["2", "政治工作部", "干部处", "干部选拔任用审核", "组织干部选拔任用材料审核与任免建议呈报。", "主办", "模拟·部门职责依据摘录第12条", ""],
        ["3", "政治工作部", "宣传处", "思想政治教育组织", "组织开展主题教育和经常性思想工作。", "主办", "模拟·部门职责依据摘录第13条", ""],
        ["4", "政治工作部", "群工处", "双拥共建协调", "协调军地双拥共建有关活动安排。", "主办", "模拟·部门职责依据摘录第14条", ""],
        ["5", "政治工作部", "秘书处", "配合做好有关工作", "配合做好有关工作。", "配合", "—", "【故意含糊】"],
    ],
    "后勤保障部": [
        ["1", "后勤保障部", "军需处", "被装物资调配", "组织被装物资申领、调配与库存管理。", "主办", "模拟·部门职责依据摘录第21条", ""],
        ["2", "后勤保障部", "营房处", "营房大修项目申报", "组织各单位营房大修项目申报材料汇总，并向上级呈报。", "主办", "模拟·部门职责依据摘录第22条", "【衔接上游：申报有，审批无】"],
        ["3", "后勤保障部", "运输处", "军事交通运输组织", "组织军事交通运输计划拟制与运力调度。", "主办", "模拟·部门职责依据摘录第23条", ""],
        ["4", "后勤保障部", "卫生处", "医疗卫生保障组织", "组织部队医疗卫生保障与疫情防控协调。", "主办", "模拟·部门职责依据摘录第24条", ""],
        ["5", "后勤保障部", "综合处", "有关后勤保障事项", "做好有关后勤保障事项。", "主办", "—", "【故意含糊】"],
        ["6", "后勤保障部", "营房处", "营区供水供电保障", "组织营区供水供电设施运行保障。", "主办", "模拟·部门职责依据摘录第25条", ""],
    ],
    "装备保障部": [
        ["1", "装备保障部", "调配处", "装备调配计划拟制", "拟制年度装备调配计划并组织落实。", "主办", "模拟·部门职责依据摘录第31条", ""],
        ["2", "装备保障部", "维修处", "年度装备维修经费需求申报", "汇总各单位年度装备维修经费需求并向上申报。", "主办", "模拟·部门职责依据摘录第32条", "【衔接上游：申报有，审批无】"],
        ["3", "装备保障部", "器材处", "维修器材供应保障", "组织通用维修器材订购、库存与下发。", "主办", "模拟·部门职责依据摘录第33条", ""],
        ["4", "装备保障部", "安监处", "装备安全管理检查", "组织装备安全管理检查与隐患整改督促。", "主办", "模拟·部门职责依据摘录第34条", ""],
        ["5", "装备保障部", "综合处", "配合做好装备有关工作", "配合做好装备有关工作。", "配合", "—", "【故意含糊】"],
    ],
    "训练局": [
        ["1", "训练局", "计划处", "年度军事训练计划统筹拟制", "负责统筹拟制军区年度军事训练计划，并组织下达。", "主办", "模拟·部门职责依据摘录第41条", "【故意重叠：与参谋部事项2同主责】"],
        ["2", "训练局", "考核处", "军事训练考核组织", "组织军区军事训练考核与成绩评定。", "主办", "模拟·部门职责依据摘录第42条", ""],
        ["3", "训练局", "资源处", "训练场地协调", "协调训练场地、靶场等训练资源保障。", "主办", "模拟·部门职责依据摘录第43条", ""],
        ["4", "训练局", "指导处", "实兵演练指导", "对实兵演练实施业务指导与现场督导。", "主办", "模拟·部门职责依据摘录第44条", ""],
        ["5", "训练局", "综合处", "有关训练工作", "配合做好有关训练工作。", "配合", "—", "【故意含糊】"],
    ],
    "纪检监察组": [
        ["1", "纪检监察组", "监督检查室", "党风廉政日常监督", "对军区机关及所属单位党风廉政建设开展日常监督。", "主办", "模拟·部门职责依据摘录第51条", ""],
        ["2", "纪检监察组", "审查调查室", "违纪线索核查", "对违纪违法线索进行核查并依规处置。", "主办", "模拟·部门职责依据摘录第52条", ""],
        ["3", "纪检监察组", "案管室", "案件监督管理", "对案件办理过程实施监督管理。", "主办", "模拟·部门职责依据摘录第53条", ""],
        ["4", "纪检监察组", "综合室", "配合做好有关监督工作", "配合做好有关监督工作。", "配合", "—", "【故意含糊】"],
    ],
    "机关事务局": [
        ["1", "机关事务局", "办公保障处", "机关办公区日常管理", "负责军区机关办公区物业管理与日常运行保障。", "主办", "模拟·部门职责依据摘录第61条", ""],
        ["2", "机关事务局", "会议接待处", "会议会务保障", "组织军区机关会议会务与接待保障。", "主办", "模拟·部门职责依据摘录第62条", ""],
        ["3", "机关事务局", "车辆管理处", "公务用车调度", "组织机关公务用车调度与维护管理。", "主办", "模拟·部门职责依据摘录第63条", ""],
        ["4", "机关事务局", "综合处", "有关机关事务", "做好有关机关事务工作。", "主办", "—", "【故意含糊】"],
        # 注意：故意不写「营区消防设施维护与演练组织」→ 遗漏
        # 注意：故意不写「营房大修项目审批」「装备维修经费需求审批」→ 衔接断裂
    ],
}

# 标准答案：应存在但无人认领的事项（遗漏）
OMISSIONS = [
    {
        "matter": "营区消防设施维护与演练组织",
        "why": "营区供水供电有人管，但消防设施维护与演练在各部门清单中均未出现主责。",
        "expected_owner_hint": "后勤保障部或机关事务局之一应主办，另一方可协办。",
    },
]

# 标准答案：申报有、审批无
BROKEN_HANDOFFS = [
    {
        "upstream": "后勤保障部 / 营房处 / 营房大修项目申报",
        "missing_downstream": "营房大修项目审批（或审核批复）",
        "why": "有申报无审批，上下游衔接断开。",
    },
    {
        "upstream": "装备保障部 / 维修处 / 年度装备维修经费需求申报",
        "missing_downstream": "年度装备维修经费需求审批（或审核把关）",
        "why": "有申报无审批，上下游衔接断开。",
    },
]


def set_run_font(run, size=11, bold=False):
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.name = "宋体"
    r = run._element
    r.rPr.rFonts.set(qn("w:eastAsia"), "宋体")


def add_para(doc, text, *, size=11, bold=False, center=False):
    p = doc.add_paragraph()
    if center:
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run(text)
    set_run_font(run, size=size, bold=bold)
    return p


def write_docx_table(path: Path, title: str, subtitle: str, rows: list[list[str]]):
    doc = Document()
    section = doc.sections[0]
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    section.left_margin = Cm(1.5)
    section.right_margin = Cm(1.5)

    add_para(doc, title, size=16, bold=True, center=True)
    add_para(doc, subtitle, size=10, center=True)
    add_para(doc, "【模拟示例 · 非真实编制 / 非涉密材料】", size=9, center=True)
    doc.add_paragraph()

    table = doc.add_table(rows=1 + len(rows), cols=len(HEADERS))
    table.style = "Table Grid"
    for i, h in enumerate(HEADERS):
        cell = table.rows[0].cells[i]
        cell.text = ""
        p = cell.paragraphs[0]
        run = p.add_run(h)
        set_run_font(run, size=9, bold=True)
    for r_idx, row in enumerate(rows):
        for c_idx, val in enumerate(row):
            cell = table.rows[r_idx + 1].cells[c_idx]
            cell.text = ""
            p = cell.paragraphs[0]
            run = p.add_run(val)
            set_run_font(run, size=8)

    doc.add_paragraph()
    add_para(doc, "说明：本表仅用于「职责清单智能审核」系统端到端验证，内容均为虚构。", size=9)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))


def write_org_docx(path: Path):
    doc = Document()
    add_para(doc, f"{ORG_NAME} 组织名录（模拟）", size=16, bold=True, center=True)
    add_para(doc, "【模拟示例 · 非真实番号 / 非涉密编制】", size=9, center=True)
    doc.add_paragraph()
    add_para(doc, "一、军区机关部门", size=12, bold=True)
    table = doc.add_table(rows=1 + len(DEPARTMENTS), cols=5)
    table.style = "Table Grid"
    headers = ["编码", "名称", "类型", "隶属", "职能概要（模拟）"]
    for i, h in enumerate(headers):
        cell = table.rows[0].cells[i]
        cell.text = ""
        run = cell.paragraphs[0].add_run(h)
        set_run_font(run, size=9, bold=True)
    for r_idx, d in enumerate(DEPARTMENTS):
        vals = [d["code"], d["name"], d["kind"], d["parent"], d["mission"]]
        for c_idx, val in enumerate(vals):
            cell = table.rows[r_idx + 1].cells[c_idx]
            cell.text = ""
            run = cell.paragraphs[0].add_run(val)
            set_run_font(run, size=8)

    doc.add_paragraph()
    add_para(doc, "二、下属单位（化名）", size=12, bold=True)
    table2 = doc.add_table(rows=1 + len(UNITS), cols=5)
    table2.style = "Table Grid"
    for i, h in enumerate(headers):
        cell = table2.rows[0].cells[i]
        cell.text = ""
        run = cell.paragraphs[0].add_run(h)
        set_run_font(run, size=9, bold=True)
    for r_idx, u in enumerate(UNITS):
        vals = [u["code"], u["name"], u["kind"], u["parent"], u["mission"]]
        for c_idx, val in enumerate(vals):
            cell = table2.rows[r_idx + 1].cells[c_idx]
            cell.text = ""
            run = cell.paragraphs[0].add_run(val)
            set_run_font(run, size=8)

    doc.add_paragraph()
    add_para(
        doc,
        "三、拟报送职责清单的部门：参谋部、政治工作部、后勤保障部、装备保障部、训练局、纪检监察组、机关事务局（共7个）。",
        size=10,
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))


def write_org_csv(path: Path):
    lines = ["编码,名称,类型,隶属,职能概要"]
    for d in DEPARTMENTS + UNITS:
        lines.append(
            f'{d["code"]},{d["name"]},{d["kind"]},{d["parent"]},"{d["mission"]}"'
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def setup_pdf_fonts():
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))


def pdf_styles():
    styles = getSampleStyleSheet()
    styles.add(
        ParagraphStyle(
            name="CNTitle",
            fontName="STSong-Light",
            fontSize=14,
            leading=20,
            alignment=TA_CENTER,
            spaceAfter=8,
        )
    )
    styles.add(
        ParagraphStyle(
            name="CNBody",
            fontName="STSong-Light",
            fontSize=9,
            leading=14,
            alignment=TA_LEFT,
        )
    )
    styles.add(
        ParagraphStyle(
            name="CNSmall",
            fontName="STSong-Light",
            fontSize=8,
            leading=11,
            alignment=TA_CENTER,
        )
    )
    styles.add(
        ParagraphStyle(
            name="CNCell",
            fontName="STSong-Light",
            fontSize=7,
            leading=10,
            alignment=TA_LEFT,
        )
    )
    return styles


def write_pdf_table(path: Path, title: str, subtitle: str, rows: list[list[str]]):
    setup_pdf_fonts()
    styles = pdf_styles()
    doc = SimpleDocTemplate(
        str(path),
        pagesize=A4,
        leftMargin=1.2 * cm,
        rightMargin=1.2 * cm,
        topMargin=1.2 * cm,
        bottomMargin=1.2 * cm,
    )
    story = [
        Paragraph(title, styles["CNTitle"]),
        Paragraph(subtitle, styles["CNSmall"]),
        Paragraph("【模拟示例 · 非真实编制 / 非涉密材料】", styles["CNSmall"]),
        Spacer(1, 8),
    ]
    data = [[Paragraph(h, styles["CNCell"]) for h in HEADERS]]
    for row in rows:
        data.append([Paragraph(str(c), styles["CNCell"]) for c in row])
    col_widths = [1.0 * cm, 2.0 * cm, 2.0 * cm, 3.2 * cm, 5.5 * cm, 1.4 * cm, 2.8 * cm, 1.6 * cm]
    t = Table(data, colWidths=col_widths, repeatRows=1)
    t.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, -1), "STSong-Light"),
                ("BACKGROUND", (0, 0), (-1, 0), colors.Color(0.85, 0.88, 0.92)),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 2),
                ("RIGHTPADDING", (0, 0), (-1, -1), 2),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    story.append(t)
    story.append(Spacer(1, 10))
    story.append(
        Paragraph(
            "说明：本表仅用于职责清单智能审核系统端到端验证，内容均为虚构。",
            styles["CNBody"],
        )
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.build(story)


def write_pptx(path: Path):
    """用 PPT 汇总各部门职责要点，便于多格式解析验证。"""
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)

    # 封面
    slide = prs.slides.add_slide(prs.slide_layouts[6])  # blank
    box = slide.shapes.add_textbox(Inches(0.8), Inches(2.2), Inches(11.5), Inches(2.5))
    tf = box.text_frame
    tf.clear()
    p = tf.paragraphs[0]
    p.text = f"{ORG_NAME} 职责清单摘要（模拟）"
    p.font.size = PptPt(32)
    p.font.bold = True
    p2 = tf.add_paragraph()
    p2.text = "【模拟示例 · 非真实编制 / 非涉密材料】供智能审核端到端验证"
    p2.font.size = PptPt(16)

    # 各部门一页
    for dept, rows in DUTY_ROWS.items():
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        title_box = slide.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(12), Inches(0.6))
        ttf = title_box.text_frame
        ttf.paragraphs[0].text = f"{dept} · 职责清单要点（模拟）"
        ttf.paragraphs[0].font.size = PptPt(22)
        ttf.paragraphs[0].font.bold = True

        # 表格：事项 / 角色 / 内容摘要
        table_rows = 1 + len(rows)
        shape = slide.shapes.add_table(table_rows, 3, Inches(0.5), Inches(1.1), Inches(12.3), Inches(0.4 * table_rows))
        table = shape.table
        table.cell(0, 0).text = "事项名称"
        table.cell(0, 1).text = "责任角色"
        table.cell(0, 2).text = "职责内容"
        for i, row in enumerate(rows):
            table.cell(i + 1, 0).text = row[3]
            table.cell(i + 1, 1).text = row[5]
            table.cell(i + 1, 2).text = row[4]

        note = slide.shapes.add_textbox(Inches(0.5), Inches(6.8), Inches(12), Inches(0.4))
        note.text_frame.paragraphs[0].text = "备注列中的「故意」标记仅存在于 Word/PDF/CSV 完整表；本页为摘要。"
        note.text_frame.paragraphs[0].font.size = PptPt(10)

    # 问题提示页（给人工核对用，也可测系统是否能从摘要里发现）
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    box = slide.shapes.add_textbox(Inches(0.6), Inches(0.4), Inches(12), Inches(6.5))
    tf = box.text_frame
    tf.clear()
    lines = [
        "验证提示（模拟标准答案摘要）",
        "1. 重叠：参谋部、训练局均自称「年度军事训练计划统筹拟制」主办。",
        "2. 遗漏：营区消防设施维护与演练组织 — 各部门均未写主责。",
        "3. 含糊：多处「有关工作」「配合做好」表述。",
        "4. 衔接断裂：营房大修申报、装备维修经费申报有上游无审批下游。",
        "完整标准答案见 ground-truth/ 与 README.md。",
    ]
    for i, line in enumerate(lines):
        if i == 0:
            p = tf.paragraphs[0]
            p.text = line
            p.font.size = PptPt(24)
            p.font.bold = True
        else:
            p = tf.add_paragraph()
            p.text = line
            p.font.size = PptPt(16)
            p.space_before = PptPt(10)

    path.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(path))


def write_master_csv(path: Path):
    lines = [",".join(HEADERS)]
    for dept, rows in DUTY_ROWS.items():
        for row in rows:
            # CSV 简单转义
            escaped = []
            for c in row:
                if "," in c or '"' in c or "\n" in c:
                    escaped.append('"' + c.replace('"', '""') + '"')
                else:
                    escaped.append(c)
            lines.append(",".join(escaped))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_ground_truth_md(path: Path):
    vague = []
    for dept, rows in DUTY_ROWS.items():
        for row in rows:
            if "【故意含糊】" in row[7] or "有关" in row[4] or row[4] in (
                "配合做好有关工作。",
                "做好有关后勤保障事项。",
                "配合做好装备有关工作。",
                "配合做好有关训练工作。",
                "配合做好有关监督工作。",
                "做好有关机关事务工作。",
            ):
                if "【故意含糊】" in row[7] or row[4].startswith("配合做好") or "有关" in row[3] or "有关" in row[4]:
                    vague.append((dept, row[2], row[3], row[4], row[5]))

    # 去重：只保留备注标了故意含糊的，更干净
    vague = []
    for dept, rows in DUTY_ROWS.items():
        for row in rows:
            if "【故意含糊】" in row[7]:
                vague.append((dept, row[2], row[3], row[4], row[5]))

    text = f"""# 标准答案（模拟）— {ORG_NAME} 职责清单审核样例

> 本文件供人眼核对与自动化断言；内容全部为虚构模拟。

## 1. 重叠（同一事项两家都写主办）

| 事项 | 部门A | 部门B | 角色 | 期望系统结论 |
| --- | --- | --- | --- | --- |
| 年度军事训练计划统筹拟制 | 参谋部 / 作战处（序号2） | 训练局 / 计划处（序号1） | 双方均「主办」 | 标为**职责重叠 / 争主** |

## 2. 遗漏（该有人管但无人写）

| 事项 | 说明 | 期望系统结论 |
| --- | --- | --- |
| {OMISSIONS[0]["matter"]} | {OMISSIONS[0]["why"]} | 标为**覆盖遗漏**；提示：{OMISSIONS[0]["expected_owner_hint"]} |

## 3. 表述含糊

| 部门 | 内设机构 | 事项名称 | 职责内容 | 角色 |
| --- | --- | --- | --- | --- |
"""
    for v in vague:
        text += f"| {v[0]} | {v[1]} | {v[2]} | {v[3]} | {v[4]} |\n"

    text += """
期望系统结论：标为**表述不清 / 角色或对象不明**（关键词如「有关工作」「配合做好」）。

## 4. 上下游衔接断裂（有申报无审批）

| 上游（有） | 缺失的下游 | 说明 |
| --- | --- | --- |
"""
    for b in BROKEN_HANDOFFS:
        text += f"| {b['upstream']} | {b['missing_downstream']} | {b['why']} |\n"

    text += """
期望系统结论：标为**审管链条断裂 / 衔接遗漏**。

## 5. 正常对照项（不应误报为主责重叠）

以下事项仅一家主办，可用于假阳性抽查：

- 参谋部：战备值班组织、战场态势综合研判、指挥信息系统运行维护、重大演训方案审批
- 政治工作部：基层党组织建设指导、干部选拔任用审核、思想政治教育组织、双拥共建协调
- 后勤保障部：被装物资调配、军事交通运输组织、医疗卫生保障组织、营区供水供电保障
- 装备保障部：装备调配计划拟制、维修器材供应保障、装备安全管理检查
- 训练局：军事训练考核组织、训练场地协调、实兵演练指导
- 纪检监察组：党风廉政日常监督、违纪线索核查、案件监督管理
- 机关事务局：机关办公区日常管理、会议会务保障、公务用车调度

## 6. 断言用简表（机器可读见同目录 CSV）

见 `expected-findings.csv`。
"""
    path.write_text(text, encoding="utf-8")


def write_expected_findings_csv(path: Path):
    lines = [
        "finding_id,category,severity,dept_a,dept_b,evidence,expected_severity",
        "F01,overlap,年度军事训练计划统筹拟制,参谋部,训练局,双方均写主办,争主/职责重叠",
        "F02,omission,营区消防设施维护与演练组织,,,各部门清单均无主责,覆盖遗漏",
        "F03,vague,有关军事工作协调,参谋部,,职责内容含「有关」「配合做好」,表述不清",
        "F04,vague,配合做好有关工作,政治工作部,,职责内容为「配合做好有关工作。」,表述不清",
        "F05,vague,有关后勤保障事项,后勤保障部,,职责内容为「做好有关后勤保障事项。」,表述不清",
        "F06,vague,配合做好装备有关工作,装备保障部,,含「有关工作」,表述不清",
        "F07,vague,有关训练工作,训练局,,含「有关训练工作」,表述不清",
        "F08,vague,配合做好有关监督工作,纪检监察组,,含「有关监督工作」,表述不清",
        "F09,vague,有关机关事务,机关事务局,,含「有关机关事务」,表述不清",
        "F10,broken_handoff,营房大修项目,后勤保障部,,有申报无审批,衔接断裂",
        "F11,broken_handoff,年度装备维修经费需求,装备保障部,,有申报无审批,衔接断裂",
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_readme(path: Path):
    files_list = """
| 路径 | 格式 | 用途 |
| --- | --- | --- |
| `org/organization-directory.docx` | Word | 组织名录（机关部门 + 下属化名单位） |
| `org/organization-directory.csv` | CSV | 同上，便于程序读入 |
| `duties/参谋部-职责清单.docx` | Word 表格 | 部门职责清单 |
| `duties/政治工作部-职责清单.docx` | Word 表格 | 部门职责清单 |
| `duties/后勤保障部-职责清单.docx` | Word 表格 | 部门职责清单 |
| `duties/装备保障部-职责清单.docx` | Word 表格 | 部门职责清单 |
| `duties/训练局-职责清单.docx` | Word 表格 | 部门职责清单 |
| `duties/纪检监察组-职责清单.docx` | Word 表格 | 部门职责清单 |
| `duties/机关事务局-职责清单.docx` | Word 表格 | 部门职责清单 |
| `duties/军区机关-职责清单合订.pdf` | PDF | 七部门合订本，测 PDF 解析 |
| `duties/军区机关-职责清单摘要.pptx` | PPTX | 各部门一页摘要 + 验证提示页 |
| `ground-truth/all-duties.csv` | CSV | 全部职责行（含备注里的故意标记） |
| `ground-truth/expected-findings.md` | Markdown | 标准答案说明 |
| `ground-truth/expected-findings.csv` | CSV | 期望检出问题清单（可做断言） |
| `_generate_samples.py` | Python | 再生成本套样例的脚本 |
""".strip()

    text = f"""# 示例·某陆军军区 — 职责清单智能审核输入样例

> **模拟示例**。虚构组织与职责，不含真实番号、敏感编制或涉密信息。  
> 用途：端到端验证「上传 → 解析表格 → 查重叠/遗漏/表述不清/衔接断裂 → 出报告」。

## 怎么用

1. **准备组织结构树**：先读 `org/organization-directory.docx`（或 `.csv`），导入为当前场景的组织树节点。
2. **按归属上传职责清单**：上传 `duties/` 下 7 个 `.docx`（每个文件选对应部门节点）；另可用合订 `.pdf`、摘要 `.pptx` 测多格式解析。
3. **跑交叉联审**：勾选七个机关部门材料一起查重叠与遗漏，不要只审单文件。
4. **对照标准答案**：打开 `ground-truth/expected-findings.md` 与 `expected-findings.csv`，核对系统报告是否命中埋点；`all-duties.csv` 可做人眼全表核对。
5. **需要重生成**：在本目录执行 `python3 _generate_samples.py`。

## 组织范围（白话）

- 顶层：`{ORG_NAME}`（虚构军区）。
- 机关部门 7 个：参谋部、政治工作部、后勤保障部、装备保障部、训练局、纪检监察组、机关事务局。
- 下属化名单位 3 个：示例·云岭合成旅、示例·清河保障旅、示例·苍山训练基地（组织树里有，本套样例**未**单独报职责表，留给后续扩展）。

## 文件清单

{files_list}

## 故意埋了哪些问题（标准答案摘要）

### 1. 职责重叠（争主）

- **事项**：年度军事训练计划统筹拟制  
- **谁抢**：参谋部（作战处）和训练局（计划处）都写自己是**主办**  
- **期望**：系统标重叠 / 争主，并能点回两行原文

### 2. 覆盖遗漏

- **事项**：营区消防设施维护与演练组织  
- **现象**：后勤写了供水供电，机关事务写了办公区管理，但**消防设施维护与演练**谁都没写  
- **期望**：覆盖检查标遗漏；可提示后勤或机关事务之一主办

### 3. 表述含糊

下列表述故意写成糊弄话（详情见 `ground-truth`）：

- 「配合做好有关军事工作协调事项」「配合做好有关工作」
- 「做好有关后勤保障事项」「配合做好装备有关工作」
- 「配合做好有关训练工作」「配合做好有关监督工作」「做好有关机关事务工作」

**期望**：标表述不清 / 对象或动作不明。

### 4. 上下游衔接断裂

| 有上游 | 缺下游 |
| --- | --- |
| 后勤保障部：营房大修项目**申报** | 无人写营房大修项目**审批/批复** |
| 装备保障部：年度装备维修经费需求**申报** | 无人写该项经费需求**审批/把关** |

**期望**：标审管链条断裂或衔接遗漏。

## 表头约定（解析对齐）

Word / PDF / CSV 统一为：

`序号 | 部门名称 | 内设机构 | 事项名称 | 职责内容 | 责任角色 | 设定依据（模拟） | 备注`

备注列里的「【故意…】」仅方便出题人核对；**真实业务材料不会有这种标记**。自动化测评应以 `expected-findings.csv` 为准，也可选择忽略备注列。

## 与产品文档的关系

配套阅读仓库同级文档：

- [职责功能 PRD](../../duty-function-prd.md)
- [职责设计说明](../../duty-function-design.md)
- [职责文档索引](../../duty-list-review-prd.md)
"""
    path.write_text(text, encoding="utf-8")


def main():
    ORG.mkdir(parents=True, exist_ok=True)
    DUTIES.mkdir(parents=True, exist_ok=True)
    GT.mkdir(parents=True, exist_ok=True)

    write_org_docx(ORG / "organization-directory.docx")
    write_org_csv(ORG / "organization-directory.csv")

    for dept, rows in DUTY_ROWS.items():
        write_docx_table(
            DUTIES / f"{dept}-职责清单.docx",
            f"{ORG_NAME}{dept}职责清单（模拟）",
            "表格为唯一正文主体 · 供智能审核解析",
            rows,
        )

    # PDF 合订：按部门分块写多表
    setup_pdf_fonts()
    styles = pdf_styles()
    pdf_path = DUTIES / "军区机关-职责清单合订.pdf"
    doc = SimpleDocTemplate(
        str(pdf_path),
        pagesize=A4,
        leftMargin=1.2 * cm,
        rightMargin=1.2 * cm,
        topMargin=1.2 * cm,
        bottomMargin=1.2 * cm,
    )
    story = [
        Paragraph(f"{ORG_NAME} 机关职责清单合订本（模拟）", styles["CNTitle"]),
        Paragraph("【模拟示例 · 非真实编制 / 非涉密材料】", styles["CNSmall"]),
        Spacer(1, 12),
    ]
    col_widths = [1.0 * cm, 2.0 * cm, 2.0 * cm, 3.2 * cm, 5.5 * cm, 1.4 * cm, 2.8 * cm, 1.6 * cm]
    for dept, rows in DUTY_ROWS.items():
        story.append(Paragraph(f"{dept}职责清单", styles["CNTitle"]))
        data = [[Paragraph(h, styles["CNCell"]) for h in HEADERS]]
        for row in rows:
            data.append([Paragraph(str(c), styles["CNCell"]) for c in row])
        t = Table(data, colWidths=col_widths, repeatRows=1)
        t.setStyle(
            TableStyle(
                [
                    ("FONTNAME", (0, 0), (-1, -1), "STSong-Light"),
                    ("BACKGROUND", (0, 0), (-1, 0), colors.Color(0.85, 0.88, 0.92)),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 2),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 2),
                    ("TOPPADDING", (0, 0), (-1, -1), 3),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                ]
            )
        )
        story.append(t)
        story.append(Spacer(1, 14))
    doc.build(story)

    write_pptx(DUTIES / "军区机关-职责清单摘要.pptx")
    write_master_csv(GT / "all-duties.csv")
    write_ground_truth_md(GT / "expected-findings.md")
    write_expected_findings_csv(GT / "expected-findings.csv")
    write_readme(ROOT / "README.md")

    print("Generated under", ROOT)
    for p in sorted(ROOT.rglob("*")):
        if p.is_file():
            print(f"  {p.relative_to(ROOT)}  ({p.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
