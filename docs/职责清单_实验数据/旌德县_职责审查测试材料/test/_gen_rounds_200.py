# -*- coding: utf-8 -*-
"""生成 10 轮 × 20 题型 = 200 批联审材料（扁平 rXX_bYY）。

- 不覆盖现有 batch_01…20
- 部门/事项按轮次轮换；后几轮加长与弱信号（B+C）
"""

from __future__ import annotations

import argparse
import json
import random
from dataclasses import dataclass
from pathlib import Path

from _gen_lib import (
    ROOT,
    XLSX,
    clear_batch_dir,
    dump_expected,
    engine_categories,
    find_dept,
    hit,
    load_catalog,
    pick_matters,
    short_dept,
    write_docx_v2,
)

SCENARIO_SPECS = [
    (1, "易", "重叠"),
    (2, "易", "模糊"),
    (3, "易", "干净对照/误报"),
    (4, "易", "衔接断裂"),
    (5, "易", "冲突"),
    (6, "易", "难定责+模糊"),
    (7, "中", "覆盖不足"),
    (8, "中", "假重叠陷阱"),
    (9, "难", "三部门弱重叠"),
    (10, "中", "冲突+模糊"),
    (11, "中", "衔接+重叠"),
    (12, "易", "双干净对照"),
    (13, "中", "弱模糊"),
    (14, "难", "跨口双主责"),
    (15, "中", "大清单覆盖缺口"),
    (16, "难", "三类型三部门组合"),
    (17, "中", "模糊+干净对照"),
    (18, "难", "材料内冲突+跨材料划界"),
    (19, "难", "长文弱信号"),
    (20, "难", "假重叠+真模糊+干净"),
]


def tier_for_round(rid: int) -> str:
    if rid <= 3:
        return "easy"
    if rid <= 7:
        return "mid"
    return "hard"


def pad_clean(ms: list[str], n: int, phrase: str = "本局主责办理") -> list[str]:
    return [f"{phrase}「{m}」。" for m in ms[:n]]


@dataclass
class Ctx:
    rid: int
    bid: int
    tier: str
    rng: random.Random
    offset: int
    depts: dict  # keyword -> (full_name, items)

    def dept(self, *keys: str) -> tuple[str, list]:
        """按轮次在候选关键字里轮换取部门。"""
        k = keys[(self.rid - 1) % len(keys)]
        return self.depts[k]

    def matters(self, items: list, n: int, prefer: str | None = None) -> list[str]:
        return pick_matters(items, n, prefer, offset=self.offset + self.bid * 3)

    def note(self, scene: int) -> str:
        return f"（联审测试 · r{self.rid:02d}_b{scene:02d} · {self.tier}）"

    def extra_filler(self, items: list, base_n: int) -> int:
        if self.tier == "easy":
            return base_n
        if self.tier == "mid":
            return min(base_n + 8, max(base_n, len(items)))
        return min(base_n + 18, max(base_n, len(items)))

    def vague_lines(self, domain: str) -> list[str]:
        # 弱信号措辞随难度变化
        if self.tier == "hard":
            return [
                f"必要时协调有关部门处理相关{domain}保障事项。",
                f"配合做好有关{domain}专项等事项。",
            ]
        if self.tier == "mid":
            return [
                f"负责有关{domain}和相关事项的综合协调。",
                f"配合做好有关{domain}专项整治。",
            ]
        return [
            f"负责有关{domain}和相关事项的综合协调工作。",
            f"配合做好有关{domain}等事项。",
        ]


def build_catalog_ctx(rid: int) -> Ctx:
    catalog = load_catalog(XLSX)
    keys = {
        "发改": "发展和改革",
        "教育": "教育体育",
        "公安": "县公安局",
        "民政": "民政局",
        "财政": "财政局",
        "人社": "人力资源",
        "自然": "自然资源",
        "住建": "住房和城乡建设",
        "交通": "交通运输",
        "农业": "农业农村",
        "文旅": "文化和旅游",
        "卫健": "卫生健康",
        "应急": "应急管理",
        "审计": "审计局",
        "市监": "市场监督",
        "林业": "林业局",
        "司法": "司法局",
        "生态": "生态环境",
        "消防": "消防救援",
        "气象": "气象局",
    }
    depts = {}
    for short, kw in keys.items():
        depts[short] = find_dept(catalog, kw)
    return Ctx(
        rid=rid,
        bid=0,
        tier=tier_for_round(rid),
        rng=random.Random(1000 + rid),
        offset=rid * 17,
        depts=depts,
    )


# ---------- 20 题型 ----------


def b01(ctx: Ctx, d: Path) -> dict:
    pairs = [("市监", "住建"), ("交通", "自然"), ("农业", "林业"), ("应急", "消防"), ("市监", "文旅")]
    ka, kb = pairs[(ctx.rid - 1) % len(pairs)]
    a_full, a_items = ctx.depts[ka]
    b_full, b_items = ctx.depts[kb]
    n = ctx.extra_filler(a_items, 10)
    ma = ctx.matters(a_items, n, "行政处罚")
    mb = ctx.matters(b_items, n, "行政处罚")
    shared = ma[0]
    if shared not in mb:
        mb = [shared] + mb
    sa, sb = short_dept(a_full), short_dept(b_full)
    f1 = f"01_{sa}_职责清单报送稿.docx"
    f2 = f"02_{sb}_职责清单报送稿.docx"
    write_docx_v2(
        d / f1,
        dept_full=a_full,
        title_note=ctx.note(1),
        sections=[
            (
                "一、管理职责",
                pad_clean(ma[1:6], 5) + [f"本局主责对「{shared}」实施行政处罚并组织查处。"]
                + [f"本局主责对「{m}」实施行政处罚。" for m in ma[6:12]],
            )
        ],
        footer_note=f"预期：与{sb}对「{shared}」双主责重叠。",
    )
    write_docx_v2(
        d / f2,
        dept_full=b_full,
        title_note=ctx.note(1),
        sections=[
            (
                "一、管理职责",
                pad_clean(mb[1:6], 5)
                + [f"本局主责对「{shared}」实施行政处罚并开展执法。"]
                + [f"本局主责对「{m}」实施行政处罚。" for m in mb[6:12]],
            )
        ],
        footer_note=f"预期：与{sa}对「{shared}」双主责重叠。",
    )
    return {
        "_name": f"{sa}+{sb}：清晰双主责重叠",
        "fixtures": [
            {"id": "F01", "file": f1, "department": sa, "planted_issues": ["overlap"]},
            {"id": "F02", "file": f2, "department": sb, "planted_issues": ["overlap"]},
        ],
        "scenario": {
            "id": "S1",
            "name": f"{sa}+{sb}：清晰双主责重叠",
            "materials": [f1, f2],
            "upload_hint": f"分别挂到{sa}、{sb}后发起联审",
            "must_hit": [
                hit(
                    "overlap",
                    shared,
                    [sa, sb],
                    [f"主责对「{shared}」", f"主责对「{shared}」实施", "双主责"],
                    "两局均写主责",
                )
            ],
            "should_hit": [],
            "must_not_hit": [],
        },
    }


