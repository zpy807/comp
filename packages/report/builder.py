from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from common.models import AuditBatch, AuditReview, DutyItem, Finding, Material, OrgScene


def _canonical_json(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _evidence_has_source(ev: dict) -> bool:
    if "knowledge_hits" in ev:
        return True
    return bool(ev.get("source_ref") or ev.get("source_display") or (ev.get("text") or "").strip())


_CATEGORY_LABEL = {
    "overlap": "职责重叠",
    "conflict": "说法冲突",
    "suspended": "责任悬空",
    "vague": "表述模糊",
    "broken_handoff": "流程衔接不完整",
    "omission": "责任遗漏",
    "coverage": "责任遗漏",
    "hard_to_assign": "难定责",
}

# 报告正文按问题类型分章（对齐产品说明 §4.3）
_CATEGORY_CHAPTERS: list[tuple[str, str, tuple[str, ...]]] = [
    ("三、职责重叠", "同一事项上两家及以上部门均写主责/主办，易出现多头管理或事后推诿。", ("overlap",)),
    ("四、责任遗漏", "材料互核发现无人主责，或对照工作覆盖清单存在应管未管缺口。", ("omission", "coverage", "suspended", "broken_handoff")),
    ("五、表述模糊", "职责表述对象、范围或动作不清，日常执行中易被无限扩大或推脱。", ("vague",)),
    ("六、说法冲突", "同一事项上主责与不得主责等表述直接打架，口径不一致。", ("conflict",)),
    ("七、难定责", "无唯一主责或多方争主，目前难以据此明确追责主体。", ("hard_to_assign",)),
]

_SEVERITY_LABEL = {
    "red": "红档（优先处理）",
    "yellow": "黄档（需复核）",
    "green": "绿档（提示）",
}

_CONFIDENCE_LABEL = {"high": "高", "medium": "中", "low": "低"}

_HUMAN_STATUS_LABEL = {
    "pending": "待人审",
    "accepted": "已采纳",
    "rejected": "不采纳",
    "revised": "改写后采纳",
    "exception": "确认例外",
    "returned": "已退回",
}

_SOURCE_KIND_LABEL = {
    "audit_agent": "智能体联审",
    "hard_rule_fallback": "硬规则兜底",
    "coverage": "工作覆盖检查",
    "cross_check": "材料互核",
    "structural": "结构规则",
}

# 进报告正文的人审结论（不采纳的不进正文）
_REPORT_INCLUDE_STATUSES = {"accepted", "revised", "exception"}

_TECH_SUFFIX_RE = re.compile(
    r"（目前主要来自：[^）]*）|\(目前主要来自：[^\)]*\)"
)
_SEVERITY_SHELL_RE = re.compile(
    r"^(?:红档|黄档|绿档)(?:（[^）]*）)?\s*[—\-：:]\s*"
    r"(?:牵涉面大[^。]*。|需要改写[^。]*。|仅作提示[^。]*。)?"
    r"(?:\s*本条依据[：:]\s*)?",
    re.S,
)


def _brand_ui_text(text: str) -> str:
    """页面/报告可见文案里的品牌名统一显示为「职责审核系统」。"""
    if not text:
        return text
    return (
        str(text)
        .replace("Ragbase", "职责审核系统")
        .replace("RAGBASE", "职责审核系统")
        .replace("ragbase", "职责审核系统")
        .replace("Xxxx", "职责审核系统")
        .replace("XXXX", "职责审核系统")
        .replace("xxxx", "职责审核系统")
    )


def _clean_prose(text: str | None) -> str:
    """去掉机器尾巴、分档外壳，报告里只留人能直接看的话。"""
    raw = _brand_ui_text(str(text or "")).strip()
    if not raw:
        return ""
    raw = _TECH_SUFFIX_RE.sub("", raw).strip()
    m = re.search(r"本条依据[：:]\s*(.+)$", raw, flags=re.S)
    if m:
        raw = m.group(1).strip()
    raw = _SEVERITY_SHELL_RE.sub("", raw).strip()
    raw = re.sub(r"^[\s—\-：:]+", "", raw).strip()
    return raw


def _fmt_category(cat: str | None) -> str:
    c = (cat or "").strip()
    return _CATEGORY_LABEL.get(c, c or "未分类")


def _fmt_severity(sev: str | None) -> str:
    s = (sev or "").strip().lower() or "yellow"
    return _SEVERITY_LABEL.get(s, s)


def _fmt_confidence(conf: str | None) -> str:
    c = str(conf or "").strip().lower()
    return _CONFIDENCE_LABEL.get(c, conf or "—")


def _fmt_human(status: str | None) -> str:
    s = str(status or "").strip()
    return _HUMAN_STATUS_LABEL.get(s, s or "—")


def _fmt_source_kind(kind: str | None, channels: list | None = None) -> str:
    k = (kind or "").strip()
    if k in _SOURCE_KIND_LABEL:
        return _SOURCE_KIND_LABEL[k]
    for ch in channels or []:
        label = _SOURCE_KIND_LABEL.get(str(ch))
        if label:
            return label
    mapping = {
        "agent": "智能体联审",
        "coverage": "工作覆盖检查",
        "structural": "结构规则",
        "semantic": "语义归组",
    }
    for ch in channels or []:
        if str(ch) in mapping:
            return mapping[str(ch)]
    return "材料互核"


def _dept_line(deps: list | None) -> str:
    cleaned = [str(d).strip() for d in (deps or []) if str(d).strip()]
    return "、".join(cleaned) if cleaned else "—"


def _fmt_evidence_quote(ev: dict) -> str:
    """报告用的证据行：部门 · 角色 · 原文 · 出处。"""
    bits: list[str] = []
    dept = ev.get("department")
    role = ev.get("role")
    if dept and str(dept) not in ("None", "null"):
        bits.append(str(dept))
    if role and str(role) not in ("None", "null", ""):
        bits.append(str(role))
    text = _clean_prose(ev.get("text") or "")
    if text:
        bits.append(f"「{text}」")
    # 优先可回链的 source_ref；「材料原文」这类展示名只作兜底
    src_ref = str(ev.get("source_ref") or "").strip()
    src_disp = str(ev.get("source_display") or "").strip()
    src = src_ref or (src_disp if src_disp not in {"材料原文", "None", "null"} else "")
    if src:
        bits.append(f"出处：{src}")
    if not bits:
        return ""
    return "；".join(bits)


_STAGE_LABEL = {
    "graph_check": "关系图检查",
    "semantic_cluster": "语义聚类",
    "structural_rules_primary": "结构规则主审",
    "hard_rule_fallback": "硬规则兜底",
    "coverage_check": "覆盖检查",
    "kb_evidence": "知识库取证",
}


def _fmt_stages(stages: list[str] | None) -> str:
    if not stages:
        return "无"
    return "、".join(_STAGE_LABEL.get(s, s) for s in stages)


class ReportBuilder:
    def __init__(self, session: Session):
        self.session = session

    def build_markdown(self, batch_id: int) -> str:
        """旧批次路径报告（兼容）；新联审请用 build_review_markdown。"""
        batch = self.session.get(AuditBatch, batch_id)
        if batch is None:
            raise ValueError(f"batch not found: {batch_id}")
        scene = self.session.get(OrgScene, batch.scene_id)
        items = list(self.session.query(DutyItem).filter_by(batch_id=batch_id).all())
        findings = list(
            self.session.query(Finding).filter_by(batch_id=batch_id).order_by(Finding.id).all()
        )
        red = sum(1 for f in findings if f.severity == "red")
        yellow = sum(1 for f in findings if f.severity == "yellow")
        lines = [
            f"# 内部审核报告：{_brand_ui_text(batch.name)}",
            "",
            "> 仅内部审核使用，不进正式发文附件，不当对外材料。",
            "> 机器只提问、不定权；人确认后才进内部审核意见。",
            "",
            "## 一、审核概况",
            "",
            f"- **组织场景**：{_brand_ui_text(scene.name if scene else str(batch.scene_id))}",
            f"- **职责条目**：{len(items)} 条",
            f"- **机审发现问题**：{len(findings)} 条（红档 {red} / 黄档 {yellow}）",
            f"- **规则包版本**：{batch.rule_pack_version}",
            f"- **模型**：{_brand_ui_text(batch.model_version or '未启用外网模型')}",
            "",
            "## 二、材料读取质量",
            "",
        ]
        pre = batch.precheck_report or {}
        if pre.get("ready") is False:
            issues = pre.get("issues") or []
            if issues:
                for issue in issues[:8]:
                    if isinstance(issue, dict):
                        lines.append(
                            f"- 预检未通过：{_brand_ui_text(issue.get('message') or issue.get('code') or '见预检详情')}"
                        )
                    else:
                        lines.append(f"- 预检未通过：{_brand_ui_text(issue)}")
            else:
                lines.append(f"- 预检未通过：{_brand_ui_text(pre.get('message') or '见预检详情')}")
        else:
            tips = pre.get("tips") or []
            if tips:
                for tip in tips[:6]:
                    lines.append(f"- {_brand_ui_text(tip)}")
            else:
                lines.append("- 参审材料预检通过，职责条目已入库，未见影响联审开展的读取障碍。")
        lines.append("")
        lines.extend(self._finding_sections_by_category(findings, require_source=False, start_index=3))
        return "\n".join(lines)

    def build_review_manifest(self, review_id: int) -> dict[str, Any]:
        review = self.session.get(AuditReview, review_id)
        if review is None:
            raise ValueError(f"review not found: {review_id}")
        scene = self.session.get(OrgScene, review.scene_id)
        material_ids = [int(x) for x in (review.material_ids or [])]
        materials = (
            list(self.session.query(Material).filter(Material.id.in_(material_ids)).all())
            if material_ids
            else []
        )
        items = (
            list(self.session.query(DutyItem).filter(DutyItem.material_id.in_(material_ids)).all())
            if material_ids
            else []
        )
        findings = list(
            self.session.query(Finding)
            .filter_by(audit_review_id=review_id)
            .order_by(Finding.id)
            .all()
        )
        return {
            "review_id": review.id,
            "name": review.name,
            "scene_code": scene.code if scene else "",
            "scene_name": scene.name if scene else "",
            # 不定 status：定稿前后状态会变，不能进哈希
            # 字段集合要稳定：多一个键就会导致已定稿报告哈希对不上、下载被拒
            "material_paths": [
                {
                    "material_id": m.id,
                    "org_node_id": m.org_node_id,
                    "org_path": m.org_path,
                    "filename": m.filename,
                    "version": m.version,
                }
                for m in materials
            ],
            "rules_used": review.rules_used or [],
            "coverage_enabled": bool(review.coverage_enabled),
            "skipped_stages": review.skipped_stages or [],
            "model_version": review.model_version or "off",
            "item_count": len(items),
            "findings": [
                {
                    "finding_key": f.finding_key,
                    "category": f.category,
                    "matter": f.matter,
                    "summary": f.summary,
                    "departments": f.departments or [],
                    "severity": f.severity,
                    "confidence": f.confidence,
                    "human_status": f.human_status,
                    "human_note": f.human_note,
                    "source_kind": f.source_kind,
                    "evidence": f.evidence or [],
                    "has_source": any(
                        _evidence_has_source(ev) for ev in (f.evidence or []) if isinstance(ev, dict)
                    ),
                }
                for f in findings
            ],
        }

    def build_review_markdown(self, review_id: int) -> str:
        """
        正式内部审核报告（Markdown）。
        体例参考机关责任清单审核 / 内部审计报告常见写法，并落实产品说明 §4.3 固定章节：
        概况 → 读取质量 → 按问题类型分章 → 综合意见 → 人工复核记录 → 附录。
        """
        review = self.session.get(AuditReview, review_id)
        if review is None:
            raise ValueError(f"review not found: {review_id}")
        manifest = self.build_review_manifest(review_id)
        findings = list(
            self.session.query(Finding)
            .filter_by(audit_review_id=review_id)
            .order_by(Finding.id)
            .all()
        )
        included = [f for f in findings if (f.human_status or "") in _REPORT_INCLUDE_STATUSES]
        rejected = [f for f in findings if (f.human_status or "") == "rejected"]
        pending = [f for f in findings if (f.human_status or "pending") == "pending"]

        scene_name = _brand_ui_text(manifest["scene_name"] or "（未命名场景）")
        review_name = _brand_ui_text(manifest["name"] or f"联审#{review_id}")
        materials = manifest["material_paths"]
        depts = sorted(
            {
                str(m.get("org_path") or "").rsplit("/", 1)[-1].strip()
                for m in materials
                if m and str(m.get("org_path") or "").strip()
            }
            - {""}
        )
        cat_counts = Counter((f.category or "").strip() for f in included)
        red = sum(1 for f in included if (f.severity or "").lower() == "red")
        yellow = sum(1 for f in included if (f.severity or "yellow").lower() == "yellow")
        green = sum(1 for f in included if (f.severity or "").lower() == "green")

        generated_at = ""
        if getattr(review, "finalized_at", None):
            generated_at = review.finalized_at.strftime("%Y年%m月%d日")
        else:
            generated_at = datetime.now().strftime("%Y年%m月%d日")

        lines: list[str] = [
            f"# {scene_name}职责交叉审核内部报告",
            "",
            f"**联审名称**：{review_name}  ",
            f"**报告日期**：{generated_at}  ",
            "",
            "> **声明**：仅内部审核使用，不进正式发文附件，不当对外材料。  ",
            "> 机器只就材料提出问题与改写建议，**不定最终主责**；以下正文均为人审确认后的内部意见。",
            "",
            "---",
            "",
            "## 一、审核概况",
            "",
            "### （一）审核目的",
            "",
            "对照参审部门报送的职责清单材料，梳理部门间可能存在的职责重叠、责任遗漏、表述模糊、"
            "说法冲突及难定责情形，为厘清职责边界、完善协调配合机制提供内部参考。",
            "",
            "### （二）审核范围",
            "",
            f"- **组织场景**：{scene_name}",
            f"- **参审部门**：{'、'.join(depts) if depts else '—'}（共 {len(depts) or len(materials)} 个）",
            f"- **材料份数**：{len(materials)} 份",
            f"- **职责条目**：{manifest['item_count']} 条",
            f"- **是否启用工作覆盖检查**：{'是' if manifest.get('coverage_enabled') else '否'}",
            "",
            "### （三）材料清单",
            "",
        ]
        if not materials:
            lines.append("- （无材料）")
        else:
            for i, m in enumerate(materials, 1):
                path = m.get("org_path") or m.get("department_name") or m.get("org_node_id") or "—"
                lines.append(
                    f"{i}. **{_brand_ui_text(str(path))}** — "
                    f"{_brand_ui_text(m.get('filename') or '（未命名文件）')}（版本 v{m.get('version') or 1}）"
                )
        lines.extend(
            [
                "",
                "### （四）审核方法与结论口径",
                "",
                "1. 以各部门报送材料中的职责条目为基本依据，开展跨部门互核。",
                "2. 对表述不清、多头主责、无人主责、口径冲突等情形逐项标注，并尽量回链到原文出处。",
                "3. 机审意见须经人工复核；**报告正文仅收录人审为「采纳 / 改写后采纳 / 确认例外」的问题**。",
                "4. 本报告提出的改写与分工建议仅供内部讨论，不代替正式定责或对外公布。",
                "",
                "### （五）问题概览",
                "",
                f"- 机审发现问题 **{len(findings)}** 条；人审写入正文 **{len(included)}** 条"
                f"（红档 {red} / 黄档 {yellow} / 绿档 {green}）。",
                f"- 人审不采纳 **{len(rejected)}** 条"
                + ("，详见附录。" if rejected else "。"),
            ]
        )
        if pending:
            lines.append(
                f"- **尚有 {len(pending)} 条未完成人审**，本稿仅为预览，不能作为正式定稿报告。"
            )
        lines.append("")
        if included:
            lines.append("写入正文的问题按类型分布如下：")
            lines.append("")
            for title, _intro, cats in _CATEGORY_CHAPTERS:
                n = sum(cat_counts.get(c, 0) for c in cats)
                short = title.split("、", 1)[-1]
                lines.append(f"- {short}：{n} 条")
            other = sum(
                v
                for k, v in cat_counts.items()
                if k and k not in {c for _, _, cs in _CATEGORY_CHAPTERS for c in cs}
            )
            if other:
                lines.append(f"- 其他：{other} 条")
            lines.append("")

        # 二、读取质量
        lines.extend(self._read_quality_section(review, materials, manifest["item_count"]))

        # 按类型分章写问题
        used_ids: set[int] = set()
        chapter_no = 3
        for title, intro, cats in _CATEGORY_CHAPTERS:
            group = [f for f in included if (f.category or "") in cats]
            for f in group:
                used_ids.add(f.id)
            lines.extend(self._render_category_chapter(title, intro, group))
            chapter_no += 1

        leftover = [f for f in included if f.id not in used_ids]
        if leftover:
            lines.extend(
                self._render_category_chapter(
                    f"{_cn_num(chapter_no)}、其他问题",
                    "未归入上述类型的其他内部意见。",
                    leftover,
                )
            )
            chapter_no += 1

        # 综合意见
        lines.extend(self._conclusion_section(included, depts, chapter_no))
        chapter_no += 1

        # 人工复核记录
        lines.extend(self._human_review_section(findings, chapter_no))
        chapter_no += 1

        # 附录
        lines.extend(self._appendix_section(included, rejected, chapter_no))
        return "\n".join(lines)

    def _read_quality_section(
        self, review: AuditReview, materials: list[dict], item_count: int
    ) -> list[str]:
        lines = [
            "## 二、材料读取质量",
            "",
        ]
        pre = review.precheck_summary or {}
        issues: list[str] = []
        empty_mats = []
        for m in materials:
            mid = str(m.get("material_id") or "")
            pc = pre.get(mid) if isinstance(pre, dict) else None
            if isinstance(pc, dict):
                if pc.get("status") == "failed":
                    issues.append(
                        f"材料「{_brand_ui_text(m.get('filename') or mid)}」预检未通过"
                        f"：{_brand_ui_text(pc.get('message') or pc.get('reason') or '见预检详情')}"
                    )
                for iss in pc.get("issues") or []:
                    if isinstance(iss, dict):
                        issues.append(
                            f"〔{iss.get('level') or '提示'}〕{_brand_ui_text(iss.get('message') or '')}"
                        )
                    elif iss:
                        issues.append(_brand_ui_text(str(iss)))
        if item_count <= 0:
            empty_mats.append("参审材料未解析出职责条目。")
        if not issues and not empty_mats:
            lines.append("参审材料预检通过，职责条目已入库，未见影响联审开展的读取障碍。")
            lines.append("")
            return lines
        lines.append("本次读取中需关注：")
        lines.append("")
        for x in empty_mats + issues:
            lines.append(f"- {x}")
        lines.append("")
        return lines

    def _render_category_chapter(
        self, title: str, intro: str, findings: list[Finding]
    ) -> list[str]:
        lines = [f"## {title}", ""]
        if not findings:
            lines.append("本次人审确认范围内，未见此类问题。")
            lines.append("")
            return lines
        lines.append(intro)
        lines.append("")
        # 红档优先
        order = {"red": 0, "yellow": 1, "green": 2}
        ordered = sorted(
            findings,
            key=lambda f: (order.get((f.severity or "yellow").lower(), 9), f.id or 0),
        )
        for idx, f in enumerate(ordered, 1):
            lines.extend(self._render_finding_item(idx, f))
        return lines

    def _render_finding_item(self, idx: int, f: Finding) -> list[str]:
        matter = _clean_prose(f.matter) or _brand_ui_text(f.finding_key) or "（未命名事项）"
        summary = _clean_prose(f.summary) or "（无摘要）"
        reason = _clean_prose(getattr(f, "severity_reason", None) or "")
        hint = _clean_prose(
            str(f.review_hint or "")
            .replace("说法打架", "表述冲突")
            .replace("写不清", "表述笼统")
        )
        suggestion = _clean_prose(f.llm_suggestion or "")
        note = _clean_prose(f.human_note or "")

        lines = [
            f"### （{idx}）{matter}",
            "",
            f"- **问题类型**：{_fmt_category(f.category)}",
            f"- **风险分档**：{_fmt_severity(f.severity)}",
            f"- **涉及部门**：{_dept_line(f.departments)}",
            f"- **问题事实**：{summary}",
        ]
        if reason:
            lines.append(f"- **影响说明**：{reason}")
        if hint:
            lines.append(f"- **处理建议**：{hint}")
        if suggestion:
            lines.append(f"- **改写参考**（不定权）：{suggestion}")
        if note:
            lines.append(f"- **人审说明**：{note}")
        lines.append(
            f"- **人审结论**：{_fmt_human(f.human_status)}"
            f"；把握 {_fmt_confidence(f.confidence)}"
            f"；来源 {_fmt_source_kind(f.source_kind, f.channels)}"
        )

        quotes: list[str] = []
        for ev in f.evidence or []:
            if not isinstance(ev, dict):
                continue
            if "knowledge_hits" in ev:
                quotes.append(
                    f"知识库补充（非裁判）：{_clean_prose(str(ev.get('knowledge_hits')))}"
                )
                continue
            q = _fmt_evidence_quote(ev)
            if q:
                quotes.append(q)
        if quotes:
            lines.append("- **依据原文**：")
            for q in quotes:
                lines.append(f"  - {q}")
        else:
            lines.append("- **依据原文**：未附可回链摘录（请在系统中核对出处）。")
        lines.append("")
        return lines

    def _conclusion_section(
        self, included: list[Finding], depts: list[str], chapter_no: int
    ) -> list[str]:
        lines = [f"## {_cn_num(chapter_no)}、综合意见与建议", ""]
        if not included:
            lines.extend(
                [
                    "本次人审确认范围内未形成需写入正文的问题。建议各部门继续按「谁 + 管什么对象 + "
                    "做什么动作 + 主办/配合」规范表述职责，保持清单清晰可执行。",
                    "",
                ]
            )
            return lines

        by_cat = Counter((f.category or "") for f in included)
        focus: list[str] = []
        if by_cat.get("overlap"):
            focus.append("对重叠事项明确牵头部门与配合部门，避免多头主责")
        if by_cat.get("vague"):
            focus.append("改写空泛表述，补全对象、范围与动作")
        if by_cat.get("omission") or by_cat.get("coverage") or by_cat.get("suspended"):
            focus.append("核查无人主责或覆盖缺口事项，该补写的补写、该澄清边界的澄清")
        if by_cat.get("conflict"):
            focus.append("统一冲突口径，删除或修订相互矛盾的表述")
        if by_cat.get("hard_to_assign"):
            focus.append("对难定责事项进一步拆分主次责任")
        if by_cat.get("broken_handoff"):
            focus.append("补齐申报/审批等上下游衔接表述")

        lines.append(
            f"综合本次对{'、'.join(depts) if depts else '参审部门'}职责材料的交叉审核，"
            f"人审确认需关注的问题共 **{len(included)}** 条。"
            "总体看，清单主体内容可支撑日常履职，但在职责边界清晰度与表述规范性方面仍有改进空间。"
        )
        lines.append("")
        lines.append("建议下一步重点做好：")
        lines.append("")
        if focus:
            for i, tip in enumerate(focus, 1):
                lines.append(f"{i}. {tip}。")
        else:
            lines.append("1. 按人审意见逐条修订职责表述，并在部门间会签确认边界。")
        lines.append(
            f"{len(focus) + 1 if focus else 2}. 修订后再次对照材料互核，防止改写过程中出现新的交叉或空白。"
        )
        lines.append(
            f"{len(focus) + 2 if focus else 3}. 对确需多部门共同管理的事项，明确主办、协办关系及协作流程。"
        )
        lines.append("")
        lines.append(
            "**特别说明**：本报告不裁定最终主责部门，不作为对外公布或问责依据；"
            "正式职责调整须按机构编制与合法性审查程序办理。"
        )
        lines.append("")
        return lines

    def _human_review_section(self, findings: list[Finding], chapter_no: int) -> list[str]:
        lines = [
            f"## {_cn_num(chapter_no)}、人工复核记录",
            "",
            "| 序号 | 事项 | 类型 | 人审结论 | 说明 |",
            "| --- | --- | --- | --- | --- |",
        ]
        if not findings:
            lines.append("| — | — | — | — | 无机审问题 |")
            lines.append("")
            return lines
        for i, f in enumerate(findings, 1):
            matter = (_clean_prose(f.matter) or f.finding_key or "—").replace("|", "/")
            note = (_clean_prose(f.human_note) or "—").replace("|", "/")
            if len(matter) > 40:
                matter = matter[:40] + "…"
            if len(note) > 40:
                note = note[:40] + "…"
            lines.append(
                f"| {i} | {matter} | {_fmt_category(f.category)} | {_fmt_human(f.human_status)} | {note} |"
            )
        lines.append("")
        return lines

    def _appendix_section(
        self, included: list[Finding], rejected: list[Finding], chapter_no: int
    ) -> list[str]:
        lines = [f"## {_cn_num(chapter_no)}、附录", ""]
        lines.append("### （一）结论与原文出处索引")
        lines.append("")
        if not included:
            lines.append("- （正文无收录项）")
        else:
            for i, f in enumerate(included, 1):
                matter = _clean_prose(f.matter) or f.finding_key
                refs: list[str] = []
                for ev in f.evidence or []:
                    if not isinstance(ev, dict):
                        continue
                    src = ev.get("source_ref") or ev.get("source_display")
                    if src and str(src) not in ("None", "null"):
                        refs.append(str(src))
                ref_txt = "；".join(dict.fromkeys(refs)) if refs else "（未见出处字段）"
                lines.append(
                    f"{i}. 【{_fmt_category(f.category)}】{_brand_ui_text(matter)} — {ref_txt}"
                )
        lines.append("")

        lines.append("### （二）人审不采纳项（未写入正文）")
        lines.append("")
        if not rejected:
            lines.append("- 无。")
        else:
            lines.append(f"共 {len(rejected)} 条，判定为误报或不纳入本次内部意见：")
            lines.append("")
            for f in rejected:
                matter = _clean_prose(f.matter) or f.finding_key
                note = _clean_prose(f.human_note) or _clean_prose(f.summary) or "—"
                lines.append(
                    f"- 【{_fmt_category(f.category)}】{_brand_ui_text(matter)}：{_brand_ui_text(note)}"
                )
        lines.append("")
        lines.append("---")
        lines.append("")
        lines.append("*（报告结束）*")
        lines.append("")
        return lines

    def build_and_store_review_report(
        self, review_id: int, out_dir: Path
    ) -> dict[str, Any]:
        manifest = self.build_review_manifest(review_id)
        markdown = self.build_review_markdown(review_id)
        manifest_sha = _sha256_text(_canonical_json(manifest))
        body_sha = _sha256_text(markdown)
        out_dir.mkdir(parents=True, exist_ok=True)
        md_path = out_dir / f"review_{review_id}_{manifest_sha[:12]}.md"
        man_path = out_dir / f"review_{review_id}_{manifest_sha[:12]}.manifest.json"
        md_path.write_text(markdown, encoding="utf-8")
        man_path.write_text(_canonical_json(manifest), encoding="utf-8")
        return {
            "manifest_sha256": manifest_sha,
            "artifact_sha256": body_sha,
            "markdown_path": str(md_path),
            "manifest_path": str(man_path),
            "markdown": markdown,
            "manifest": manifest,
        }

    def verify_review_report(self, review_id: int, out_dir: Path) -> dict[str, Any]:
        review = self.session.get(AuditReview, review_id)
        if review is None:
            raise ValueError("review not found")
        if not review.report_manifest_sha256:
            raise ValueError("尚未定稿或未生成报告")
        rebuilt = self.build_review_manifest(review_id)
        now_sha = _sha256_text(_canonical_json(rebuilt))
        ok = now_sha == review.report_manifest_sha256
        stem = f"review_{review_id}_{review.report_manifest_sha256[:12]}"
        md_path = out_dir / f"{stem}.md"
        return {
            "ok": ok and md_path.exists(),
            "expected_manifest_sha256": review.report_manifest_sha256,
            "actual_manifest_sha256": now_sha,
            "artifact_exists": md_path.exists(),
            "markdown_path": str(md_path) if md_path.exists() else "",
        }

    def _finding_sections(self, findings: list[Finding], *, require_source: bool) -> list[str]:
        """兼容旧调用：按风险分档输出（批次报告等）。"""
        return self._finding_sections_by_severity(findings, require_source=require_source)

    def _finding_sections_by_severity(
        self, findings: list[Finding], *, require_source: bool
    ) -> list[str]:
        lines = ["## 问题清单（按风险分档）", ""]
        any_group = False
        for sev in ("red", "yellow", "green"):
            group = [f for f in findings if (f.severity or "yellow") == sev]
            if not group:
                continue
            any_group = True
            lines.append(f"### {_fmt_severity(sev)}")
            lines.append("")
            for idx, f in enumerate(group, 1):
                # 复用单项渲染，但去掉多余空章
                item = self._render_finding_item(idx, f)
                if require_source:
                    # 无出处则跳过该条
                    has = any(
                        _evidence_has_source(ev)
                        for ev in (f.evidence or [])
                        if isinstance(ev, dict)
                    )
                    if not has:
                        continue
                lines.extend(item)
        if not any_group:
            lines.append("本联审未检出。")
            lines.append("")
        return lines

    def _finding_sections_by_category(
        self, findings: list[Finding], *, require_source: bool, start_index: int = 2
    ) -> list[str]:
        lines: list[str] = []
        used: set[int] = set()
        n = start_index
        for title_suffix, intro, cats in _CATEGORY_CHAPTERS:
            # title_suffix 形如「三、职责重叠」——批次路径用本地序号
            short = title_suffix.split("、", 1)[-1]
            group = [f for f in findings if (f.category or "") in cats]
            for f in group:
                used.add(f.id)
            if require_source:
                group = [
                    f
                    for f in group
                    if any(
                        _evidence_has_source(ev)
                        for ev in (f.evidence or [])
                        if isinstance(ev, dict)
                    )
                ]
            lines.extend(
                self._render_category_chapter(f"{_cn_num(n)}、{short}", intro, group)
            )
            n += 1
        leftover = [f for f in findings if f.id not in used]
        if leftover:
            lines.extend(
                self._render_category_chapter(
                    f"{_cn_num(n)}、其他问题",
                    "未归入上述类型的其他意见。",
                    leftover,
                )
            )
        return lines


def _cn_num(n: int) -> str:
    table = {
        1: "一",
        2: "二",
        3: "三",
        4: "四",
        5: "五",
        6: "六",
        7: "七",
        8: "八",
        9: "九",
        10: "十",
        11: "十一",
        12: "十二",
    }
    return table.get(n, str(n))
