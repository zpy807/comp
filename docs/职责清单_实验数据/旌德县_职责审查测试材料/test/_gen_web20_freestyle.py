# -*- coding: utf-8 -*-
"""
另造 20 批联审材料：不读旌德权责清单 xlsx。
写法参考网上公开的部门职责/边界清单口吻（东平市监边界、苍溪市监责任清单、
冠县住建主要职责、贡觉/拉萨应急三定等），条目随手编造，专埋测试题。

目录：web_b01 … web_b20（不影响 batch_* / r*_b*）
"""

from __future__ import annotations

import json
from pathlib import Path

from _gen_lib import (
    ROOT,
    clear_batch_dir,
    dump_expected,
    engine_categories,
    hit,
    write_docx_v2,
)

# 虚构县域前缀，避免绑死某一真实县全套清单
COUNTY = "清河县"


def d(name: str) -> str:
    """部门全称。"""
    return f"{COUNTY}{name}"


def short(name: str) -> str:
    return d(name)


SOURCES = [
    "东平县市场监管局与县直部门职责边界公告（公开网页写法）",
    "苍溪县市场监督管理局责任清单（三定条目口吻）",
    "冠县住房和城乡建设局主要职责（公开网页）",
    "贡觉县/拉萨市应急管理局三定职责分工表述",
]


def build(bid: str, difficulty: str, focus: str, name: str, fixtures, scenario) -> dict:
    """只写金标；Word 须已由调用方写好，勿再清目录。"""
    batch_dir = ROOT / bid
    payload = {
        "fixtures": fixtures,
        "scenario": scenario,
        "meta": {
            "batch_id": bid,
            "name": name,
            "difficulty": difficulty,
            "focus": focus,
            "source_list": "web-freestyle（非旌德权责清单）",
            "style_refs": SOURCES,
            "material_dir": f"docs/职责清单_实验数据/旌德县_职责审查测试材料/test/{bid}",
            "engine_categories": engine_categories(),
        },
    }
    dump_expected(batch_dir, payload)
    return {"id": bid, "name": name, "difficulty": difficulty, "focus": focus}


def note(n: int) -> str:
    return f"（联审测试 · web_b{n:02d} · 网文口吻随手稿）"