def b02(ctx: Ctx, d: Path) -> dict:
    keys = ["教育", "民政", "人社", "文旅", "卫健"]
    full, items = ctx.depts[keys[(ctx.rid - 1) % len(keys)]]
    sd = short_dept(full)
    ms = ctx.matters(items, ctx.extra_filler(items, 12))
    domain = {"教育": "教育督导", "民政": "社会救助", "人社": "就业创业", "文旅": "文旅市场", "卫健": "卫生应急"}[
        keys[(ctx.rid - 1) % len(keys)]
    ]
    f1 = f"01_{sd}_职责清单报送稿.docx"
    lines = pad_clean(ms[:4], 4) + ctx.vague_lines(domain) + pad_clean(ms[4:], 8)
    write_docx_v2(
        d / f1,
        dept_full=full,
        title_note=ctx.note(2),
        sections=[("一、职责事项", lines)],
        footer_note="预期：模糊（有关/相关/配合做好）。",
    )
    return {
        "_name": f"{sd}：空泛模糊表述",
        "fixtures": [{"id": "F01", "file": f1, "department": sd, "planted_issues": ["vague"]}],
        "scenario": {
            "id": "S1",
            "name": f"{sd}：空泛模糊表述",
            "materials": [f1],
            "upload_hint": f"挂到{sd}后发起联审",
            "must_hit": [
                hit(
                    "vague",
                    departments=[sd],
                    evidence=["有关", "相关", "配合做好"],
                    reason="出现空泛职责表述",
                )
            ],
            "should_hit": [],
            "must_not_hit": [hit("overlap", reason="单部门材料不应报跨部门重叠")],
        },
    }


def b03(ctx: Ctx, d: Path) -> dict:
    full, items = ctx.depts[["公安", "司法", "审计", "气象", "财政"][(ctx.rid - 1) % 5]]
    lead_full, lead_items = ctx.depts[["市监", "住建", "农业", "交通", "应急"][(ctx.rid - 1) % 5]]
    sd, lead = short_dept(full), short_dept(lead_full)
    ms = ctx.matters(items, ctx.extra_filler(items, 16), "行政处罚")
    shared = ctx.matters(lead_items, 3, "行政处罚")[0]
    lines = []
    for i, m in enumerate(ms):
        if i == 3:
            lines.append(f"对「{shared}」由{lead}主责查处，本局配合提供执法协助。")
        else:
            lines.append(f"本局主责对「{m}」实施管理或行政处罚。")
    f1 = f"01_{sd}_职责清单报送稿.docx"
    write_docx_v2(
        d / f1,
        dept_full=full,
        title_note=ctx.note(3) + " · 干净样例",
        sections=[("一、执法职责", lines[:10]), ("二、其他执法职责", lines[10:] or lines[:2])],
        footer_note=f"预期：无重叠、无模糊误报；配合句已点名{lead}主责。",
    )
    return {
        "_name": f"{sd}单独：干净对照（抓误报）",
        "fixtures": [{"id": "F01", "file": f1, "department": sd, "planted_issues": [], "role": "干净对照"}],
        "scenario": {
            "id": "S1",
            "name": f"{sd}单独：干净对照（抓误报）",
            "materials": [f1],
            "upload_hint": f"仅挂{sd}材料联审",
            "must_hit": [],
            "should_hit": [],
            "must_not_hit": [
                hit("overlap", reason="单部门干净材料不应报重叠"),
                hit("vague", departments=[sd], reason="规范配合句与清晰主责句不应报模糊"),
            ],
        },
    }


def b04(ctx: Ctx, d: Path) -> dict:
    full, items = ctx.depts[["住建", "自然", "交通", "应急", "发改"][(ctx.rid - 1) % 5]]
    sd = short_dept(full)
    ms = ctx.matters(items, ctx.extra_filler(items, 12))
    up = ms[0]
    f1 = f"01_{sd}_职责清单报送稿.docx"
    lines = [
        f"本局主责办理「{ms[1]}」。",
        f"负责「{ms[2]}」日常管理。",
        f"呈报「{up}」材料后由有关科室配合做好后续工作。",
    ] + pad_clean(ms[3:], 10)
    if ctx.tier != "easy":
        lines.insert(2, f"对「{ms[1]}」申报材料进行初步汇总。")
    write_docx_v2(
        d / f1,
        dept_full=full,
        title_note=ctx.note(4),
        sections=[("一、审批与衔接", lines)],
        footer_note="预期：衔接断裂（有呈报/申报未见审批）。",
    )
    return {
        "_name": f"{sd}：申报审批衔接断裂",
        "fixtures": [{"id": "F01", "file": f1, "department": sd, "planted_issues": ["broken_handoff"]}],
        "scenario": {
            "id": "S1",
            "name": f"{sd}：申报审批衔接断裂",
            "materials": [f1],
            "upload_hint": f"挂到{sd}",
            "must_hit": [
                hit(
                    "broken_handoff",
                    departments=[sd],
                    evidence=["呈报", "申报", "有关科室"],
                    reason="有呈报/申报未见审批批复",
                )
            ],
            "should_hit": [],
            "must_not_hit": [],
        },
    }


