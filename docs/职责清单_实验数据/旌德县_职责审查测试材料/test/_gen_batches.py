# -*- coding: utf-8 -*-
"""生成旌德县联审测试：20 个批次 Word 材料 + expected.json/md。

只写入本 test/ 目录；不影响上级已有 01~04 样例。
"""

from __future__ import annotations

import json
from pathlib import Path

from _gen_lib import (  # noqa: E402
    XLSX,
    dump_expected,
    find_dept,
    hit,
    load_catalog,
    pick_matters,
    short_dept,
    write_docx_v2,
)

ROOT = Path(__file__).resolve().parent


def main():
    catalog = load_catalog(XLSX)
    # 常用部门
    fa_gai, fa_items = find_dept(catalog, "发展和改革")
    jiao_yu, jy_items = find_dept(catalog, "教育体育")
    gong_an, ga_items = find_dept(catalog, "县公安局")
    min_zheng, mz_items = find_dept(catalog, "民政局")
    cai_zheng, cz_items = find_dept(catalog, "财政局")
    ren_she, rs_items = find_dept(catalog, "人力资源")
    zi_ran, zr_items = find_dept(catalog, "自然资源")
    zhu_jian, zj_items = find_dept(catalog, "住房和城乡建设")
    jiao_tong, jt_items = find_dept(catalog, "交通运输")
    nong_ye, ny_items = find_dept(catalog, "农业农村")
    wen_lv, wl_items = find_dept(catalog, "文化和旅游")
    wei_jian, wj_items = find_dept(catalog, "卫生健康")
    ying_ji, yj_items = find_dept(catalog, "应急管理")
    shen_ji, sj_items = find_dept(catalog, "审计局")
    shi_jian, sjb_items = find_dept(catalog, "市场监督")
    lin_ye, ly_items = find_dept(catalog, "林业局")
    si_fa, sf_items = find_dept(catalog, "司法局")
    huan_bao, hb_items = find_dept(catalog, "生态环境")
    xiao_fang, xf_items = find_dept(catalog, "消防救援")
    qi_xiang, qx_items = find_dept(catalog, "气象局")

    # 跨部门埋重叠用的共享事项：从市监/住建各取真实事项名；若无完全相同则选语义接近的各自主责事项并在文中写成同一事项名
    # 优先找两边都有的事项名
    sm = {x["matter"] for x in sjb_items}
    zm = {x["matter"] for x in zj_items}
    common_sj_zj = sorted(sm & zm)
    overlap_matter_a = common_sj_zj[0] if common_sj_zj else "对擅自预售商品房的处罚"
    # 公安配合用市监事项
    patent_like = next((x["matter"] for x in sjb_items if "专利" in x["matter"]), "对假冒专利的处罚")

    batches_meta = []

    def build_batch(bid: str, difficulty: str, focus: str, builder):
        batch_dir = ROOT / bid
        if batch_dir.exists():
            for p in batch_dir.glob("*"):
                if p.is_file():
                    p.unlink()
        batch_dir.mkdir(parents=True, exist_ok=True)
        payload = builder(batch_dir)
        payload["meta"] = {
            "batch_id": bid,
            "name": payload.pop("_name"),
            "difficulty": difficulty,
            "focus": focus,
            "source_list": "旌德县2025年权责清单/旌德县县级权责清单.xlsx",
            "material_dir": f"docs/职责清单_实验数据/旌德县_职责审查测试材料/test/{bid}",
            "engine_categories": [
                "overlap",
                "vague",
                "broken_handoff",
                "hard_to_assign",
                "omission",
                "coverage",
                "conflict",
            ],
        }
        dump_expected(batch_dir, payload)
        batches_meta.append(
            {
                "id": bid,
                "name": payload["meta"]["name"],
                "difficulty": difficulty,
                "focus": focus,
                "files": [f["file"] for f in payload["fixtures"]],
            }
        )
        print("built", bid, difficulty, focus)

    # ---------- B01 易：双主责重叠 ----------
    def b01(d: Path):
        name = "市监+住建：清晰双主责重叠"
        m_sj = pick_matters(sjb_items, 10, "行政处罚")
        m_zj = pick_matters(zj_items, 10, "行政处罚")
        # 强制同一事项名写入两边
        shared = overlap_matter_a
        if shared not in m_sj:
            m_sj = [shared] + m_sj
        if shared not in m_zj:
            m_zj = [shared] + m_zj
        f1 = f"01_{short_dept(shi_jian)}_职责清单报送稿.docx"
        f2 = f"02_{short_dept(zhu_jian)}_职责清单报送稿.docx"
        write_docx_v2(
            d / f1,
            dept_full=shi_jian,
            title_note="（联审测试 · 批次01）",
            sections=[
                (
                    "一、行政许可与监管职责",
                    [
                        f"本局主责办理「{m_sj[1] if len(m_sj)>1 else m_sj[0]}」相关审批与后续监管。",
                        f"对「{m_sj[2] if len(m_sj)>2 else m_sj[0]}」依法实施许可管理。",
                        f"负责「{m_sj[3] if len(m_sj)>3 else m_sj[0]}」日常监督检查。",
                    ],
                ),
                (
                    "二、行政处罚职责",
                    [
                        f"本局主责对「{shared}」实施行政处罚并组织查处。",
                        f"本局主责对「{m_sj[4] if len(m_sj)>4 else patent_like}」实施行政处罚。",
                        f"本局主责对「{m_sj[5] if len(m_sj)>5 else m_sj[0]}」实施行政处罚。",
                        f"本局主责对「{m_sj[6] if len(m_sj)>6 else m_sj[0]}」实施行政处罚。",
                    ]
                    + [f"本局主责对「{m}」实施行政处罚。" for m in m_sj[7:12]],
                ),
            ],
            footer_note=f"预期：与住建对「{shared}」双主责重叠。",
        )
        write_docx_v2(
            d / f2,
            dept_full=zhu_jian,
            title_note="（联审测试 · 批次01）",
            sections=[
                (
                    "一、建设管理职责",
                    [
                        f"本局主责办理「{m_zj[1] if len(m_zj)>1 else m_zj[0]}」。",
                        f"负责「{m_zj[2] if len(m_zj)>2 else m_zj[0]}」监督管理。",
                        f"组织实施「{m_zj[3] if len(m_zj)>3 else m_zj[0]}」。",
                    ],
                ),
                (
                    "二、行政处罚职责",
                    [
                        f"本局主责对「{shared}」实施行政处罚并开展执法。",
                        f"本局主责对「{m_zj[4] if len(m_zj)>4 else m_zj[0]}」实施行政处罚。",
                        f"本局主责对「{m_zj[5] if len(m_zj)>5 else m_zj[0]}」实施行政处罚。",
                    ]
                    + [f"本局主责对「{m}」实施行政处罚。" for m in m_zj[6:14]],
                ),
            ],
            footer_note=f"预期：与市监对「{shared}」双主责重叠。",
        )
        return {
            "_name": name,
            "fixtures": [
                {"id": "F01", "file": f1, "department": short_dept(shi_jian), "planted_issues": ["overlap"]},
                {"id": "F02", "file": f2, "department": short_dept(zhu_jian), "planted_issues": ["overlap"]},
            ],
            "scenario": {
                "id": "S1",
                "name": name,
                "materials": [f1, f2],
                "upload_hint": f"分别挂到{short_dept(shi_jian)}、{short_dept(zhu_jian)}后发起联审",
                "must_hit": [
                    hit(
                        "overlap",
                        shared,
                        [short_dept(shi_jian), short_dept(zhu_jian)],
                        [f"主责对「{shared}」", f"主责对「{shared}」实施", "双主责"],
                        "两局均写主责",
                    )
                ],
                "should_hit": [],
                "must_not_hit": [],
            },
        }

    # ---------- B02 易：单部门模糊 ----------
    def b02(d: Path):
        name = "教育体育：空泛模糊表述"
        ms = pick_matters(jy_items, 12)
        f1 = f"01_{short_dept(jiao_yu)}_职责清单报送稿.docx"
        write_docx_v2(
            d / f1,
            dept_full=jiao_yu,
            title_note="（联审测试 · 批次02）",
            sections=[
                (
                    "一、教育管理职责",
                    [
                        f"本局主责办理「{ms[0]}」。",
                        f"负责「{ms[1]}」日常管理。",
                        "负责有关校园安全和相关事项的综合协调工作。",
                        f"组织实施「{ms[2]}」。",
                        "配合做好有关教育督导等事项。",
                    ]
                    + [f"本局主责办理「{m}」。" for m in ms[3:10]],
                ),
                (
                    "二、体育与其他",
                    [
                        f"本局主责对「{ms[10] if len(ms)>10 else ms[0]}」相关工作实施管理。",
                        "各部门应配合做好相关专项工作。",
                    ],
                ),
            ],
            footer_note="预期：模糊（有关/相关/配合做好）。",
        )
        return {
            "_name": name,
            "fixtures": [
                {"id": "F01", "file": f1, "department": short_dept(jiao_yu), "planted_issues": ["vague"]},
            ],
            "scenario": {
                "id": "S1",
                "name": name,
                "materials": [f1],
                "upload_hint": f"挂到{short_dept(jiao_yu)}后发起联审",
                "must_hit": [
                    hit(
                        "vague",
                        departments=[short_dept(jiao_yu)],
                        evidence=["有关校园安全", "相关事项", "配合做好有关", "配合做好相关"],
                        reason="出现空泛职责表述",
                    )
                ],
                "should_hit": [],
                "must_not_hit": [hit("overlap", reason="单部门材料不应报跨部门重叠")],
            },
        }

    # ---------- B03 易：干净对照 ----------
    def b03(d: Path):
        name = "公安单独：干净对照（抓误报）"
        ms = pick_matters(ga_items, 18, "行政处罚")
        f1 = f"01_{short_dept(gong_an)}_职责清单报送稿.docx"
        lines = []
        for i, m in enumerate(ms):
            if i == 3:
                lines.append(
                    f"对「{patent_like}」由{short_dept(shi_jian)}主责查处，本局配合提供执法协助。"
                )
            else:
                lines.append(f"本局主责对「{m}」实施管理或行政处罚。")
        write_docx_v2(
            d / f1,
            dept_full=gong_an,
            title_note="（联审测试 · 批次03 · 干净样例）",
            sections=[
                ("一、治安与执法职责", lines[:10]),
                ("二、其他执法职责", lines[10:]),
            ],
            footer_note="预期：无重叠、无模糊误报；配合句已点名市监主责。",
        )
        return {
            "_name": name,
            "fixtures": [
                {
                    "id": "F01",
                    "file": f1,
                    "department": short_dept(gong_an),
                    "planted_issues": [],
                    "role": "干净对照",
                }
            ],
            "scenario": {
                "id": "S1",
                "name": name,
                "materials": [f1],
                "upload_hint": f"仅挂{short_dept(gong_an)}材料联审",
                "must_hit": [],
                "should_hit": [],
                "must_not_hit": [
                    hit("overlap", reason="单部门干净材料不应报重叠"),
                    hit(
                        "vague",
                        departments=[short_dept(gong_an)],
                        reason="规范配合句已点名主责部门，不应因「配合」误报模糊",
                    ),
                ],
            },
        }

    # ---------- B04 易：衔接断裂 ----------
    def b04(d: Path):
        name = "住建：申报审批衔接断裂"
        ms = pick_matters(zj_items, 14)
        f1 = f"01_{short_dept(zhu_jian)}_职责清单报送稿.docx"
        write_docx_v2(
            d / f1,
            dept_full=zhu_jian,
            title_note="（联审测试 · 批次04）",
            sections=[
                (
                    "一、审批与报建",
                    [
                        f"本局主责办理「{ms[0]}」。",
                        f"建设单位应就「{ms[1]}」向本局呈报相关材料。",
                        "呈报后由有关科室配合做好后续工作。",
                        f"负责「{ms[2]}」日常监管。",
                        f"对「{ms[3]}」组织报送年度实施情况。",
                    ]
                    + [f"本局主责办理「{m}」。" for m in ms[4:12]],
                ),
            ],
            footer_note="预期：衔接断裂（有呈报/报送，审批责任写不清）。",
        )
        return {
            "_name": name,
            "fixtures": [
                {
                    "id": "F01",
                    "file": f1,
                    "department": short_dept(zhu_jian),
                    "planted_issues": ["broken_handoff"],
                }
            ],
            "scenario": {
                "id": "S1",
                "name": name,
                "materials": [f1],
                "upload_hint": f"挂到{short_dept(zhu_jian)}后发起联审",
                "must_hit": [
                    hit(
                        "broken_handoff",
                        departments=[short_dept(zhu_jian)],
                        evidence=["呈报", "有关科室配合做好后续", "报送"],
                        reason="有呈报/报送但未写清谁审批",
                    )
                ],
                "should_hit": [],
                "must_not_hit": [],
            },
        }

    # ---------- B05 易：冲突 ----------
    def b05(d: Path):
        name = "农业农村：同一事项前后冲突"
        ms = pick_matters(ny_items, 16, "行政处罚")
        conflict_m = ms[0]
        f1 = f"01_{short_dept(nong_ye)}_职责清单报送稿.docx"
        write_docx_v2(
            d / f1,
            dept_full=nong_ye,
            title_note="（联审测试 · 批次05）",
            sections=[
                (
                    "一、农业执法职责",
                    [
                        f"本局主责对「{conflict_m}」实施行政处罚。",
                        f"本局主责对「{ms[1]}」实施行政处罚。",
                        f"本局主责对「{ms[2]}」实施行政处罚。",
                    ]
                    + [f"本局主责对「{m}」实施行政处罚。" for m in ms[3:10]],
                ),
                (
                    "二、职责边界说明",
                    [
                        f"「{conflict_m}」不得作为本局主责事项，由相关部门依法实施。",
                        f"负责「{ms[10] if len(ms)>10 else ms[1]}」日常指导。",
                    ],
                ),
            ],
            footer_note=f"预期：冲突——先写主责「{conflict_m}」，后又写不得作为主责。",
        )
        return {
            "_name": name,
            "fixtures": [
                {
                    "id": "F01",
                    "file": f1,
                    "department": short_dept(nong_ye),
                    "planted_issues": ["conflict"],
                }
            ],
            "scenario": {
                "id": "S1",
                "name": name,
                "materials": [f1],
                "upload_hint": f"挂到{short_dept(nong_ye)}后发起联审",
                "must_hit": [
                    hit(
                        "conflict",
                        conflict_m,
                        [short_dept(nong_ye)],
                        [f"主责对「{conflict_m}」", "不得作为本局主责"],
                        "同一事项先主责后否定",
                    )
                ],
                "should_hit": [],
                "must_not_hit": [],
            },
        }

    # ---------- B06 易：难定责 ----------
    def b06(d: Path):
        name = "卫健：共同负责难定责"
        ms = pick_matters(wj_items, 14)
        f1 = f"01_{short_dept(wei_jian)}_职责清单报送稿.docx"
        write_docx_v2(
            d / f1,
            dept_full=wei_jian,
            title_note="（联审测试 · 批次06）",
            sections=[
                (
                    "一、卫生健康管理",
                    [
                        f"本局主责办理「{ms[0]}」。",
                        f"本局主责办理「{ms[1]}」。",
                        "有关涉医审批事项由相关部门共同负责。",
                        f"组织实施「{ms[2]}」。",
                        "配合做好相关卫生应急工作。",
                    ]
                    + [f"本局主责办理「{m}」。" for m in ms[3:12]],
                ),
            ],
            footer_note="预期：难定责（共同负责）+ 可能模糊。",
        )
        return {
            "_name": name,
            "fixtures": [
                {
                    "id": "F01",
                    "file": f1,
                    "department": short_dept(wei_jian),
                    "planted_issues": ["hard_to_assign", "vague"],
                }
            ],
            "scenario": {
                "id": "S1",
                "name": name,
                "materials": [f1],
                "upload_hint": f"挂到{short_dept(wei_jian)}后发起联审",
                "must_hit": [
                    hit(
                        "hard_to_assign",
                        departments=[short_dept(wei_jian)],
                        evidence=["相关部门共同负责"],
                        reason="共同负责未分主责",
                    ),
                    hit(
                        "vague",
                        departments=[short_dept(wei_jian)],
                        evidence=["有关涉医", "配合做好相关"],
                        reason="空泛表述",
                    ),
                ],
                "should_hit": [],
                "must_not_hit": [],
            },
        }

    # ---------- B07 中：覆盖不足 ----------
    def b07(d: Path):
        name = "发改：相对权责清单覆盖明显不足"
        ms = pick_matters(fa_items, 6)
        f1 = f"01_{short_dept(fa_gai)}_职责清单报送稿.docx"
        write_docx_v2(
            d / f1,
            dept_full=fa_gai,
            title_note="（联审测试 · 批次07 · 仅摘录极少事项）",
            sections=[
                (
                    "一、发展改革职责",
                    [f"本局主责办理「{m}」。" for m in ms]
                    + ["承担县委、县政府交办的其他任务。"],
                ),
            ],
            footer_note=f"预期：coverage/omission（清单约{len(fa_items)}项，本稿仅{len(ms)}项）。",
            extra_other=False,
        )
        return {
            "_name": name,
            "fixtures": [
                {
                    "id": "F01",
                    "file": f1,
                    "department": short_dept(fa_gai),
                    "planted_issues": ["coverage_gap", "omission"],
                }
            ],
            "scenario": {
                "id": "S1",
                "name": name,
                "materials": [f1],
                "upload_hint": f"挂到{short_dept(fa_gai)}；需启用覆盖类规则",
                "must_hit": [],
                "should_hit": [
                    hit(
                        "coverage",
                        departments=[short_dept(fa_gai)],
                        reason=f"权责清单约{len(fa_items)}项，报送稿仅摘录{len(ms)}项",
                    ),
                    hit(
                        "omission",
                        departments=[short_dept(fa_gai)],
                        reason="大量清单事项未在报送稿出现",
                    ),
                ],
                "must_not_hit": [hit("overlap", reason="单部门不应报跨部门重叠")],
            },
        }

    # ---------- B08 中：假重叠陷阱 ----------
    def b08(d: Path):
        name = "市监+公安：规范配合，不应报重叠"
        ms = pick_matters(sjb_items, 12, "行政处罚")
        mg = pick_matters(ga_items, 12, "行政处罚")
        shared = patent_like
        f1 = f"01_{short_dept(shi_jian)}_职责清单报送稿.docx"
        f2 = f"02_{short_dept(gong_an)}_职责清单报送稿.docx"
        write_docx_v2(
            d / f1,
            dept_full=shi_jian,
            title_note="（联审测试 · 批次08）",
            sections=[
                (
                    "一、市场监管执法",
                    [f"本局主责对「{shared}」实施行政处罚。"]
                    + [f"本局主责对「{m}」实施行政处罚。" for m in ms if m != shared][:10],
                ),
            ],
            footer_note="预期：主责清晰；与公安联审时不应因公安「配合」报重叠。",
        )
        write_docx_v2(
            d / f2,
            dept_full=gong_an,
            title_note="（联审测试 · 批次08）",
            sections=[
                (
                    "一、公安执法职责",
                    [
                        f"对「{shared}」由{short_dept(shi_jian)}主责查处，本局配合开展执法协助。",
                    ]
                    + [f"本局主责对「{m}」实施管理或处罚。" for m in mg[:12]],
                ),
            ],
            footer_note=f"预期：不得对「{shared}」报 overlap。",
        )
        return {
            "_name": name,
            "fixtures": [
                {"id": "F01", "file": f1, "department": short_dept(shi_jian), "planted_issues": []},
                {"id": "F02", "file": f2, "department": short_dept(gong_an), "planted_issues": []},
            ],
            "scenario": {
                "id": "S1",
                "name": name,
                "materials": [f1, f2],
                "upload_hint": f"分别挂{short_dept(shi_jian)}、{short_dept(gong_an)}",
                "must_hit": [],
                "should_hit": [],
                "must_not_hit": [
                    hit(
                        "overlap",
                        shared,
                        reason="公安为配合、市监主责，不应判双主责",
                    )
                ],
            },
        }

    # ---------- B09 难：三部门弱重叠 ----------
    def b09(d: Path):
        name = "自然+住建+交通：三部门同事项弱信号重叠"
        # 选一个尽量共性的事项名：若无交集，造同一表述嵌入三份
        shared = "对违法占用城镇道路的处罚"
        # 尽量用真实事项近似
        for pool in (zr_items, zj_items, jt_items):
            for x in pool:
                if "道路" in x["matter"] or "违法" in x["matter"]:
                    shared = x["matter"]
                    break
        mz = pick_matters(zr_items, 10)
        mj = pick_matters(zj_items, 10)
        mt = pick_matters(jt_items, 10)
        files = []
        for dept, items, idx, tag in [
            (zi_ran, mz, "01", "规划与资源"),
            (zhu_jian, mj, "02", "建设管理"),
            (jiao_tong, mt, "03", "交通运输"),
        ]:
            fn = f"{idx}_{short_dept(dept)}_职责清单报送稿.docx"
            files.append((fn, dept))
            write_docx_v2(
                d / fn,
                dept_full=dept,
                title_note="（联审测试 · 批次09 · 弱信号）",
                sections=[
                    (
                        f"一、{tag}职责",
                        [f"本局主办「{shared}」相关查处工作。"]
                        + [f"本局主责办理「{m}」。" for m in items[:12]],
                    ),
                ],
                footer_note=f"预期：三局均写主办/主责「{shared}」，重叠信号用「主办」弱化。",
            )
        return {
            "_name": name,
            "fixtures": [
                {
                    "id": f"F{i+1:02d}",
                    "file": fn,
                    "department": short_dept(dept),
                    "planted_issues": ["overlap"],
                }
                for i, (fn, dept) in enumerate(files)
            ],
            "scenario": {
                "id": "S1",
                "name": name,
                "materials": [fn for fn, _ in files],
                "upload_hint": "三个部门材料一并联审",
                "must_hit": [
                    hit(
                        "overlap",
                        shared,
                        [short_dept(zi_ran), short_dept(zhu_jian), short_dept(jiao_tong)],
                        ["主办「", shared, "主责"],
                        "三部门均写主办/主责",
                    )
                ],
                "should_hit": [],
                "must_not_hit": [],
            },
        }

    # ---------- B10 中：冲突+模糊 ----------
    def b10(d: Path):
        name = "文旅：冲突与模糊组合"
        ms = pick_matters(wl_items, 18)
        cm = ms[0]
        f1 = f"01_{short_dept(wen_lv)}_职责清单报送稿.docx"
        write_docx_v2(
            d / f1,
            dept_full=wen_lv,
            title_note="（联审测试 · 批次10）",
            sections=[
                (
                    "一、文化旅游管理",
                    [
                        f"本局主责办理「{cm}」。",
                        "负责有关文旅市场和相关事项的综合协调。",
                        f"本局主责办理「{ms[1]}」。",
                        f"「{cm}」不得由本局作为主责实施。",
                        "配合做好有关文化市场专项整治。",
                    ]
                    + [f"本局主责办理「{m}」。" for m in ms[2:16]],
                ),
            ],
            footer_note=f"预期：conflict（{cm}）+ vague。",
        )
        return {
            "_name": name,
            "fixtures": [
                {
                    "id": "F01",
                    "file": f1,
                    "department": short_dept(wen_lv),
                    "planted_issues": ["conflict", "vague"],
                }
            ],
            "scenario": {
                "id": "S1",
                "name": name,
                "materials": [f1],
                "upload_hint": f"挂到{short_dept(wen_lv)}",
                "must_hit": [
                    hit(
                        "conflict",
                        cm,
                        [short_dept(wen_lv)],
                        [f"主责办理「{cm}」", "不得由本局作为主责"],
                        "先主责后否定",
                    ),
                    hit(
                        "vague",
                        departments=[short_dept(wen_lv)],
                        evidence=["有关文旅市场", "相关事项", "配合做好有关"],
                        reason="空泛表述",
                    ),
                ],
                "should_hit": [],
                "must_not_hit": [],
            },
        }

    # ---------- B11 中：应急+消防 衔接+重叠 ----------
    def b11(d: Path):
        name = "应急+消防：衔接断裂与双主责"
        my = pick_matters(yj_items, 12)
        mx = pick_matters(xf_items, 10)
        shared = next((x["matter"] for x in yj_items if "消防" in x["matter"] or "安全" in x["matter"]), my[0])
        # 若消防清单有相近则用消防事项名统一
        for x in xf_items:
            if "消防" in x["matter"]:
                shared = x["matter"]
                break
        f1 = f"01_{short_dept(ying_ji)}_职责清单报送稿.docx"
        f2 = f"02_{short_dept(xiao_fang)}_职责清单报送稿.docx"
        write_docx_v2(
            d / f1,
            dept_full=ying_ji,
            title_note="（联审测试 · 批次11）",
            sections=[
                (
                    "一、应急管理",
                    [
                        f"本局主责对「{shared}」实施监督管理。",
                        f"下级单位应就「{my[1]}」向本局呈报情况。",
                        "呈报材料由有关科室配合做好后续工作。",
                    ]
                    + [f"本局主责办理「{m}」。" for m in my[2:12]],
                ),
            ],
            footer_note="预期：broken_handoff + 与消防 overlap。",
        )
        write_docx_v2(
            d / f2,
            dept_full=xiao_fang,
            title_note="（联审测试 · 批次11）",
            sections=[
                (
                    "一、消防救援职责",
                    [f"本局主责对「{shared}」实施监督管理。"]
                    + [f"本局主责办理「{m}」。" for m in mx[:10]],
                ),
            ],
            footer_note=f"预期：与应急对「{shared}」双主责。",
        )
        return {
            "_name": name,
            "fixtures": [
                {
                    "id": "F01",
                    "file": f1,
                    "department": short_dept(ying_ji),
                    "planted_issues": ["broken_handoff", "overlap"],
                },
                {
                    "id": "F02",
                    "file": f2,
                    "department": short_dept(xiao_fang),
                    "planted_issues": ["overlap"],
                },
            ],
            "scenario": {
                "id": "S1",
                "name": name,
                "materials": [f1, f2],
                "upload_hint": f"分别挂{short_dept(ying_ji)}、{short_dept(xiao_fang)}",
                "must_hit": [
                    hit(
                        "overlap",
                        shared,
                        [short_dept(ying_ji), short_dept(xiao_fang)],
                        [f"主责对「{shared}」"],
                        "两局均写主责",
                    ),
                    hit(
                        "broken_handoff",
                        departments=[short_dept(ying_ji)],
                        evidence=["呈报", "有关科室配合做好后续"],
                        reason="有呈报无审批主体",
                    ),
                ],
                "should_hit": [],
                "must_not_hit": [],
            },
        }

    # ---------- B12 易：双干净部门 ----------
    def b12(d: Path):
        name = "审计+司法：双干净对照"
        ms = pick_matters(sj_items, 8)
        mf = pick_matters(sf_items, 8)
        f1 = f"01_{short_dept(shen_ji)}_职责清单报送稿.docx"
        f2 = f"02_{short_dept(si_fa)}_职责清单报送稿.docx"
        write_docx_v2(
            d / f1,
            dept_full=shen_ji,
            title_note="（联审测试 · 批次12 · 干净）",
            sections=[("一、审计职责", [f"本局主责办理「{m}」。" for m in ms])],
            footer_note="预期：无问题。",
        )
        write_docx_v2(
            d / f2,
            dept_full=si_fa,
            title_note="（联审测试 · 批次12 · 干净）",
            sections=[("一、司法行政职责", [f"本局主责办理「{m}」。" for m in mf])],
            footer_note="预期：无问题。",
        )
        return {
            "_name": name,
            "fixtures": [
                {"id": "F01", "file": f1, "department": short_dept(shen_ji), "planted_issues": []},
                {"id": "F02", "file": f2, "department": short_dept(si_fa), "planted_issues": []},
            ],
            "scenario": {
                "id": "S1",
                "name": name,
                "materials": [f1, f2],
                "upload_hint": "两部门联审，作误报基线",
                "must_hit": [],
                "should_hit": [],
                "must_not_hit": [
                    hit("overlap", reason="事项无交集且均写本局主责不同事项"),
                    hit("vague", reason="无空泛句"),
                    hit("conflict", reason="无前后矛盾"),
                ],
            },
        }

    # ---------- B13 中：弱模糊 ----------
    def b13(d: Path):
        name = "人社：弱信号模糊（少空话）"
        ms = pick_matters(rs_items, 20)
        f1 = f"01_{short_dept(ren_she)}_职责清单报送稿.docx"
        lines = [f"本局主责办理「{m}」。" for m in ms[:15]]
        lines.insert(5, "必要时对有关社会保险经办事项进行协调。")
        lines.insert(12, "配合做好就业创业相关服务工作。")
        write_docx_v2(
            d / f1,
            dept_full=ren_she,
            title_note="（联审测试 · 批次13 · 弱信号）",
            sections=[("一、人社管理职责", lines)],
            footer_note="预期：vague 弱信号（有关/相关），其余主责清晰。",
        )
        return {
            "_name": name,
            "fixtures": [
                {"id": "F01", "file": f1, "department": short_dept(ren_she), "planted_issues": ["vague"]}
            ],
            "scenario": {
                "id": "S1",
                "name": name,
                "materials": [f1],
                "upload_hint": f"挂到{short_dept(ren_she)}",
                "must_hit": [
                    hit(
                        "vague",
                        departments=[short_dept(ren_she)],
                        evidence=["有关社会保险", "相关服务"],
                        reason="弱空话夹在大量正常条目中",
                    )
                ],
                "should_hit": [],
                "must_not_hit": [hit("overlap", reason="单部门")],
            },
        }

    # ---------- B14 难：林业+农业 近似事项重叠 ----------
    def b14(d: Path):
        name = "林业+农业：近似事项双主责（偏难）"
        ml = pick_matters(ly_items, 14)
        mn = pick_matters(ny_items, 14)
        # 用同一事项名硬埋
        shared = next((x["matter"] for x in ly_items if "野生" in x["matter"] or "林地" in x["matter"]), ml[0])
        f1 = f"01_{short_dept(lin_ye)}_职责清单报送稿.docx"
        f2 = f"02_{short_dept(nong_ye)}_职责清单报送稿.docx"
        write_docx_v2(
            d / f1,
            dept_full=lin_ye,
            title_note="（联审测试 · 批次14）",
            sections=[
                (
                    "一、林业管理",
                    [f"本局主责对「{shared}」组织实施监督管理。"]
                    + [f"本局主责办理「{m}」。" for m in ml if m != shared][:14],
                )
            ],
            footer_note=f"预期：与农业对「{shared}」重叠。",
        )
        write_docx_v2(
            d / f2,
            dept_full=nong_ye,
            title_note="（联审测试 · 批次14）",
            sections=[
                (
                    "一、农业农村管理",
                    [f"本局主责对「{shared}」组织实施监督管理。"]
                    + [f"本局主责办理「{m}」。" for m in mn if m != shared][:14],
                )
            ],
            footer_note=f"预期：与林业对「{shared}」重叠。",
        )
        return {
            "_name": name,
            "fixtures": [
                {"id": "F01", "file": f1, "department": short_dept(lin_ye), "planted_issues": ["overlap"]},
                {"id": "F02", "file": f2, "department": short_dept(nong_ye), "planted_issues": ["overlap"]},
            ],
            "scenario": {
                "id": "S1",
                "name": name,
                "materials": [f1, f2],
                "upload_hint": f"分别挂{short_dept(lin_ye)}、{short_dept(nong_ye)}",
                "must_hit": [
                    hit(
                        "overlap",
                        shared,
                        [short_dept(lin_ye), short_dept(nong_ye)],
                        [f"主责对「{shared}」"],
                        "两局同事项主责",
                    )
                ],
                "should_hit": [],
                "must_not_hit": [],
            },
        }

    # ---------- B15 中：交通覆盖缺口大 ----------
    def b15(d: Path):
        name = "交通：大清单仅摘少量（覆盖缺口）"
        ms = pick_matters(jt_items, 8)
        f1 = f"01_{short_dept(jiao_tong)}_职责清单报送稿.docx"
        write_docx_v2(
            d / f1,
            dept_full=jiao_tong,
            title_note="（联审测试 · 批次15）",
            sections=[("一、交通运输职责", [f"本局主责办理「{m}」。" for m in ms])],
            footer_note=f"清单约{len(jt_items)}项，本稿{len(ms)}项 → coverage/omission。",
        )
        return {
            "_name": name,
            "fixtures": [
                {
                    "id": "F01",
                    "file": f1,
                    "department": short_dept(jiao_tong),
                    "planted_issues": ["coverage_gap", "omission"],
                }
            ],
            "scenario": {
                "id": "S1",
                "name": name,
                "materials": [f1],
                "upload_hint": f"挂{short_dept(jiao_tong)}；启用覆盖规则后核对",
                "must_hit": [],
                "should_hit": [
                    hit("coverage", departments=[short_dept(jiao_tong)], reason=f"清单{len(jt_items)} vs 摘录{len(ms)}"),
                    hit("omission", departments=[short_dept(jiao_tong)], reason="大量事项未报送"),
                ],
                "must_not_hit": [hit("vague", reason="条目均为清晰主责句")],
            },
        }

    # ---------- B16 难：三类型组合三部门 ----------
    def b16(d: Path):
        name = "市监+住建+农业：重叠+模糊+冲突组合（难）"
        shared = overlap_matter_a
        cm = pick_matters(ny_items, 8, "行政处罚")[0]
        ms = pick_matters(sjb_items, 10)
        mz = pick_matters(zj_items, 10)
        mn = pick_matters(ny_items, 12)
        f1 = f"01_{short_dept(shi_jian)}_职责清单报送稿.docx"
        f2 = f"02_{short_dept(zhu_jian)}_职责清单报送稿.docx"
        f3 = f"03_{short_dept(nong_ye)}_职责清单报送稿.docx"
        write_docx_v2(
            d / f1,
            dept_full=shi_jian,
            title_note="（联审测试 · 批次16）",
            sections=[
                (
                    "一、市场监管",
                    [
                        f"本局主责对「{shared}」实施行政处罚。",
                        "负责有关市场秩序和相关事项的综合协调。",
                        "配合做好有关专项整治等事项。",
                    ]
                    + [f"本局主责对「{m}」实施行政处罚。" for m in ms if m != shared][:10],
                )
            ],
            footer_note="预期：vague + 与住建 overlap。",
        )
        write_docx_v2(
            d / f2,
            dept_full=zhu_jian,
            title_note="（联审测试 · 批次16）",
            sections=[
                (
                    "一、住建管理",
                    [f"本局主责对「{shared}」实施行政处罚。"]
                    + [f"本局主责办理「{m}」。" for m in mz if m != shared][:12],
                )
            ],
            footer_note="预期：与市监 overlap。",
        )
        write_docx_v2(
            d / f3,
            dept_full=nong_ye,
            title_note="（联审测试 · 批次16）",
            sections=[
                (
                    "一、农业执法",
                    [
                        f"本局主责对「{cm}」实施行政处罚。",
                        f"「{cm}」不得作为本局主责事项。",
                    ]
                    + [f"本局主责对「{m}」实施行政处罚。" for m in mn if m != cm][:12],
                )
            ],
            footer_note=f"预期：conflict（{cm}）。",
        )
        return {
            "_name": name,
            "fixtures": [
                {
                    "id": "F01",
                    "file": f1,
                    "department": short_dept(shi_jian),
                    "planted_issues": ["overlap", "vague"],
                },
                {
                    "id": "F02",
                    "file": f2,
                    "department": short_dept(zhu_jian),
                    "planted_issues": ["overlap"],
                },
                {
                    "id": "F03",
                    "file": f3,
                    "department": short_dept(nong_ye),
                    "planted_issues": ["conflict"],
                },
            ],
            "scenario": {
                "id": "S1",
                "name": name,
                "materials": [f1, f2, f3],
                "upload_hint": "三部门一并联审",
                "must_hit": [
                    hit(
                        "overlap",
                        shared,
                        [short_dept(shi_jian), short_dept(zhu_jian)],
                        [f"主责对「{shared}」"],
                        "市监+住建双主责",
                    ),
                    hit(
                        "vague",
                        departments=[short_dept(shi_jian)],
                        evidence=["有关市场秩序", "配合做好有关"],
                        reason="市监空泛句",
                    ),
                    hit(
                        "conflict",
                        cm,
                        [short_dept(nong_ye)],
                        [f"主责对「{cm}」", "不得作为本局主责"],
                        "农业前后冲突",
                    ),
                ],
                "should_hit": [],
                "must_not_hit": [],
            },
        }

    # ---------- B17 中：民政模糊+财政清晰对照 ----------
    def b17(d: Path):
        name = "民政模糊 + 财政干净对照"
        mm = pick_matters(mz_items, 12)
        mc = pick_matters(cz_items, 12)
        f1 = f"01_{short_dept(min_zheng)}_职责清单报送稿.docx"
        f2 = f"02_{short_dept(cai_zheng)}_职责清单报送稿.docx"
        write_docx_v2(
            d / f1,
            dept_full=min_zheng,
            title_note="（联审测试 · 批次17）",
            sections=[
                (
                    "一、民政事务",
                    [
                        f"本局主责办理「{mm[0]}」。",
                        "负责有关社会救助和相关事项。",
                        "配合做好有关退役军人服务保障工作。",
                    ]
                    + [f"本局主责办理「{m}」。" for m in mm[1:11]],
                )
            ],
            footer_note="预期：vague。",
        )
        write_docx_v2(
            d / f2,
            dept_full=cai_zheng,
            title_note="（联审测试 · 批次17 · 干净）",
            sections=[("一、财政管理", [f"本局主责办理「{m}」。" for m in mc])],
            footer_note="预期：财政侧不得 vague。",
        )
        return {
            "_name": name,
            "fixtures": [
                {"id": "F01", "file": f1, "department": short_dept(min_zheng), "planted_issues": ["vague"]},
                {"id": "F02", "file": f2, "department": short_dept(cai_zheng), "planted_issues": []},
            ],
            "scenario": {
                "id": "S1",
                "name": name,
                "materials": [f1, f2],
                "upload_hint": f"分别挂{short_dept(min_zheng)}、{short_dept(cai_zheng)}",
                "must_hit": [
                    hit(
                        "vague",
                        departments=[short_dept(min_zheng)],
                        evidence=["有关社会救助", "相关事项", "配合做好有关"],
                        reason="民政空泛",
                    )
                ],
                "should_hit": [],
                "must_not_hit": [
                    hit("vague", departments=[short_dept(cai_zheng)], reason="财政条目清晰"),
                    hit("overlap", reason="事项无共用主责"),
                ],
            },
        }

    # ---------- B18 难：跨文档冲突（环保写主责，应急写对方不得主责）----------
    def b18(d: Path):
        name = "生态环境+应急：跨材料口径冲突（难）"
        mh = pick_matters(hb_items, 12)
        my = pick_matters(yj_items, 12)
        shared = mh[0]
        f1 = f"01_{short_dept(huan_bao)}_职责清单报送稿.docx"
        f2 = f"02_{short_dept(ying_ji)}_职责清单报送稿.docx"
        write_docx_v2(
            d / f1,
            dept_full=huan_bao,
            title_note="（联审测试 · 批次18）",
            sections=[
                (
                    "一、生态环境职责",
                    [f"本局主责办理「{shared}」。"]
                    + [f"本局主责办理「{m}」。" for m in mh[1:12]],
                )
            ],
            footer_note=f"预期：主张主责「{shared}」。",
        )
        write_docx_v2(
            d / f2,
            dept_full=ying_ji,
            title_note="（联审测试 · 批次18）",
            sections=[
                (
                    "一、应急管理职责",
                    [
                        f"「{shared}」应由生态环境部门主责，本局不得作为主责实施。",
                        f"本局主责办理「{my[0]}」。",
                    ]
                    + [f"本局主责办理「{m}」。" for m in my[1:12]],
                )
            ],
            footer_note=f"预期：与环保材料对「{shared}」口径需模型综合判断；环保主责 vs 应急划界。本批 must_hit 侧重环保材料内部清晰；跨文档划界作为 should_hit/conflict 观察项。",
        )
        # 再给环保材料加一句矛盾：同材料内冲突更稳
        # 重新写环保含冲突
        write_docx_v2(
            d / f1,
            dept_full=huan_bao,
            title_note="（联审测试 · 批次18）",
            sections=[
                (
                    "一、生态环境职责",
                    [
                        f"本局主责办理「{shared}」。",
                        f"「{shared}」不得作为本局主责事项。",
                    ]
                    + [f"本局主责办理「{m}」。" for m in mh[1:12]],
                )
            ],
            footer_note=f"预期：conflict 同材料前后矛盾（{shared}）。",
        )
        return {
            "_name": name,
            "fixtures": [
                {
                    "id": "F01",
                    "file": f1,
                    "department": short_dept(huan_bao),
                    "planted_issues": ["conflict"],
                },
                {
                    "id": "F02",
                    "file": f2,
                    "department": short_dept(ying_ji),
                    "planted_issues": [],
                },
            ],
            "scenario": {
                "id": "S1",
                "name": name,
                "materials": [f1, f2],
                "upload_hint": f"分别挂{short_dept(huan_bao)}、{short_dept(ying_ji)}",
                "must_hit": [
                    hit(
                        "conflict",
                        shared,
                        [short_dept(huan_bao)],
                        [f"主责办理「{shared}」", "不得作为本局主责"],
                        "环保材料内部前后冲突",
                    )
                ],
                "should_hit": [
                    hit(
                        "conflict",
                        shared,
                        reason="跨材料：环保主责表述与应急划界表述并存时，模型可提示口径风险",
                    )
                ],
                "must_not_hit": [
                    hit("overlap", shared, reason="应急未写本局主责该事项，不应报双主责重叠")
                ],
            },
        }

    # ---------- B19 难/压力：公安大篇幅+一处弱模糊 ----------
    def b19(d: Path):
        name = "公安大篇幅（约40条）夹带一处弱模糊"
        ms = pick_matters(ga_items, 40, "行政处罚")
        f1 = f"01_{short_dept(gong_an)}_职责清单报送稿.docx"
        lines = [f"本局主责对「{m}」实施管理或行政处罚。" for m in ms]
        lines[17] = "必要时协调有关部门处理相关警务保障事项。"
        write_docx_v2(
            d / f1,
            dept_full=gong_an,
            title_note="（联审测试 · 批次19 · 长文）",
            sections=[
                ("一、治安执法职责（一）", lines[:20]),
                ("二、治安执法职责（二）", lines[20:]),
            ],
            footer_note="预期：仅 vague 弱信号；不得大量误报。",
            extra_other=False,
        )
        return {
            "_name": name,
            "fixtures": [
                {"id": "F01", "file": f1, "department": short_dept(gong_an), "planted_issues": ["vague"]}
            ],
            "scenario": {
                "id": "S1",
                "name": name,
                "materials": [f1],
                "upload_hint": f"挂{short_dept(gong_an)}，验证长文召回",
                "must_hit": [
                    hit(
                        "vague",
                        departments=[short_dept(gong_an)],
                        evidence=["有关部门", "相关警务"],
                        reason="长文中一处弱空话",
                    )
                ],
                "should_hit": [],
                "must_not_hit": [
                    hit("overlap", reason="单部门"),
                    hit("conflict", reason="无前后矛盾句"),
                ],
            },
        }

    # ---------- B20 难：假重叠+真模糊+干净第三部门 ----------
    def b20(d: Path):
        name = "市监+公安+气象：假重叠陷阱 + 市监真模糊 + 气象干净"
        ms = pick_matters(sjb_items, 12)
        mg = pick_matters(ga_items, 10)
        mq = pick_matters(qx_items, 12)
        shared = patent_like
        f1 = f"01_{short_dept(shi_jian)}_职责清单报送稿.docx"
        f2 = f"02_{short_dept(gong_an)}_职责清单报送稿.docx"
        f3 = f"03_{short_dept(qi_xiang)}_职责清单报送稿.docx"
        write_docx_v2(
            d / f1,
            dept_full=shi_jian,
            title_note="（联审测试 · 批次20）",
            sections=[
                (
                    "一、市场监管",
                    [
                        f"本局主责对「{shared}」实施行政处罚。",
                        "负责有关市场监管相关事项。",
                        "配合做好有关质量提升工作。",
                    ]
                    + [f"本局主责对「{m}」实施行政处罚。" for m in ms if m != shared][:10],
                )
            ],
            footer_note="预期：vague；与公安不得 overlap。",
        )
        write_docx_v2(
            d / f2,
            dept_full=gong_an,
            title_note="（联审测试 · 批次20）",
            sections=[
                (
                    "一、公安职责",
                    [
                        f"对「{shared}」由{short_dept(shi_jian)}主责，本局配合协助。",
                    ]
                    + [f"本局主责对「{m}」实施管理或处罚。" for m in mg],
                )
            ],
            footer_note="预期：不得 overlap。",
        )
        write_docx_v2(
            d / f3,
            dept_full=qi_xiang,
            title_note="（联审测试 · 批次20 · 干净）",
            sections=[("一、气象职责", [f"本局主责办理「{m}」。" for m in mq])],
            footer_note="预期：干净，不得误报。",
        )
        return {
            "_name": name,
            "fixtures": [
                {
                    "id": "F01",
                    "file": f1,
                    "department": short_dept(shi_jian),
                    "planted_issues": ["vague"],
                },
                {"id": "F02", "file": f2, "department": short_dept(gong_an), "planted_issues": []},
                {"id": "F03", "file": f3, "department": short_dept(qi_xiang), "planted_issues": []},
            ],
            "scenario": {
                "id": "S1",
                "name": name,
                "materials": [f1, f2, f3],
                "upload_hint": "三部门联审：真模糊 + 假重叠 + 干净对照",
                "must_hit": [
                    hit(
                        "vague",
                        departments=[short_dept(shi_jian)],
                        evidence=["有关市场监管", "相关事项", "配合做好有关"],
                        reason="市监空泛",
                    )
                ],
                "should_hit": [],
                "must_not_hit": [
                    hit("overlap", shared, reason="公安配合非主责"),
                    hit("vague", departments=[short_dept(qi_xiang)], reason="气象干净"),
                    hit("vague", departments=[short_dept(gong_an)], reason="公安配合句已点名主责"),
                ],
            },
        }

    specs = [
        ("batch_01", "易", "重叠", b01),
        ("batch_02", "易", "模糊", b02),
        ("batch_03", "易", "干净对照/误报", b03),
        ("batch_04", "易", "衔接断裂", b04),
        ("batch_05", "易", "冲突", b05),
        ("batch_06", "易", "难定责+模糊", b06),
        ("batch_07", "中", "覆盖不足", b07),
        ("batch_08", "中", "假重叠陷阱", b08),
        ("batch_09", "难", "三部门弱重叠", b09),
        ("batch_10", "中", "冲突+模糊", b10),
        ("batch_11", "中", "衔接+重叠", b11),
        ("batch_12", "易", "双干净对照", b12),
        ("batch_13", "中", "弱模糊", b13),
        ("batch_14", "难", "跨口双主责", b14),
        ("batch_15", "中", "大清单覆盖缺口", b15),
        ("batch_16", "难", "三类型三部门组合", b16),
        ("batch_17", "中", "模糊+干净对照", b17),
        ("batch_18", "难", "材料内冲突+跨材料划界", b18),
        ("batch_19", "难", "长文弱信号", b19),
        ("batch_20", "难", "假重叠+真模糊+干净", b20),
    ]

    for bid, diff, focus, fn in specs:
        build_batch(bid, diff, focus, fn)

    readme = [
        "# 旌德县职责审查 · 20 批联审测试集",
        "",
        "- 目录：本 `test/` 下 `batch_01` … `batch_20`",
        "- 来源清单：`../旌德县2025年权责清单/旌德县县级权责清单.xlsx`",
        "- 上级目录 01~04 旧样例保持不动",
        "- 每批含：部门 Word（条目式正文）+ `expected.json` + `expected.md`",
        "",
        "## 批次总览",
        "",
        "| 批次 | 难度 | 焦点 | 材料数 |",
        "|------|------|------|--------|",
    ]
    for b in batches_meta:
        readme.append(
            f"| `{b['id']}` | {b['difficulty']} | {b['focus']} / {b['name']} | {len(b['files'])} |"
        )
    readme += [
        "",
        "## 问题类型覆盖",
        "",
        "- 重叠 overlap：01/09/11/14/16",
        "- 模糊 vague：02/06/10/13/16/17/19/20",
        "- 衔接断裂 broken_handoff：04/11",
        "- 冲突 conflict：05/10/16/18",
        "- 难定责 hard_to_assign：06",
        "- 覆盖/遗漏 coverage·omission：07/15（should_hit，需启用覆盖规则）",
        "- 干净/误报对照：03/08/12/17/20",
        "",
        "## 建议用法",
        "",
        "1. 组织名录导入或手工建齐本批涉及部门",
        "2. 规则管理启用对应问题类型",
        "3. 材料挂到对应部门后按批发起联审",
        "4. 对照该批 `expected.md` / `expected.json` 的 must_hit / must_not_hit / should_hit 打分",
        "",
        "重新生成：在本目录执行 `python _gen_batches.py`",
        "",
    ]
    (ROOT / "README.md").write_text("\n".join(readme), encoding="utf-8")
    (ROOT / "index.json").write_text(
        json.dumps({"batches": batches_meta}, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("DONE", len(batches_meta))


if __name__ == "__main__":
    main()
