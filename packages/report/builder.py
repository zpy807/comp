from __future__ import annotations

import hashlib
import json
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
    "overlap": "重叠",
    "conflict": "冲突",
    "suspended": "悬空职责",
    "vague": "模糊",
    "broken_handoff": "流程不完整",
    "omission": "遗漏",
    "coverage": "应管未管",
    "hard_to_assign": "难定责",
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

# 进报告正文的人审结论（不采纳的不进正文）
_REPORT_INCLUDE_STATUSES = {"accepted", "revised", "exception"}


def _brand_ui_text(text: str) -> str:
    """页面/报告可见文案里的品牌名统一显示为「职责审核系统」。"""
    if not text:
        return text
    return (
        str(text)
        .replace("WeKnora", "职责审核系统")
        .replace("WEKNORA", "职责审核系统")
        .replace("weknora", "职责审核系统")
        .replace("Xxxx", "职责审核系统")
        .replace("XXXX", "职责审核系统")
        .replace("xxxx", "职责审核系统")
    )

_STAGE_LABEL = {
    "graph_check": "关系图检查",
    "semantic_cluster": "语义聚类",
    "structural_rules_primary": "结构规则主审",
    "hard_rule_fallback": "硬规则兜底",
    "coverage_check": "覆盖检查",
    "kb_evidence": "知识库取证",
}


def _fmt_category(cat: str | None) -> str:
    c = (cat or "").strip()
    return _CATEGORY_LABEL.get(c, c or "未分类")


def _fmt_stages(stages: list[str] | None) -> str:
    if not stages:
        return "无"
    return "、".join(_STAGE_LABEL.get(s, s) for s in stages)


def _fmt_evidence_line(ev: dict) -> str:
    ch = ev.get("from_channel") or ""
    ch_map = {"agent": "智能体", "semantic": "语义", "structural": "结构", "coverage": "覆盖"}
    prefix = f"[{ch_map.get(ch, ch)}] " if ch else ""
    bits: list[str] = []
    dept = ev.get("department")
    role = ev.get("role")
    if dept and str(dept) not in ("None", "null"):
        bits.append(str(dept))
    if role and str(role) not in ("None", "null"):
        bits.append(str(role))
    text = (ev.get("text") or "").strip()
    if text:
        bits.append(text[:80] + ("…" if len(text) > 80 else ""))
    src = ev.get("source_display") or ev.get("source_ref")
    if src and str(src) not in ("None", "null"):
        bits.append(str(src))
    body = " · ".join(bits) if bits else "（无摘录）"
    return f"  - {prefix}{body}"