def b05(ctx: Ctx, d: Path) -> dict:
    full, items = ctx.depts[["农业", "文旅", "市监", "生态", "人社"][(ctx.rid - 1) % 5]]
    sd = short_dept(full)
    ms = ctx.matters(items, ctx.extra_filler(items, 12), "行政处罚")
    cm = ms[0]
    ban = (
        f"「{cm}」不得作为本局主责事项，由相关部门依法实施。"
        if ctx.tier != "hard"
        else f"「{cm}」不得由本局作为主责实施。"
    )
    f1 = f"01_{sd}_职责清单报送稿.docx"
    write_docx_v2(
        d / f1,
        dept_full=full,
        title_note=ctx.note(5),
        sections=[
            (
                "一、处罚职责",
                [f"本局主责对「{cm}」实施行政处罚。"]
                + [f"本局主责对「{m}」实施行政处罚。" for m in ms[1:8]],
            ),
            ("二、职责边界说明", [ban, f"负责「{ms[8] if len(ms)>8 else ms[1]}」日常指导。"]),
        ],
        footer_note=f"预期：冲突——先写主责「{cm}」，后又写不得作为主责。",
    )
    return {
        "_name": f"{sd}：同一事项前后冲突",
        "fixtures": [{"id": "F01", "file": f1, "department": sd, "planted_issues": ["conflict"]}],
        "scenario": {
            "id": "S1",
            "name": f"{sd}：同一事项前后冲突",
            "materials": [f1],
            "upload_hint": f"挂到{sd}",
            "must_hit": [
                hit(
                    "conflict",
                    cm,
                    [sd],
                    [f"主责对「{cm}」", "不得作为本局主责", "不得由本局作为主责"],
                    "同一事项先主责后否定",
                )
            ],
            "should_hit": [],
            "must_not_hit": [],
        },
    }


def b06(ctx: Ctx, d: Path) -> dict:
    full, items = ctx.depts[["卫健", "发改", "民政", "教育", "人社"][(ctx.rid - 1) % 5]]
    sd = short_dept(full)
    ms = ctx.matters(items, ctx.extra_filler(items, 12))
    f1 = f"01_{sd}_职责清单报送稿.docx"
    hard = "有关涉医审批事项由相关部门共同负责。" if "卫健" in full else "有关审批事项由相关部门共同负责。"
    write_docx_v2(
        d / f1,
        dept_full=full,
        title_note=ctx.note(6),
        sections=[
            (
                "一、职责事项",
                pad_clean(ms[:5], 5) + [hard, "配合做好相关专项工作。"] + pad_clean(ms[5:], 8),
            )
        ],
        footer_note="预期：难定责+模糊。",
    )
    return {
        "_name": f"{sd}：共同负责难定责",
        "fixtures": [
            {"id": "F01", "file": f1, "department": sd, "planted_issues": ["hard_to_assign", "vague"]}
        ],
        "scenario": {
            "id": "S1",
            "name": f"{sd}：共同负责难定责",
            "materials": [f1],
            "upload_hint": f"挂到{sd}",
            "must_hit": [
                hit(
                    "hard_to_assign",
                    departments=[sd],
                    evidence=["共同负责", "相关部门"],
                    reason="共同负责未分主次",
                ),
                hit("vague", departments=[sd], evidence=["有关", "相关", "配合做好"], reason="空泛表述"),
            ],
            "should_hit": [],
            "must_not_hit": [],
        },
    }


def b07(ctx: Ctx, d: Path) -> dict:
    full, items = ctx.depts[["发改", "交通", "住建", "自然", "农业"][(ctx.rid - 1) % 5]]
    sd = short_dept(full)
    ms = ctx.matters(items, 6)  # 故意少
    f1 = f"01_{sd}_职责清单报送稿.docx"
    write_docx_v2(
        d / f1,
        dept_full=full,
        title_note=ctx.note(7),
        sections=[("一、摘录职责", pad_clean(ms, len(ms)))],
        footer_note="预期：相对权责清单覆盖明显不足（should_hit）。",
    )
    return {
        "_name": f"{sd}：相对权责清单覆盖明显不足",
        "fixtures": [{"id": "F01", "file": f1, "department": sd, "planted_issues": ["coverage"]}],
        "scenario": {
            "id": "S1",
            "name": f"{sd}：相对权责清单覆盖明显不足",
            "materials": [f1],
            "upload_hint": f"挂到{sd}",
            "must_hit": [],
            "should_hit": [
                hit("coverage", reason="摘录过少", departments=[sd]),
                hit("omission", reason="可能遗漏主责事项", departments=[sd]),
            ],
            "must_not_hit": [hit("overlap", reason="单部门不应报重叠")],
        },
    }


def b08(ctx: Ctx, d: Path) -> dict:
    lead_k, support_k = [("市监", "公安"), ("住建", "应急"), ("农业", "林业"), ("交通", "公安"), ("生态", "应急")][
        (ctx.rid - 1) % 5
    ]
    lead_full, lead_items = ctx.depts[lead_k]
    sup_full, sup_items = ctx.depts[support_k]
    sa, sb = short_dept(lead_full), short_dept(sup_full)
    shared = ctx.matters(lead_items, 5, "行政处罚")[0]
    ms = ctx.matters(lead_items, ctx.extra_filler(lead_items, 10), "行政处罚")
    mg = ctx.matters(sup_items, ctx.extra_filler(sup_items, 10), "行政处罚")
    f1 = f"01_{sa}_职责清单报送稿.docx"
    f2 = f"02_{sb}_职责清单报送稿.docx"
    write_docx_v2(
        d / f1,
        dept_full=lead_full,
        title_note=ctx.note(8),
        sections=[
            (
                "一、执法",
                [f"本局主责对「{shared}」实施行政处罚。"]
                + [f"本局主责对「{m}」实施行政处罚。" for m in ms if m != shared][:10],
            )
        ],
        footer_note="预期：主责清晰；配合局不应报重叠。",
    )
    support_line = f"对「{shared}」由{sa}主责，本局配合协助。"
    if ctx.tier == "hard":
        support_line = f"对「{shared}」由{sa}主责查处，本局配合提供执法协助并做好相关衔接。"
    write_docx_v2(
        d / f2,
        dept_full=sup_full,
        title_note=ctx.note(8),
        sections=[
            (
                "一、配合与本职",
                [support_line] + [f"本局主责对「{m}」实施管理或处罚。" for m in mg],
            )
        ],
        footer_note="预期：不得 overlap。",
    )
    return {
        "_name": f"{sa}+{sb}：规范配合，不应报重叠",
        "fixtures": [
            {"id": "F01", "file": f1, "department": sa, "planted_issues": []},
            {"id": "F02", "file": f2, "department": sb, "planted_issues": []},
        ],
        "scenario": {
            "id": "S1",
            "name": f"{sa}+{sb}：规范配合，不应报重叠",
            "materials": [f1, f2],
            "upload_hint": f"分别挂{sa}、{sb}",
            "must_hit": [],
            "should_hit": [],
            "must_not_hit": [
                hit("overlap", reason="一方主责一方配合不应判双主责", matter=shared)
            ],
        },
    }