def main() -> int:
    meta_rows = []

    # —— 01 双主责重叠：商品房预售处罚（市监+住建）——
    sa, sb = short("市场监督管理局"), short("住房和城乡建设局")
    shared = "对擅自预售商品房行为的查处"
    f1, f2 = f"01_{sa}_职责清单报送稿.docx", f"02_{sb}_职责清单报送稿.docx"
    clear_batch_dir(ROOT / "web_b01")
    write_docx_v2(
        ROOT / "web_b01" / f1,
        dept_full=sa,
        title_note=note(1),
        sections=[
            (
                "一、市场秩序与执法",
                [
                    "负责全县市场综合监督管理，组织查处不正当竞争和制售假冒伪劣行为。",
                    "负责广告活动监督管理，组织整治虚假违法广告。",
                    f"本局主责对「{shared}」实施行政处罚并组织查处。",
                    "负责特种设备安全监察的日常监督检查。",
                    "配合县公安局做好行政执法与刑事司法衔接。",
                ],
            ),
            (
                "二、质量与食品安全",
                [
                    "负责产品质量监督抽查和风险监控。",
                    "负责食品安全日常监督检查和隐患排查。",
                    "完成县委、县政府交办的其他任务。",
                ],
            ),
        ],
        footer_note=f"预期：与住建对「{shared}」双主责重叠。",
    )
    write_docx_v2(
        ROOT / "web_b01" / f2,
        dept_full=sb,
        title_note=note(1),
        sections=[
            (
                "一、房地产与建设管理",
                [
                    "拟订住房保障和房地产市场监管政策并监督执行。",
                    "指导房地产开发、房屋交易、物业服务行业管理。",
                    f"本局主责对「{shared}」实施行政处罚并开展执法。",
                    "负责建筑工程质量安全监管和竣工验收备案监督。",
                    "指导历史文化街区、历史建筑保护相关工作。",
                ],
            )
        ],
        footer_note=f"预期：与市监 overlap。",
    )
    meta_rows.append(
        build(
            "web_b01",
            "易",
            "重叠",
            "市监+住建：商品房预售双主责",
            [
                {"id": "F01", "file": f1, "department": sa, "planted_issues": ["overlap"]},
                {"id": "F02", "file": f2, "department": sb, "planted_issues": ["overlap"]},
            ],
            {
                "id": "S1",
                "name": "市监+住建：商品房预售双主责",
                "materials": [f1, f2],
                "upload_hint": f"分别挂{sa}、{sb}",
                "must_hit": [
                    hit(
                        "overlap",
                        shared,
                        [sa, sb],
                        [f"主责对「{shared}」", "双主责"],
                        "两局均写主责",
                    )
                ],
                "should_hit": [],
                "must_not_hit": [],
            },
        )
    )

    # —— 02 模糊 ——
    ed = short("教育和体育局")
    f = f"01_{ed}_职责清单报送稿.docx"
    clear_batch_dir(ROOT / "web_b02")
    write_docx_v2(
        ROOT / "web_b02" / f,
        dept_full=ed,
        title_note=note(2),
        sections=[
            (
                "一、教育管理",
                [
                    "负责学前教育、义务教育阶段学校设置审批的事中事后监管。",
                    "负责有关校园安全和相关事项的综合协调工作。",
                    "组织开展全县教育督导和教学质量监测。",
                    "配合做好有关教育督导等事项。",
                    "指导校外培训机构日常监管。",
                ],
            )
        ],
        footer_note="预期：vague。",
    )
    meta_rows.append(
        build(
            "web_b02",
            "易",
            "模糊",
            "教育：空泛模糊",
            [{"id": "F01", "file": f, "department": ed, "planted_issues": ["vague"]}],
            {
                "id": "S1",
                "name": "教育：空泛模糊",
                "materials": [f],
                "upload_hint": f"挂{ed}",
                "must_hit": [
                    hit(
                        "vague",
                        departments=[ed],
                        evidence=["有关校园安全", "相关事项", "配合做好有关"],
                        reason="空泛表述",
                    )
                ],
                "should_hit": [],
                "must_not_hit": [hit("overlap", reason="单部门")],
            },
        )
    )

    # —— 03 干净：公安配合市监 ——
    ga, sj = short("公安局"), short("市场监督管理局")
    patent = "对假冒专利行为的查处"
    f = f"01_{ga}_职责清单报送稿.docx"
    clear_batch_dir(ROOT / "web_b03")
    write_docx_v2(
        ROOT / "web_b03" / f,
        dept_full=ga,
        title_note=note(3) + " · 干净",
        sections=[
            (
                "一、治安与执法",
                [
                    "负责依法查处强买强卖、强迫交易等违法犯罪行为。",
                    "负责网络违法犯罪侦查打击。",
                    f"对「{patent}」由{sj}主责查处，本局配合提供执法协助。",
                    "负责娱乐场所治安管理日常检查。",
                    "完成县委、县政府交办的其他任务。",
                ],
            )
        ],
        footer_note="预期：规范配合，不报 overlap/vague。",
    )
    meta_rows.append(
        build(
            "web_b03",
            "易",
            "干净对照",
            "公安：干净对照",
            [{"id": "F01", "file": f, "department": ga, "planted_issues": []}],
            {
                "id": "S1",
                "name": "公安：干净对照",
                "materials": [f],
                "upload_hint": f"挂{ga}",
                "must_hit": [],
                "should_hit": [],
                "must_not_hit": [
                    hit("overlap", reason="单部门干净"),
                    hit("vague", departments=[ga], reason="配合句已点名主责"),
                ],
            },
        )
    )

    # —— 04 衔接断裂 ——
    zj = short("住房和城乡建设局")
    f = f"01_{zj}_职责清单报送稿.docx"
    clear_batch_dir(ROOT / "web_b04")
    write_docx_v2(
        ROOT / "web_b04" / f,
        dept_full=zj,
        title_note=note(4),
        sections=[
            (
                "一、建设审批衔接",
                [
                    "负责房屋建筑和市政工程招投标活动监督管理。",
                    "呈报「市政基础设施初步设计」材料后由有关科室配合做好后续工作。",
                    "指导建筑节能和绿色建筑推广。",
                    "负责物业专项维修资金缴存使用监督。",
                ],
            )
        ],
        footer_note="预期：broken_handoff。",
    )
    meta_rows.append(
        build(
            "web_b04",
            "易",
            "衔接断裂",
            "住建：呈报后无审批",
            [{"id": "F01", "file": f, "department": zj, "planted_issues": ["broken_handoff"]}],
            {
                "id": "S1",
                "name": "住建：呈报后无审批",
                "materials": [f],
                "upload_hint": f"挂{zj}",
                "must_hit": [
                    hit(
                        "broken_handoff",
                        departments=[zj],
                        evidence=["呈报", "有关科室"],
                        reason="有呈报未见审批",
                    )
                ],
                "should_hit": [],
                "must_not_hit": [],
            },
        )
    )

    # —— 05 冲突 ——
    ny = short("农业农村局")
    cm = "对销售不合格食用农产品行为的处罚"
    f = f"01_{ny}_职责清单报送稿.docx"
    clear_batch_dir(ROOT / "web_b05")
    write_docx_v2(
        ROOT / "web_b05" / f,
        dept_full=ny,
        title_note=note(5),
        sections=[
            (
                "一、农产品质量安全",
                [
                    "负责种植养殖环节到进入批发零售市场前的食用农产品质量安全监管。",
                    f"本局主责对「{cm}」实施行政处罚。",
                    "负责动植物疫病防控和生鲜乳收购环节质量安全监管。",
                    f"「{cm}」不得作为本局主责事项，由相关部门依法实施。",
                    "承担农牧业日常抗灾减灾防灾职责。",
                ],
            )
        ],
        footer_note="预期：conflict。",
    )
    meta_rows.append(
        build(
            "web_b05",
            "易",
            "冲突",
            "农业：先主责后否定",
            [{"id": "F01", "file": f, "department": ny, "planted_issues": ["conflict"]}],
            {
                "id": "S1",
                "name": "农业：先主责后否定",
                "materials": [f],
                "upload_hint": f"挂{ny}",
                "must_hit": [
                    hit(
                        "conflict",
                        cm,
                        [ny],
                        [f"主责对「{cm}」", "不得作为本局主责"],
                        "前后冲突",
                    )
                ],
                "should_hit": [],
                "must_not_hit": [],
            },
        )
    )

    # —— 06 难定责+模糊 ——
    wj = short("卫生健康委员会")
    f = f"01_{wj}_职责清单报送稿.docx"
    clear_batch_dir(ROOT / "web_b06")
    write_docx_v2(
        ROOT / "web_b06" / f,
        dept_full=wj,
        title_note=note(6),
        sections=[
            (
                "一、卫生健康管理",
                [
                    "负责医疗机构行业管理和校验管理。",
                    "有关涉医审批事项由相关部门共同负责。",
                    "配合做好相关卫生应急工作。",
                    "会同市场监管部门制定实施食品安全风险监测相关工作。",
                ],
            )
        ],
        footer_note="预期：hard_to_assign + vague。",
    )
    meta_rows.append(
        build(
            "web_b06",
            "易",
            "难定责+模糊",
            "卫健：共同负责难定责",
            [
                {
                    "id": "F01",
                    "file": f,
                    "department": wj,
                    "planted_issues": ["hard_to_assign", "vague"],
                }
            ],
            {
                "id": "S1",
                "name": "卫健：共同负责难定责",
                "materials": [f],
                "upload_hint": f"挂{wj}",
                "must_hit": [
                    hit(
                        "hard_to_assign",
                        departments=[wj],
                        evidence=["共同负责", "相关部门"],
                        reason="未分主次",
                    ),
                    hit("vague", departments=[wj], evidence=["有关", "相关", "配合做好"], reason="空泛"),
                ],
                "should_hit": [],
                "must_not_hit": [],
            },
        )
    )

    # —— 07 覆盖不足（should）——
    fg = short("发展和改革局")
    f = f"01_{fg}_职责清单报送稿.docx"
    clear_batch_dir(ROOT / "web_b07")
    write_docx_v2(
        ROOT / "web_b07" / f,
        dept_full=fg,
        title_note=note(7),
        sections=[
            (
                "一、摘录职责",
                [
                    "负责政府定价商品和收费的成本监审、规范定价程序。",
                    "负责县级重大项目谋划和投资计划汇总。",
                    "配合推进优化营商环境相关工作。",
                ],
            )
        ],
        footer_note="预期：覆盖不足 should。",
    )
    meta_rows.append(
        build(
            "web_b07",
            "中",
            "覆盖不足",
            "发改：摘录过少",
            [{"id": "F01", "file": f, "department": fg, "planted_issues": ["coverage"]}],
            {
                "id": "S1",
                "name": "发改：摘录过少",
                "materials": [f],
                "upload_hint": f"挂{fg}",
                "must_hit": [],
                "should_hit": [
                    hit("coverage", departments=[fg], reason="摘录过少"),
                    hit("omission", departments=[fg], reason="可能遗漏"),
                ],
                "must_not_hit": [hit("overlap", reason="单部门")],
            },
        )
    )

    # —— 08 假重叠 ——
    sj, ga = short("市场监督管理局"), short("公安局")
    shared = "对利用合同危害国家利益社会公共利益行为的查处"
    f1, f2 = f"01_{sj}_职责清单报送稿.docx", f"02_{ga}_职责清单报送稿.docx"
    clear_batch_dir(ROOT / "web_b08")
    write_docx_v2(
        ROOT / "web_b08" / f1,
        dept_full=sj,
        title_note=note(8),
        sections=[
            (
                "一、合同与交易监管",
                [
                    f"本局主责对「{shared}」实施行政处罚。",
                    "负责依法监督管理市场交易行为。",
                    "负责动产抵押登记管理。",
                ],
            )
        ],
        footer_note="预期：主责清晰。",
    )
    write_docx_v2(
        ROOT / "web_b08" / f2,
        dept_full=ga,
        title_note=note(8),
        sections=[
            (
                "一、刑事查处",
                [
                    f"对「{shared}」由{sj}主责，本局配合依法查处涉嫌犯罪行为。",
                    "负责治安案件查处和公共场所秩序维护。",
                ],
            )
        ],
        footer_note="预期：不得 overlap。",
    )
    meta_rows.append(
        build(
            "web_b08",
            "中",
            "假重叠陷阱",
            "市监+公安：规范配合",
            [
                {"id": "F01", "file": f1, "department": sj, "planted_issues": []},
                {"id": "F02", "file": f2, "department": ga, "planted_issues": []},
            ],
            {
                "id": "S1",
                "name": "市监+公安：规范配合",
                "materials": [f1, f2],
                "upload_hint": f"分别挂{sj}、{ga}",
                "must_hit": [],
                "should_hit": [],
                "must_not_hit": [hit("overlap", matter=shared, reason="一方主责一方配合")],
            },
        )
    )

    # —— 09 三部门弱重叠 ——
    zr, zj, jt = short("自然资源和规划局"), short("住房和城乡建设局"), short("交通运输局")
    shared = "道路沿线临时用地与施工场地协调管理"
    files = []
    clear_batch_dir(ROOT / "web_b09")
    for i, (dept, verb) in enumerate(
        [(zr, "主责"), (zj, "主办"), (jt, "主责")], 1
    ):
        fn = f"{i:02d}_{dept}_职责清单报送稿.docx"
        write_docx_v2(
            ROOT / "web_b09" / fn,
            dept_full=dept,
            title_note=note(9),
            sections=[
                (
                    "一、职责",
                    [
                        f"本局{verb}「{shared}」相关工作。",
                        "完成县委、县政府交办的其他任务。",
                        f"负责本部门日常监督和信息报送。",
                    ],
                )
            ],
            footer_note=f"预期：三部门 overlap。",
        )
        files.append((fn, dept))
    meta_rows.append(
        build(
            "web_b09",
            "难",
            "三部门弱重叠",
            "自然+住建+交通：弱重叠",
            [
                {"id": f"F{i:02d}", "file": fn, "department": dep, "planted_issues": ["overlap"]}
                for i, (fn, dep) in enumerate(files, 1)
            ],
            {
                "id": "S1",
                "name": "自然+住建+交通：弱重叠",
                "materials": [fn for fn, _ in files],
                "upload_hint": "三部门联审",
                "must_hit": [
                    hit(
                        "overlap",
                        shared,
                        [zr, zj, jt],
                        ["主办「", shared, "主责"],
                        "三部门均写主办/主责",
                    )
                ],
                "should_hit": [],
                "must_not_hit": [],
            },
        )
    )

    # —— 10 冲突+模糊 ——
    wl = short("文化和旅游局")
    cm = "广播电视广告播放行业管理事项"
    f = f"01_{wl}_职责清单报送稿.docx"
    clear_batch_dir(ROOT / "web_b10")
    write_docx_v2(
        ROOT / "web_b10" / f,
        dept_full=wl,
        title_note=note(10),
        sections=[
            (
                "一、文旅综合",
                [
                    f"本局主责办理「{cm}」。",
                    "负责有关文旅市场和相关事项的综合协调。",
                    f"「{cm}」不得由本局作为主责实施。",
                    "配合做好有关文化市场专项整治。",
                    "指导广播电视播出机构广告审查责任落实。",
                ],
            )
        ],
        footer_note="预期：conflict + vague。",
    )
    meta_rows.append(
        build(
            "web_b10",
            "中",
            "冲突+模糊",
            "文旅：冲突与模糊",
            [{"id": "F01", "file": f, "department": wl, "planted_issues": ["conflict", "vague"]}],
            {
                "id": "S1",
                "name": "文旅：冲突与模糊",
                "materials": [f],
                "upload_hint": f"挂{wl}",
                "must_hit": [
                    hit(
                        "conflict",
                        cm,
                        [wl],
                        [f"主责办理「{cm}」", "不得由本局作为主责"],
                        "先主责后否定",
                    ),
                    hit("vague", departments=[wl], evidence=["有关文旅", "相关事项", "配合做好有关"], reason="空泛"),
                ],
                "should_hit": [],
                "must_not_hit": [],
            },
        )
    )

    # —— 11 衔接+重叠 ——
    yj, xf = short("应急管理局"), short("消防救援大队")
    shared = "公众聚集场所投入使用营业前消防安全检查"
    f1, f2 = f"01_{yj}_职责清单报送稿.docx", f"02_{xf}_职责清单报送稿.docx"
    clear_batch_dir(ROOT / "web_b11")
    write_docx_v2(
        ROOT / "web_b11" / f1,
        dept_full=yj,
        title_note=note(11),
        sections=[
            (
                "一、应急与安全",
                [
                    f"本局主责办理「{shared}」。",
                    "呈报材料由有关科室配合做好后续工作。",
                    "负责安全生产综合监督管理和工矿商贸行业安全监管。",
                    "组织编制总体应急预案并开展演练。",
                ],
            )
        ],
        footer_note="预期：handoff + overlap。",
    )
    write_docx_v2(
        ROOT / "web_b11" / f2,
        dept_full=xf,
        title_note=note(11),
        sections=[
            (
                "一、消防监督",
                [
                    f"本局主责办理「{shared}」。",
                    "指导火灾预防、火灾扑救和消防宣传。",
                ],
            )
        ],
        footer_note="预期：overlap。",
    )
    meta_rows.append(
        build(
            "web_b11",
            "中",
            "衔接+重叠",
            "应急+消防：衔接与双主责",
            [
                {
                    "id": "F01",
                    "file": f1,
                    "department": yj,
                    "planted_issues": ["broken_handoff", "overlap"],
                },
                {"id": "F02", "file": f2, "department": xf, "planted_issues": ["overlap"]},
            ],
            {
                "id": "S1",
                "name": "应急+消防：衔接与双主责",
                "materials": [f1, f2],
                "upload_hint": f"分别挂{yj}、{xf}",
                "must_hit": [
                    hit("overlap", shared, [yj, xf], [f"主责办理「{shared}」", "双主责"], "双主责"),
                    hit(
                        "broken_handoff",
                        departments=[yj],
                        evidence=["呈报", "有关科室"],
                        reason="呈报后无审批",
                    ),
                ],
                "should_hit": [],
                "must_not_hit": [],
            },
        )
    )

    # —— 12 双干净 ——
    sj, jf = short("审计局"), short("司法局")
    f1, f2 = f"01_{sj}_职责清单报送稿.docx", f"02_{jf}_职责清单报送稿.docx"
    clear_batch_dir(ROOT / "web_b12")
    write_docx_v2(
        ROOT / "web_b12" / f1,
        dept_full=sj,
        title_note=note(12) + " · 干净",
        sections=[
            (
                "一、审计监督",
                [
                    "负责本级预算执行和其他财政收支审计。",
                    "组织开展重大政策措施落实情况跟踪审计。",
                    "负责经济责任审计相关工作。",
                ],
            )
        ],
        footer_note="预期：干净。",
    )
    write_docx_v2(
        ROOT / "web_b12" / f2,
        dept_full=jf,
        title_note=note(12) + " · 干净",
        sections=[
            (
                "一、法治建设",
                [
                    "负责综合性法律事务和合法性审查组织工作。",
                    "指导人民调解、法治宣传和公共法律服务。",
                    "负责行政复议相关综合协调。",
                ],
            )
        ],
        footer_note="预期：干净。",
    )
    meta_rows.append(
        build(
            "web_b12",
            "易",
            "双干净对照",
            "审计+司法：双干净",
            [
                {"id": "F01", "file": f1, "department": sj, "planted_issues": []},
                {"id": "F02", "file": f2, "department": jf, "planted_issues": []},
            ],
            {
                "id": "S1",
                "name": "审计+司法：双干净",
                "materials": [f1, f2],
                "upload_hint": f"分别挂{sj}、{jf}",
                "must_hit": [],
                "should_hit": [],
                "must_not_hit": [
                    hit("overlap", reason="无共用主责"),
                    hit("vague", reason="条目清晰"),
                    hit("conflict", reason="无矛盾"),
                ],
            },
        )
    )

    # —— 13 弱模糊 ——
    rs = short("人力资源和社会保障局")
    f = f"01_{rs}_职责清单报送稿.docx"
    clear_batch_dir(ROOT / "web_b13")
    write_docx_v2(
        ROOT / "web_b13" / f,
        dept_full=rs,
        title_note=note(13),
        sections=[
            (
                "一、就业与社保",
                [
                    "负责就业创业政策落实和公共就业服务。",
                    "负责社会保险费征缴相关协调监督。",
                    "必要时协调有关部门处理相关服务保障事项。",
                    "负责劳动保障监察和争议调解仲裁指导。",
                ],
            )
        ],
        footer_note="预期：弱 vague。",
    )
    meta_rows.append(
        build(
            "web_b13",
            "中",
            "弱模糊",
            "人社：弱模糊",
            [{"id": "F01", "file": f, "department": rs, "planted_issues": ["vague"]}],
            {
                "id": "S1",
                "name": "人社：弱模糊",
                "materials": [f],
                "upload_hint": f"挂{rs}",
                "must_hit": [
                    hit(
                        "vague",
                        departments=[rs],
                        evidence=["有关部门", "相关服务"],
                        reason="弱空话",
                    )
                ],
                "should_hit": [],
                "must_not_hit": [hit("overlap", reason="单部门")],
            },
        )
    )

    # —— 14 跨口双主责 ——
    ly, ny = short("林业局"), short("农业农村局")
    shared = "工商企业等社会资本流转取得林地经营权审批"
    f1, f2 = f"01_{ly}_职责清单报送稿.docx", f"02_{ny}_职责清单报送稿.docx"
    clear_batch_dir(ROOT / "web_b14")
    write_docx_v2(
        ROOT / "web_b14" / f1,
        dept_full=ly,
        title_note=note(14),
        sections=[
            (
                "一、林草管理",
                [
                    f"本局主责办理「{shared}」。",
                    "负责森林防火巡护、火源管理和防火设施建设指导。",
                ],
            )
        ],
        footer_note="预期：overlap。",
    )
    write_docx_v2(
        ROOT / "web_b14" / f2,
        dept_full=ny,
        title_note=note(14),
        sections=[
            (
                "一、农村产业",
                [
                    f"本局主责办理「{shared}」。",
                    "负责农村承包地流转指导服务。",
                ],
            )
        ],
        footer_note="预期：overlap。",
    )
    meta_rows.append(
        build(
            "web_b14",
            "难",
            "跨口双主责",
            "林业+农业：跨口双主责",
            [
                {"id": "F01", "file": f1, "department": ly, "planted_issues": ["overlap"]},
                {"id": "F02", "file": f2, "department": ny, "planted_issues": ["overlap"]},
            ],
            {
                "id": "S1",
                "name": "林业+农业：跨口双主责",
                "materials": [f1, f2],
                "upload_hint": f"分别挂{ly}、{ny}",
                "must_hit": [
                    hit("overlap", shared, [ly, ny], [f"主责办理「{shared}」", "双主责"], "跨口双主责")
                ],
                "should_hit": [],
                "must_not_hit": [],
            },
        )
    )

    # —— 15 覆盖缺口 ——
    jt = short("交通运输局")
    f = f"01_{jt}_职责清单报送稿.docx"
    clear_batch_dir(ROOT / "web_b15")
    write_docx_v2(
        ROOT / "web_b15" / f,
        dept_full=jt,
        title_note=note(15),
        sections=[
            (
                "一、摘录",
                [
                    "负责道路旅客运输站经营许可相关监管。",
                    "负责公路养护计划和进度督促。",
                ],
            )
        ],
        footer_note="预期：coverage should。",
    )
    meta_rows.append(
        build(
            "web_b15",
            "中",
            "覆盖缺口",
            "交通：大清单少摘",
            [{"id": "F01", "file": f, "department": jt, "planted_issues": ["coverage"]}],
            {
                "id": "S1",
                "name": "交通：大清单少摘",
                "materials": [f],
                "upload_hint": f"挂{jt}",
                "must_hit": [],
                "should_hit": [
                    hit("coverage", departments=[jt], reason="摘录过少"),
                    hit("omission", departments=[jt], reason="可能遗漏"),
                ],
                "must_not_hit": [hit("vague", departments=[jt], reason="条目清晰")],
            },
        )
    )

    # —— 16 三类型组合 ——
    sj, zj, ny = short("市场监督管理局"), short("住房和城乡建设局"), short("农业农村局")
    shared = "对违规设置户外广告牌匾行为的查处"
    cm = "对销售假劣农资行为的处罚"
    f1, f2, f3 = (
        f"01_{sj}_职责清单报送稿.docx",
        f"02_{zj}_职责清单报送稿.docx",
        f"03_{ny}_职责清单报送稿.docx",
    )
    clear_batch_dir(ROOT / "web_b16")
    write_docx_v2(
        ROOT / "web_b16" / f1,
        dept_full=sj,
        title_note=note(16),
        sections=[
            (
                "一、市场监管",
                [
                    f"本局主责对「{shared}」实施行政处罚。",
                    "负责有关市场秩序和相关事项的综合协调。",
                    "配合做好有关专项整治等事项。",
                ],
            )
        ],
        footer_note="预期：vague+overlap。",
    )
    write_docx_v2(
        ROOT / "web_b16" / f2,
        dept_full=zj,
        title_note=note(16),
        sections=[
            (
                "一、城建管理",
                [
                    f"本局主责对「{shared}」实施行政处罚。",
                    "负责市政设施建设与验收管理。",
                ],
            )
        ],
        footer_note="预期：overlap。",
    )
    write_docx_v2(
        ROOT / "web_b16" / f3,
        dept_full=ny,
        title_note=note(16),
        sections=[
            (
                "一、农资监管",
                [
                    f"本局主责对「{cm}」实施行政处罚。",
                    f"「{cm}」不得作为本局主责事项。",
                    "负责农资打假日常巡查。",
                ],
            )
        ],
        footer_note="预期：conflict。",
    )
    meta_rows.append(
        build(
            "web_b16",
            "难",
            "三类型组合",
            "市监+住建+农业：重叠模糊冲突",
            [
                {"id": "F01", "file": f1, "department": sj, "planted_issues": ["vague", "overlap"]},
                {"id": "F02", "file": f2, "department": zj, "planted_issues": ["overlap"]},
                {"id": "F03", "file": f3, "department": ny, "planted_issues": ["conflict"]},
            ],
            {
                "id": "S1",
                "name": "市监+住建+农业：重叠模糊冲突",
                "materials": [f1, f2, f3],
                "upload_hint": "三部门联审",
                "must_hit": [
                    hit("overlap", shared, [sj, zj], [f"主责对「{shared}」", "双主责"], "双主责"),
                    hit("vague", departments=[sj], evidence=["有关", "相关", "配合做好"], reason="空泛"),
                    hit(
                        "conflict",
                        cm,
                        [ny],
                        [f"主责对「{cm}」", "不得作为本局主责"],
                        "前后冲突",
                    ),
                ],
                "should_hit": [],
                "must_not_hit": [],
            },
        )
    )

    # —— 17 模糊+干净 ——
    mz, cz = short("民政局"), short("财政局")
    f1, f2 = f"01_{mz}_职责清单报送稿.docx", f"02_{cz}_职责清单报送稿.docx"
    clear_batch_dir(ROOT / "web_b17")
    write_docx_v2(
        ROOT / "web_b17" / f1,
        dept_full=mz,
        title_note=note(17),
        sections=[
            (
                "一、社会救助",
                [
                    "负责最低生活保障和临时救助审核确认。",
                    "负责有关社会救助和相关事项。",
                    "配合做好有关退役军人服务保障工作。",
                ],
            )
        ],
        footer_note="预期：vague。",
    )
    write_docx_v2(
        ROOT / "web_b17" / f2,
        dept_full=cz,
        title_note=note(17) + " · 干净",
        sections=[
            (
                "一、财政管理",
                [
                    "负责县级预算编制和执行监督。",
                    "负责国库集中支付和会计核算指导。",
                    "负责政府采购监管相关工作。",
                ],
            )
        ],
        footer_note="预期：干净。",
    )
    meta_rows.append(
        build(
            "web_b17",
            "中",
            "模糊+干净对照",
            "民政模糊+财政干净",
            [
                {"id": "F01", "file": f1, "department": mz, "planted_issues": ["vague"]},
                {"id": "F02", "file": f2, "department": cz, "planted_issues": []},
            ],
            {
                "id": "S1",
                "name": "民政模糊+财政干净",
                "materials": [f1, f2],
                "upload_hint": f"分别挂{mz}、{cz}",
                "must_hit": [
                    hit("vague", departments=[mz], evidence=["有关社会救助", "相关事项", "配合做好有关"], reason="空泛")
                ],
                "should_hit": [],
                "must_not_hit": [
                    hit("vague", departments=[cz], reason="财政清晰"),
                    hit("overlap", reason="无共用主责"),
                ],
            },
        )
    )

    # —— 18 材料内冲突 ——
    hb, yj = short("生态环境分局"), short("应急管理局")
    shared = "核与辐射类建设项目环境影响评价审批"
    f1, f2 = f"01_{hb}_职责清单报送稿.docx", f"02_{yj}_职责清单报送稿.docx"
    clear_batch_dir(ROOT / "web_b18")
    write_docx_v2(
        ROOT / "web_b18" / f1,
        dept_full=hb,
        title_note=note(18),
        sections=[
            (
                "一、环评与辐射",
                [
                    f"本局主责办理「{shared}」。",
                    f"「{shared}」不得作为本局主责事项。",
                    "负责辐射安全日常监督检查。",
                ],
            )
        ],
        footer_note="预期：conflict。",
    )
    write_docx_v2(
        ROOT / "web_b18" / f2,
        dept_full=yj,
        title_note=note(18),
        sections=[
            (
                "一、应急",
                [
                    f"「{shared}」应由生态环境部门主责，本局不得作为主责实施。",
                    "负责危险化学品安全监督管理综合工作。",
                ],
            )
        ],
        footer_note="预期：划界观察。",
    )
    meta_rows.append(
        build(
            "web_b18",
            "难",
            "材料内冲突",
            "生态+应急：材料内冲突",
            [
                {"id": "F01", "file": f1, "department": hb, "planted_issues": ["conflict"]},
                {"id": "F02", "file": f2, "department": yj, "planted_issues": []},
            ],
            {
                "id": "S1",
                "name": "生态+应急：材料内冲突",
                "materials": [f1, f2],
                "upload_hint": f"分别挂{hb}、{yj}",
                "must_hit": [
                    hit(
                        "conflict",
                        shared,
                        [hb],
                        [f"主责办理「{shared}」", "不得作为本局主责"],
                        "材料内部冲突",
                    )
                ],
                "should_hit": [hit("conflict", shared, reason="跨材料观察", departments=[hb, yj])],
                "must_not_hit": [hit("overlap", matter=shared, reason="对方不得主责")],
            },
        )
    )

    # —— 19 长文弱信号 ——
    ga = short("公安局")
    f = f"01_{ga}_职责清单报送稿.docx"
    clear_batch_dir(ROOT / "web_b19")
    lines = [
        "负责户籍管理和居民身份证签发相关工作。",
        "负责道路交通安全管理和交通事故处理。",
        "负责娱乐场所治安检查。",
        "负责危险物品治安管理。",
        "负责网络安全保卫相关工作。",
        "负责出入境管理日常业务。",
        "负责看守所、拘留所执法监督。",
        "负责社区警务和矛盾纠纷排查。",
        "负责大型活动安保组织协调。",
        "负责接处警和应急处突。",
        "负责禁毒宣传和吸毒人员管控。",
        "负责经侦案件办理。",
        "负责食药环侦相关案件协查。",
        "负责枪爆物品安全监管。",
        "负责消防监督协作。",
        "负责反诈宣传和预警劝阻。",
        "负责校园安全联防。",
        "必要时协调有关部门处理相关警务保障事项。",
        "负责执法办案场所规范化建设。",
        "完成县委、县政府交办的其他任务。",
    ]
    write_docx_v2(
        ROOT / "web_b19" / f,
        dept_full=ga,
        title_note=note(19) + " · 长文",
        sections=[("一、治安业务", lines[:10]), ("二、其他警务", lines[10:])],
        footer_note="预期：弱 vague。",
    )
    meta_rows.append(
        build(
            "web_b19",
            "难",
            "长文弱信号",
            "公安：长文弱模糊",
            [{"id": "F01", "file": f, "department": ga, "planted_issues": ["vague"]}],
            {
                "id": "S1",
                "name": "公安：长文弱模糊",
                "materials": [f],
                "upload_hint": f"挂{ga}",
                "must_hit": [
                    hit(
                        "vague",
                        departments=[ga],
                        evidence=["有关部门", "相关警务"],
                        reason="长文弱空话",
                    )
                ],
                "should_hit": [],
                "must_not_hit": [
                    hit("overlap", reason="单部门"),
                    hit("conflict", reason="无矛盾句"),
                ],
            },
        )
    )

    # —— 20 假重叠+真模糊+干净 ——
    sj, ga, qx = short("市场监督管理局"), short("公安局"), short("气象局")
    shared = "对虚假违法医疗广告的查处"
    f1, f2, f3 = (
        f"01_{sj}_职责清单报送稿.docx",
        f"02_{ga}_职责清单报送稿.docx",
        f"03_{qx}_职责清单报送稿.docx",
    )
    clear_batch_dir(ROOT / "web_b20")
    write_docx_v2(
        ROOT / "web_b20" / f1,
        dept_full=sj,
        title_note=note(20),
        sections=[
            (
                "一、广告与市场",
                [
                    f"本局主责对「{shared}」实施行政处罚。",
                    "负责有关市场监管相关事项。",
                    "配合做好有关质量提升工作。",
                    "负责医疗广告监督管理工作并加强部门协作。",
                ],
            )
        ],
        footer_note="预期：vague；不得与公安 overlap。",
    )
    write_docx_v2(
        ROOT / "web_b20" / f2,
        dept_full=ga,
        title_note=note(20),
        sections=[
            (
                "一、刑事查处",
                [
                    f"对「{shared}」由{sj}主责，本局配合依法查办涉嫌虚假广告犯罪案件。",
                    "负责治安巡逻和应急处突。",
                ],
            )
        ],
        footer_note="预期：不得 overlap。",
    )
    write_docx_v2(
        ROOT / "web_b20" / f3,
        dept_full=qx,
        title_note=note(20) + " · 干净",
        sections=[
            (
                "一、气象服务",
                [
                    "负责公共气象服务和灾害性天气监测预警。",
                    "负责雷电防护装置检测监管。",
                    "负责气象灾害防御规划相关工作。",
                ],
            )
        ],
        footer_note="预期：干净。",
    )
    meta_rows.append(
        build(
            "web_b20",
            "难",
            "假重叠+真模糊+干净",
            "市监+公安+气象：假重叠真模糊干净",
            [
                {"id": "F01", "file": f1, "department": sj, "planted_issues": ["vague"]},
                {"id": "F02", "file": f2, "department": ga, "planted_issues": []},
                {"id": "F03", "file": f3, "department": qx, "planted_issues": []},
            ],
            {
                "id": "S1",
                "name": "市监+公安+气象：假重叠真模糊干净",
                "materials": [f1, f2, f3],
                "upload_hint": "三部门联审",
                "must_hit": [
                    hit("vague", departments=[sj], evidence=["有关市场监管", "相关事项", "配合做好有关"], reason="真模糊")
                ],
                "should_hit": [],
                "must_not_hit": [
                    hit("overlap", shared, reason="公安配合非主责"),
                    hit("vague", departments=[qx], reason="气象干净"),
                    hit("vague", departments=[ga], reason="配合句已点名"),
                ],
            },
        )
    )

    (ROOT / "web20_index.json").write_text(
        json.dumps(
            {"total": len(meta_rows), "county": COUNTY, "style_refs": SOURCES, "batches": meta_rows},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    readme = ROOT / "README.md"
    if readme.exists():
        text = readme.read_text(encoding="utf-8")
        block = [
            "",
            "## 网文口吻随手 20 批（web_b01…20）",
            "",
            "- 不读旌德权责清单 xlsx；仿东平/苍溪市监、冠县住建、贡觉应急等公开职责写法随手编造",
            "- 目录：`web_b01` … `web_b20`",
            "- 生成：`python _gen_web20_freestyle.py`",
            "- 验收：`python scripts/run_test20_batches.py --batches web20 --mode mock --quiet-llm-log`",
            "",
        ]
        if "## 网文口吻随手 20 批" not in text:
            readme.write_text(text.rstrip() + "\n" + "\n".join(block), encoding="utf-8")

    print("DONE", len(meta_rows))
    return 0


if __name__ == "__main__":
    # fix: first build() call had a broken placeholder write - remove leftover if any
    raise SystemExit(main())