class ReportBuilder:
    def __init__(self, session: Session):
        self.session = session

    def build_markdown(self, batch_id: int) -> str:
        batch = self.session.get(AuditBatch, batch_id)
        if batch is None:
            raise ValueError(f"batch not found: {batch_id}")
        scene = self.session.get(OrgScene, batch.scene_id)
        items = list(self.session.query(DutyItem).filter_by(batch_id=batch_id).all())
        findings = list(self.session.query(Finding).filter_by(batch_id=batch_id).order_by(Finding.id).all())

        if batch.framework_mounted:
            framework_line = f"已挂载对照框架版本：{batch.framework_version}"
        else:
            framework_line = "未挂载对照框架，仅清单互核（旧批次路径）"

        red = sum(1 for f in findings if f.severity == "red")
        yellow = sum(1 for f in findings if f.severity == "yellow")
        need_human = sum(1 for f in findings if f.needs_human)
        pending = sum(1 for f in findings if f.human_status == "pending")

        lines = [
            f"# 内部审核报告：{batch.name}",
            "",
            "> 仅内部审核使用，不进正式发文附件，不当对外材料。",
            "> 机器只提问、不定权；人确认后才进内部审核意见。",
            "",
            "## 总览",
            f"- 组织场景：{scene.name if scene else batch.scene_id}",
            f"- 职责条目：{len(items)}",
            f"- 发现问题：{len(findings)}（红 {red} / 黄 {yellow}）",
            f"- 须人审：{need_human}；待处理：{pending}",
            f"- 规则包：{batch.rule_pack_version}",
            f"- 模型位：{batch.model_version or '未启用外网模型'}",
            f"- {framework_line}",
            "",
        ]

        pre = batch.precheck_report or {}
        if pre:
            lines.extend(["## 接入预检", ""])
            lines.append(f"- 预检结论：{'通过' if pre.get('ready') else '未通过'}")
            for issue in pre.get("issues") or []:
                lines.append(f"- 〔{issue.get('level')}〕{issue.get('message')}")
            for tip in pre.get("recommendations") or []:
                lines.append(f"- 建议：{tip}")
            lines.append("")

        trace = batch.pipeline_trace or []
        if trace:
            lines.extend(["## 策略编排轨迹", ""])
            for step in trace:
                lines.append(f"- `{step.get('stage')}`：{ {k: v for k, v in step.items() if k != 'stage'} }")
            lines.append("")

        lines.extend(self._finding_sections(findings, require_source=False))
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
                    "has_source": any(_evidence_has_source(ev) for ev in (f.evidence or []) if isinstance(ev, dict)),
                }
                for f in findings
            ],
        }

    def build_review_markdown(self, review_id: int) -> str:
        manifest = self.build_review_manifest(review_id)
        findings = list(
            self.session.query(Finding)
            .filter_by(audit_review_id=review_id)
            .order_by(Finding.id)
            .all()
        )
        included = [
            f for f in findings if (f.human_status or "") in _REPORT_INCLUDE_STATUSES
        ]
        rejected = [f for f in findings if (f.human_status or "") == "rejected"]
        pending = [f for f in findings if (f.human_status or "pending") == "pending"]
        red = sum(1 for f in included if f.severity == "red")
        yellow = sum(1 for f in included if f.severity == "yellow")

        lines = [
            f"# 内部审核报告：{_brand_ui_text(manifest['name'])}",
            "",
            "> 仅内部审核使用，不进正式发文附件，不当对外材料。",
            "> 机器只提问、不定权；以下问题均已经人审处理。",
            "",
            "## 总览",
            f"- 组织场景：{_brand_ui_text(manifest['scene_name'])}",
            f"- 材料数：{len(manifest['material_paths'])}",
            f"- 职责条目：{manifest['item_count']}",
            f"- 机审发现问题：{len(findings)}",
            f"- 人审写入正文：{len(included)}（红 {red} / 黄 {yellow}）",
            f"- 人审不采纳：{len(rejected)}",
            f"- 尚未人审：{len(pending)}",
            "",
            "### 材料归属",
            "",
        ]
        for m in manifest["material_paths"]:
            lines.append(
                f"- `{m['org_path'] or m['org_node_id']}` · {m['filename']} · v{m['version']}"
            )
        lines.append("")

        # 人审已确认的条目进正文（采纳 / 改写采纳 / 例外）
        lines.extend(self._finding_sections(included, require_source=False))
        if rejected:
            lines.extend(
                [
                    "## 附录：人审不采纳（未写入正文）",
                    "",
                    f"- 共 {len(rejected)} 条，判定为误报或不纳入本次内部意见。",
                    "",
                ]
            )
            for f in rejected:
                lines.append(
                    f"- 【{_fmt_category(f.category)}】{_brand_ui_text(f.matter or f.finding_key)}"
                    f"：{_brand_ui_text(f.human_note or f.summary or '')}"
                )
            lines.append("")
        return "\n".join(lines)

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
        # 制品文件是否仍在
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
        lines = ["## 问题清单（按风险分档）", ""]
        any_group = False
        for sev in ("red", "yellow", "green"):
            group = [f for f in findings if (f.severity or "yellow") == sev]
            if not group:
                continue
            any_group = True
            label = {"red": "红·优先处理", "yellow": "黄·复核", "green": "绿·可关闭"}[sev]
            lines.append(f"### {label}")
            lines.append("")
            for f in group:
                lines.append(
                    f"#### 【{_fmt_category(f.category)}】{_brand_ui_text(f.matter or f.finding_key)}"
                )
                lines.append(f"- 摘要：{_brand_ui_text(f.summary)}")
                if f.human_note:
                    lines.append(f"- 人审意见：{_brand_ui_text(f.human_note)}")
                lines.append(f"- 部门：{', '.join(f.departments or []) or '—'}")
                conflict = f"；冲突分型：{f.conflict_type}" if f.conflict_type else ""
                channel = "、".join(f.channels or []) or (f.strategy or "—")
                channel = channel.replace("agent", "智能体").replace("semantic", "语义").replace(
                    "structural", "结构"
                )
                conf = _CONFIDENCE_LABEL.get(str(f.confidence or ""), f.confidence or "—")
                human = _HUMAN_STATUS_LABEL.get(str(f.human_status or ""), f.human_status or "—")
                lines.append(f"- 策略通道：{channel}；把握：{conf}；人审：{human}{conflict}")
                if f.review_hint:
                    hint = str(f.review_hint).replace("说法打架", "表述冲突").replace("写不清", "表述笼统")
                    lines.append(f"- 复核建议：{_brand_ui_text(hint)}")
                if f.llm_suggestion:
                    lines.append(f"- 改写/难例说明（不定权）：{_brand_ui_text(f.llm_suggestion)}")
                if f.evidence:
                    lines.append("- 证据：")
                    for ev in f.evidence:
                        if not isinstance(ev, dict):
                            continue
                        if require_source and not _evidence_has_source(ev):
                            continue
                        if "knowledge_hits" in ev:
                            lines.append(
                                f"  - 知识库补充（非裁判）：{_brand_ui_text(ev['knowledge_hits'])}"
                            )
                        else:
                            lines.append(_brand_ui_text(_fmt_evidence_line(ev)))
                lines.append("")
        if not any_group:
            lines.append("本联审未检出。")
            lines.append("")
        return lines