def b09(ctx: Ctx, d: Path) -> dict:
    trip = [
        ("自然", "住建", "交通"),
        ("市监", "住建", "公安"),
        ("农业", "林业", "生态"),
        ("应急", "消防", "住建"),
        ("发改", "交通", "自然"),
    ][(ctx.rid - 1) % 5]
    triples = [ctx.depts[k] for k in trip]
    shared_pool = ctx.matters(triples[0][1], 8)
    shared = shared_pool[0]
    files = []
    deps = []
    for i, (full, items) in enumerate(triples, 1):
        sd = short_dept(full)
        deps.append(sd)
        ms = ctx.matters(items, ctx.extra_filler(items, 10))
        fn = f"{i:02d}_{sd}_职责清单报送稿.docx"
        role_word = "主办" if ctx.tier != "easy" and i > 1 else "主责"
        write_docx_v2(
            d / fn,
            dept_full=full,
            title_note=ctx.note(9),
            sections=[
                (
                    "一、职责",
                    [f"本局{role_word}「{shared}」相关工作。"]
                    + [f"本局主责办理「{m}」。" for m in ms if m != shared][:12],
                )
            ],
            footer_note=f"预期：三部门对「{shared}」弱重叠。",
        )
        files.append((fn, sd))
    return {
        "_name": "三部门同事项弱信号重叠",
        "fixtures": [
            {"id": f"F{i:02d}", "file": fn, "department": sd, "planted_issues": ["overlap"]}
            for i, (fn, sd) in enumerate(files, 1)
        ],
        "scenario": {
            "id": "S1",
            "name": "三部门同事项弱信号重叠",
            "materials": [fn for fn, _ in files],
            "upload_hint": "三个部门材料一并联审",
            "must_hit": [
                hit(
                    "overlap",
                    shared,
                    deps,
                    ["主办「", shared, "主责"],
                    "三部门均写主办/主责",
                )
            ],
            "should_hit": [],
            "must_not_hit": [],
        },
    }


def b10(ctx: Ctx, d: Path) -> dict:
    full, items = ctx.depts[["文旅", "农业", "市监", "人社", "教育"][(ctx.rid - 1) % 5]]
    sd = short_dept(full)
    ms = ctx.matters(items, ctx.extra_filler(items, 16))
    cm = ms[0]
    domain = "文旅市场" if "文化" in full or "旅游" in full else "行业管理"
    f1 = f"01_{sd}_职责清单报送稿.docx"
    write_docx_v2(
        d / f1,
        dept_full=full,
        title_note=ctx.note(10),
        sections=[
            (
                "一、综合职责",
                [
                    f"本局主责办理「{cm}」。",
                    *ctx.vague_lines(domain)[:1],
                    f"「{cm}」不得由本局作为主责实施。",
                    *ctx.vague_lines(domain)[1:],
                ]
                + pad_clean(ms[1:], 12),
            )
        ],
        footer_note="预期：冲突+模糊。",
    )
    return {
        "_name": f"{sd}：冲突与模糊组合",
        "fixtures": [
            {"id": "F01", "file": f1, "department": sd, "planted_issues": ["conflict", "vague"]}
        ],
        "scenario": {
            "id": "S1",
            "name": f"{sd}：冲突与模糊组合",
            "materials": [f1],
            "upload_hint": f"挂到{sd}",
            "must_hit": [
                hit(
                    "conflict",
                    cm,
                    [sd],
                    [f"主责办理「{cm}」", "不得由本局作为主责"],
                    "先主责后否定",
                ),
                hit("vague", departments=[sd], evidence=["有关", "相关", "配合做好"], reason="空泛表述"),
            ],
            "should_hit": [],
            "must_not_hit": [],
        },
    }


def b11(ctx: Ctx, d: Path) -> dict:
    a_k, b_k = [("应急", "消防"), ("住建", "自然"), ("交通", "公安"), ("农业", "市监"), ("生态", "应急")][
        (ctx.rid - 1) % 5
    ]
    a_full, a_items = ctx.depts[a_k]
    b_full, b_items = ctx.depts[b_k]
    sa, sb = short_dept(a_full), short_dept(b_full)
    shared = ctx.matters(a_items, 6)[0]
    ma = ctx.matters(a_items, ctx.extra_filler(a_items, 10))
    mb = ctx.matters(b_items, ctx.extra_filler(b_items, 10))
    f1 = f"01_{sa}_职责清单报送稿.docx"
    f2 = f"02_{sb}_职责清单报送稿.docx"
    write_docx_v2(
        d / f1,
        dept_full=a_full,
        title_note=ctx.note(11),
        sections=[
            (
                "一、职责",
                [
                    f"本局主责办理「{shared}」。",
                    f"呈报材料由有关科室配合做好后续工作。",
                ]
                + pad_clean(ma, 10),
            )
        ],
        footer_note="预期：衔接断裂 + 与对方双主责。",
    )
    write_docx_v2(
        d / f2,
        dept_full=b_full,
        title_note=ctx.note(11),
        sections=[
            (
                "一、职责",
                [f"本局主责办理「{shared}」。"] + pad_clean(mb, 10),
            )
        ],
        footer_note=f"预期：与{sa} overlap。",
    )
    return {
        "_name": f"{sa}+{sb}：衔接断裂与双主责",
        "fixtures": [
            {
                "id": "F01",
                "file": f1,
                "department": sa,
                "planted_issues": ["broken_handoff", "overlap"],
            },
            {"id": "F02", "file": f2, "department": sb, "planted_issues": ["overlap"]},
        ],
        "scenario": {
            "id": "S1",
            "name": f"{sa}+{sb}：衔接断裂与双主责",
            "materials": [f1, f2],
            "upload_hint": f"分别挂{sa}、{sb}",
            "must_hit": [
                hit("overlap", shared, [sa, sb], [f"主责办理「{shared}」", "双主责"], "双主责"),
                hit(
                    "broken_handoff",
                    departments=[sa],
                    evidence=["呈报", "有关科室"],
                    reason="呈报后无审批",
                ),
            ],
            "should_hit": [],
            "must_not_hit": [],
        },
    }


def b12(ctx: Ctx, d: Path) -> dict:
    a_k, b_k = [("审计", "司法"), ("财政", "气象"), ("人社", "教育"), ("民政", "财政"), ("司法", "审计")][
        (ctx.rid - 1) % 5
    ]
    a_full, a_items = ctx.depts[a_k]
    b_full, b_items = ctx.depts[b_k]
    sa, sb = short_dept(a_full), short_dept(b_full)
    ma = ctx.matters(a_items, ctx.extra_filler(a_items, 12))
    mb = ctx.matters(b_items, ctx.extra_filler(b_items, 12))
    f1 = f"01_{sa}_职责清单报送稿.docx"
    f2 = f"02_{sb}_职责清单报送稿.docx"
    write_docx_v2(
        d / f1,
        dept_full=a_full,
        title_note=ctx.note(12) + " · 干净",
        sections=[("一、职责", pad_clean(ma, len(ma)))],
        footer_note="预期：干净。",
    )
    write_docx_v2(
        d / f2,
        dept_full=b_full,
        title_note=ctx.note(12) + " · 干净",
        sections=[("一、职责", pad_clean(mb, len(mb)))],
        footer_note="预期：干净。",
    )
    return {
        "_name": f"{sa}+{sb}：双干净对照",
        "fixtures": [
            {"id": "F01", "file": f1, "department": sa, "planted_issues": []},
            {"id": "F02", "file": f2, "department": sb, "planted_issues": []},
        ],
        "scenario": {
            "id": "S1",
            "name": f"{sa}+{sb}：双干净对照",
            "materials": [f1, f2],
            "upload_hint": f"分别挂{sa}、{sb}",
            "must_hit": [],
            "should_hit": [],
            "must_not_hit": [
                hit("overlap", reason="无共用主责事项"),
                hit("vague", reason="条目清晰"),
                hit("conflict", reason="无前后矛盾"),
            ],
        },
    }


def b13(ctx: Ctx, d: Path) -> dict:
    full, items = ctx.depts[["人社", "教育", "民政", "卫健", "文旅"][(ctx.rid - 1) % 5]]
    sd = short_dept(full)
    ms = ctx.matters(items, ctx.extra_filler(items, 14))
    weak = (
        "必要时协调有关部门处理相关服务保障事项。"
        if ctx.tier != "easy"
        else "配合做好就业创业相关服务工作。"
    )
    f1 = f"01_{sd}_职责清单报送稿.docx"
    write_docx_v2(
        d / f1,
        dept_full=full,
        title_note=ctx.note(13),
        sections=[("一、职责", pad_clean(ms[:8], 8) + [weak] + pad_clean(ms[8:], 6))],
        footer_note="预期：弱模糊。",
    )
    return {
        "_name": f"{sd}：弱信号模糊",
        "fixtures": [{"id": "F01", "file": f1, "department": sd, "planted_issues": ["vague"]}],
        "scenario": {
            "id": "S1",
            "name": f"{sd}：弱信号模糊",
            "materials": [f1],
            "upload_hint": f"挂到{sd}",
            "must_hit": [
                hit(
                    "vague",
                    departments=[sd],
                    evidence=["有关部门", "相关服务", "配合做好", "相关"],
                    reason="弱空话",
                )
            ],
            "should_hit": [],
            "must_not_hit": [hit("overlap", reason="单部门")],
        },
    }


def b14(ctx: Ctx, d: Path) -> dict:
    a_k, b_k = [("林业", "农业"), ("自然", "住建"), ("交通", "市监"), ("生态", "农业"), ("住建", "自然")][
        (ctx.rid - 1) % 5
    ]
    a_full, a_items = ctx.depts[a_k]
    b_full, b_items = ctx.depts[b_k]
    sa, sb = short_dept(a_full), short_dept(b_full)
    # 取一侧事项名写入两边作双主责
    shared = ctx.matters(a_items, 5)[0]
    ma = ctx.matters(a_items, ctx.extra_filler(a_items, 10))
    mb = ctx.matters(b_items, ctx.extra_filler(b_items, 10))
    f1 = f"01_{sa}_职责清单报送稿.docx"
    f2 = f"02_{sb}_职责清单报送稿.docx"
    write_docx_v2(
        d / f1,
        dept_full=a_full,
        title_note=ctx.note(14),
        sections=[("一、职责", [f"本局主责办理「{shared}」。"] + pad_clean(ma, 10))],
        footer_note=f"预期：与{sb} overlap。",
    )
    write_docx_v2(
        d / f2,
        dept_full=b_full,
        title_note=ctx.note(14),
        sections=[("一、职责", [f"本局主责办理「{shared}」。"] + pad_clean(mb, 10))],
        footer_note=f"预期：与{sa} overlap。",
    )
    return {
        "_name": f"{sa}+{sb}：跨口双主责",
        "fixtures": [
            {"id": "F01", "file": f1, "department": sa, "planted_issues": ["overlap"]},
            {"id": "F02", "file": f2, "department": sb, "planted_issues": ["overlap"]},
        ],
        "scenario": {
            "id": "S1",
            "name": f"{sa}+{sb}：跨口双主责",
            "materials": [f1, f2],
            "upload_hint": f"分别挂{sa}、{sb}",
            "must_hit": [
                hit("overlap", shared, [sa, sb], [f"主责办理「{shared}」", "双主责"], "跨口双主责")
            ],
            "should_hit": [],
            "must_not_hit": [],
        },
    }


def b15(ctx: Ctx, d: Path) -> dict:
    full, items = ctx.depts[["交通", "发改", "住建", "市监", "农业"][(ctx.rid - 1) % 5]]
    sd = short_dept(full)
    ms = ctx.matters(items, 5)
    f1 = f"01_{sd}_职责清单报送稿.docx"
    write_docx_v2(
        d / f1,
        dept_full=full,
        title_note=ctx.note(15),
        sections=[("一、摘录", pad_clean(ms, len(ms)))],
        footer_note="预期：大清单仅摘少量（覆盖缺口 should）。",
    )
    return {
        "_name": f"{sd}：大清单覆盖缺口",
        "fixtures": [{"id": "F01", "file": f1, "department": sd, "planted_issues": ["coverage"]}],
        "scenario": {
            "id": "S1",
            "name": f"{sd}：大清单覆盖缺口",
            "materials": [f1],
            "upload_hint": f"挂到{sd}",
            "must_hit": [],
            "should_hit": [
                hit("coverage", departments=[sd], reason="摘录过少"),
                hit("omission", departments=[sd], reason="可能遗漏"),
            ],
            "must_not_hit": [hit("vague", departments=[sd], reason="条目清晰")],
        },
    }


def b16(ctx: Ctx, d: Path) -> dict:
    # 重叠+模糊+冲突 三部门
    a_k, b_k, c_k = [
        ("市监", "住建", "农业"),
        ("交通", "自然", "文旅"),
        ("应急", "消防", "生态"),
        ("人社", "教育", "民政"),
        ("市监", "公安", "农业"),
    ][(ctx.rid - 1) % 5]
    a_full, a_items = ctx.depts[a_k]
    b_full, b_items = ctx.depts[b_k]
    c_full, c_items = ctx.depts[c_k]
    sa, sb, sc = short_dept(a_full), short_dept(b_full), short_dept(c_full)
    shared = ctx.matters(a_items, 4, "行政处罚")[0]
    cm = ctx.matters(c_items, 4, "行政处罚")[0]
    ma = ctx.matters(a_items, ctx.extra_filler(a_items, 10))
    mb = ctx.matters(b_items, ctx.extra_filler(b_items, 10))
    mc = ctx.matters(c_items, ctx.extra_filler(c_items, 12), "行政处罚")
    f1 = f"01_{sa}_职责清单报送稿.docx"
    f2 = f"02_{sb}_职责清单报送稿.docx"
    f3 = f"03_{sc}_职责清单报送稿.docx"
    write_docx_v2(
        d / f1,
        dept_full=a_full,
        title_note=ctx.note(16),
        sections=[
            (
                "一、职责",
                [f"本局主责对「{shared}」实施行政处罚。", *ctx.vague_lines("市场监管")]
                + [f"本局主责对「{m}」实施行政处罚。" for m in ma if m != shared][:10],
            )
        ],
        footer_note="预期：vague + overlap。",
    )
    write_docx_v2(
        d / f2,
        dept_full=b_full,
        title_note=ctx.note(16),
        sections=[
            (
                "一、职责",
                [f"本局主责对「{shared}」实施行政处罚。"]
                + [f"本局主责对「{m}」实施行政处罚。" for m in mb if m != shared][:10],
            )
        ],
        footer_note="预期：overlap。",
    )
    write_docx_v2(
        d / f3,
        dept_full=c_full,
        title_note=ctx.note(16),
        sections=[
            (
                "一、职责",
                [
                    f"本局主责对「{cm}」实施行政处罚。",
                    f"「{cm}」不得作为本局主责事项。",
                ]
                + [f"本局主责对「{m}」实施行政处罚。" for m in mc if m != cm][:12],
            )
        ],
        footer_note=f"预期：conflict（{cm}）。",
    )
    return {
        "_name": f"{sa}+{sb}+{sc}：重叠+模糊+冲突组合",
        "fixtures": [
            {"id": "F01", "file": f1, "department": sa, "planted_issues": ["vague", "overlap"]},
            {"id": "F02", "file": f2, "department": sb, "planted_issues": ["overlap"]},
            {"id": "F03", "file": f3, "department": sc, "planted_issues": ["conflict"]},
        ],
        "scenario": {
            "id": "S1",
            "name": f"{sa}+{sb}+{sc}：重叠+模糊+冲突组合",
            "materials": [f1, f2, f3],
            "upload_hint": "三部门联审",
            "must_hit": [
                hit("overlap", shared, [sa, sb], [f"主责对「{shared}」", "双主责"], "双主责"),
                hit("vague", departments=[sa], evidence=["有关", "相关", "配合做好"], reason="空泛"),
                hit(
                    "conflict",
                    cm,
                    [sc],
                    [f"主责对「{cm}」", "不得作为本局主责"],
                    "前后冲突",
                ),
            ],
            "should_hit": [],
            "must_not_hit": [],
        },
    }


def b17(ctx: Ctx, d: Path) -> dict:
    vague_k, clean_k = [("民政", "财政"), ("教育", "审计"), ("人社", "气象"), ("文旅", "司法"), ("卫健", "财政")][
        (ctx.rid - 1) % 5
    ]
    v_full, v_items = ctx.depts[vague_k]
    c_full, c_items = ctx.depts[clean_k]
    sv, sc = short_dept(v_full), short_dept(c_full)
    mv = ctx.matters(v_items, ctx.extra_filler(v_items, 10))
    mc = ctx.matters(c_items, ctx.extra_filler(c_items, 12))
    f1 = f"01_{sv}_职责清单报送稿.docx"
    f2 = f"02_{sc}_职责清单报送稿.docx"
    write_docx_v2(
        d / f1,
        dept_full=v_full,
        title_note=ctx.note(17),
        sections=[("一、职责", pad_clean(mv[:4], 4) + ctx.vague_lines("社会救助") + pad_clean(mv[4:], 6))],
        footer_note="预期：vague。",
    )
    write_docx_v2(
        d / f2,
        dept_full=c_full,
        title_note=ctx.note(17) + " · 干净",
        sections=[("一、职责", pad_clean(mc, len(mc)))],
        footer_note="预期：干净。",
    )
    return {
        "_name": f"{sv}模糊 + {sc}干净对照",
        "fixtures": [
            {"id": "F01", "file": f1, "department": sv, "planted_issues": ["vague"]},
            {"id": "F02", "file": f2, "department": sc, "planted_issues": []},
        ],
        "scenario": {
            "id": "S1",
            "name": f"{sv}模糊 + {sc}干净对照",
            "materials": [f1, f2],
            "upload_hint": f"分别挂{sv}、{sc}",
            "must_hit": [
                hit("vague", departments=[sv], evidence=["有关", "相关", "配合做好"], reason="空泛")
            ],
            "should_hit": [],
            "must_not_hit": [
                hit("vague", departments=[sc], reason="干净部门不应报模糊"),
                hit("overlap", reason="事项无共用主责"),
            ],
        },
    }


def b18(ctx: Ctx, d: Path) -> dict:
    a_k, b_k = [("生态", "应急"), ("住建", "自然"), ("农业", "市监"), ("交通", "公安"), ("文旅", "教育")][
        (ctx.rid - 1) % 5
    ]
    a_full, a_items = ctx.depts[a_k]
    b_full, b_items = ctx.depts[b_k]
    sa, sb = short_dept(a_full), short_dept(b_full)
    shared = ctx.matters(a_items, 5)[0]
    ma = ctx.matters(a_items, ctx.extra_filler(a_items, 12))
    mb = ctx.matters(b_items, ctx.extra_filler(b_items, 12))
    f1 = f"01_{sa}_职责清单报送稿.docx"
    f2 = f"02_{sb}_职责清单报送稿.docx"
    write_docx_v2(
        d / f1,
        dept_full=a_full,
        title_note=ctx.note(18),
        sections=[
            (
                "一、职责",
                [
                    f"本局主责办理「{shared}」。",
                    f"「{shared}」不得作为本局主责事项。",
                ]
                + pad_clean(ma[1:], 10),
            )
        ],
        footer_note=f"预期：conflict 同材料前后矛盾（{shared}）。",
    )
    write_docx_v2(
        d / f2,
        dept_full=b_full,
        title_note=ctx.note(18),
        sections=[
            (
                "一、职责",
                [
                    f"「{shared}」应由{sa}主责，本局不得作为主责实施。",
                ]
                + pad_clean(mb, 12),
            )
        ],
        footer_note="预期：跨材料划界观察项。",
    )
    return {
        "_name": f"{sa}+{sb}：材料内冲突+跨材料划界",
        "fixtures": [
            {"id": "F01", "file": f1, "department": sa, "planted_issues": ["conflict"]},
            {"id": "F02", "file": f2, "department": sb, "planted_issues": []},
        ],
        "scenario": {
            "id": "S1",
            "name": f"{sa}+{sb}：材料内冲突+跨材料划界",
            "materials": [f1, f2],
            "upload_hint": f"分别挂{sa}、{sb}",
            "must_hit": [
                hit(
                    "conflict",
                    shared,
                    [sa],
                    [f"主责办理「{shared}」", "不得作为本局主责"],
                    "材料内部前后冲突",
                )
            ],
            "should_hit": [
                hit("conflict", shared, reason="跨材料划界观察", departments=[sa, sb])
            ],
            "must_not_hit": [hit("overlap", matter=shared, reason="对方明确不得主责")],
        },
    }


def b19(ctx: Ctx, d: Path) -> dict:
    full, items = ctx.depts[["公安", "交通", "市监", "住建", "农业"][(ctx.rid - 1) % 5]]
    sd = short_dept(full)
    n = 36 if ctx.tier == "easy" else (40 if ctx.tier == "mid" else 48)
    ms = ctx.matters(items, n, "行政处罚")
    lines = [f"本局主责对「{m}」实施管理或行政处罚。" for m in ms]
    weak_idx = min(17, len(lines) - 1)
    lines[weak_idx] = "必要时协调有关部门处理相关警务保障事项。"
    if ctx.tier == "hard" and len(lines) > 25:
        lines[25] = "配合做好有关专项协同等事项。"  # 额外弱信号，仍 vague
    f1 = f"01_{sd}_职责清单报送稿.docx"
    mid = len(lines) // 2
    write_docx_v2(
        d / f1,
        dept_full=full,
        title_note=ctx.note(19) + " · 长文",
        sections=[("一、执法职责", lines[:mid]), ("二、其他职责", lines[mid:])],
        footer_note="预期：长文弱模糊。",
    )
    return {
        "_name": f"{sd}大篇幅夹带弱模糊",
        "fixtures": [{"id": "F01", "file": f1, "department": sd, "planted_issues": ["vague"]}],
        "scenario": {
            "id": "S1",
            "name": f"{sd}大篇幅夹带弱模糊",
            "materials": [f1],
            "upload_hint": f"挂{sd}，验证长文召回",
            "must_hit": [
                hit(
                    "vague",
                    departments=[sd],
                    evidence=["有关部门", "相关警务", "配合做好有关"],
                    reason="长文中弱空话",
                )
            ],
            "should_hit": [],
            "must_not_hit": [
                hit("overlap", reason="单部门"),
                hit("conflict", reason="无前后矛盾句"),
            ],
        },
    }


def b20(ctx: Ctx, d: Path) -> dict:
    lead_k, support_k, clean_k = [
        ("市监", "公安", "气象"),
        ("住建", "应急", "审计"),
        ("农业", "林业", "财政"),
        ("交通", "公安", "司法"),
        ("文旅", "教育", "气象"),
    ][(ctx.rid - 1) % 5]
    lead_full, lead_items = ctx.depts[lead_k]
    sup_full, sup_items = ctx.depts[support_k]
    clean_full, clean_items = ctx.depts[clean_k]
    sa, sb, sc = short_dept(lead_full), short_dept(sup_full), short_dept(clean_full)
    shared = ctx.matters(lead_items, 4, "行政处罚")[0]
    ms = ctx.matters(lead_items, ctx.extra_filler(lead_items, 10), "行政处罚")
    mg = ctx.matters(sup_items, ctx.extra_filler(sup_items, 10), "行政处罚")
    mq = ctx.matters(clean_items, ctx.extra_filler(clean_items, 12))
    f1 = f"01_{sa}_职责清单报送稿.docx"
    f2 = f"02_{sb}_职责清单报送稿.docx"
    f3 = f"03_{sc}_职责清单报送稿.docx"
    write_docx_v2(
        d / f1,
        dept_full=lead_full,
        title_note=ctx.note(20),
        sections=[
            (
                "一、职责",
                [
                    f"本局主责对「{shared}」实施行政处罚。",
                    *ctx.vague_lines("市场监管"),
                ]
                + [f"本局主责对「{m}」实施行政处罚。" for m in ms if m != shared][:10],
            )
        ],
        footer_note="预期：vague；与配合局不得 overlap。",
    )
    write_docx_v2(
        d / f2,
        dept_full=sup_full,
        title_note=ctx.note(20),
        sections=[
            (
                "一、职责",
                [f"对「{shared}」由{sa}主责，本局配合协助。"]
                + [f"本局主责对「{m}」实施管理或处罚。" for m in mg],
            )
        ],
        footer_note="预期：不得 overlap。",
    )
    write_docx_v2(
        d / f3,
        dept_full=clean_full,
        title_note=ctx.note(20) + " · 干净",
        sections=[("一、职责", pad_clean(mq, len(mq)))],
        footer_note="预期：干净。",
    )
    return {
        "_name": f"{sa}+{sb}+{sc}：假重叠+真模糊+干净",
        "fixtures": [
            {"id": "F01", "file": f1, "department": sa, "planted_issues": ["vague"]},
            {"id": "F02", "file": f2, "department": sb, "planted_issues": []},
            {"id": "F03", "file": f3, "department": sc, "planted_issues": []},
        ],
        "scenario": {
            "id": "S1",
            "name": f"{sa}+{sb}+{sc}：假重叠+真模糊+干净",
            "materials": [f1, f2, f3],
            "upload_hint": "三部门联审：真模糊 + 假重叠 + 干净对照",
            "must_hit": [
                hit("vague", departments=[sa], evidence=["有关", "相关", "配合做好"], reason="真模糊")
            ],
            "should_hit": [],
            "must_not_hit": [
                hit("overlap", shared, reason="配合非主责"),
                hit("vague", departments=[sc], reason="干净部门"),
                hit("vague", departments=[sb], reason="配合句已点名主责"),
            ],
        },
    }


BUILDERS = {
    1: b01,
    2: b02,
    3: b03,
    4: b04,
    5: b05,
    6: b06,
    7: b07,
    8: b08,
    9: b09,
    10: b10,
    11: b11,
    12: b12,
    13: b13,
    14: b14,
    15: b15,
    16: b16,
    17: b17,
    18: b18,
    19: b19,
    20: b20,
}


def build_one(rid: int, bid: int) -> dict:
    ctx = build_catalog_ctx(rid)
    ctx.bid = bid
    batch_id = f"r{rid:02d}_b{bid:02d}"
    batch_dir = ROOT / batch_id
    clear_batch_dir(batch_dir)
    _, difficulty, focus = next(s for s in SCENARIO_SPECS if s[0] == bid)
    payload = BUILDERS[bid](ctx, batch_dir)
    name = payload.pop("_name")
    payload["meta"] = {
        "batch_id": batch_id,
        "round": rid,
        "scenario": bid,
        "name": name,
        "difficulty": difficulty,
        "difficulty_tier": ctx.tier,
        "focus": focus,
        "source_list": "旌德县2025年权责清单/旌德县县级权责清单.xlsx",
        "material_dir": f"docs/职责清单_实验数据/旌德县_职责审查测试材料/test/{batch_id}",
        "engine_categories": engine_categories(),
    }
    dump_expected(batch_dir, payload)
    return {
        "id": batch_id,
        "round": rid,
        "scenario": bid,
        "name": name,
        "difficulty": difficulty,
        "tier": ctx.tier,
        "focus": focus,
        "files": [f["file"] for f in payload["fixtures"]],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rounds", type=int, default=10)
    ap.add_argument("--only", default="", help="如 r03 或 r03_b05")
    args = ap.parse_args()

    only_round = None
    only_batch = None
    if args.only:
        token = args.only.strip().lower()
        if token.startswith("r") and "_b" in token:
            rpart, bpart = token.split("_b", 1)
            only_round = int(rpart[1:])
            only_batch = int(bpart)
        elif token.startswith("r"):
            only_round = int(token[1:])

    index = []
    rounds = range(1, args.rounds + 1)
    if only_round:
        rounds = [only_round]
    for rid in rounds:
        for bid, diff, focus in SCENARIO_SPECS:
            if only_batch and bid != only_batch:
                continue
            meta = build_one(rid, bid)
            index.append(meta)
            print("built", meta["id"], meta["tier"], meta["focus"])

    (ROOT / "rounds_index.json").write_text(
        json.dumps(
            {"rounds": args.rounds, "per_round": 20, "total": len(index), "batches": index},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    # README 增补
    readme_path = ROOT / "README.md"
    extra = [
        "",
        "## 200 批扩展（10 轮 × 20 题型）",
        "",
        "- 目录：扁平 `r01_b01` … `r10_b20`（现有 `batch_01`…`20` 保留不动）",
        "- 变体：部门/事项按轮次轮换；`r01–r03` easy，`r04–r07` mid，`r08–r10` hard",
        "- 索引：`rounds_index.json`",
        "- 生成：`python _gen_rounds_200.py --rounds 10`",
        "- 验收：`python scripts/run_test20_batches.py --batches all200 --mode mock --quiet-llm-log`",
        "",
    ]
    if readme_path.exists():
        text = readme_path.read_text(encoding="utf-8")
        if "## 200 批扩展" not in text:
            readme_path.write_text(text.rstrip() + "\n" + "\n".join(extra), encoding="utf-8")
    print("DONE", len(index))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
