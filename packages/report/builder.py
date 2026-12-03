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
    return bool(ev.get("source_ref") or ev.get("source_display"))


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
        red = sum(1 for f in findings if f.severity == "red")
        yellow = sum(1 for f in findings if f.severity == "yellow")

        lines = [
            f"# 内部审核报告：{manifest['name']}",
            "",
            "> 仅内部审核使用，不进正式发文附件，不当对外材料。",
            "> 机器只提问、不定权；人确认后才进内部审核意见。",
            "",
            "## 总览",
            f"- 组织场景：{manifest['scene_name']}",
            f"- 材料数：{len(manifest['material_paths'])}",
            f"- 职责条目：{manifest['item_count']}",
            f"- 发现问题：{len(findings)}（红 {red} / 黄 {yellow}）",
            f"- 是否启用覆盖检查：{'是' if manifest['coverage_enabled'] else '否'}",
            f"- 模型位：{manifest['model_version']}",
            f"- 跳过阶段：{', '.join(manifest['skipped_stages']) or '无'}",
            "",
            "### 材料归属",
            "",
        ]
        for m in manifest["material_paths"]:
            lines.append(
                f"- `{m['org_path'] or m['org_node_id']}` · {m['filename']} · v{m['version']}"
            )
        lines.append("")
        lines.append("### 本次规则范围")
        lines.append("")
        if not manifest["rules_used"]:
            lines.append("- （未钉死规则表记录；硬检查使用默认结构规则包）")
        else:
            for r in manifest["rules_used"]:
                lines.append(
                    f"- `{r.get('rule_key')}` v{r.get('version')} · {r.get('check_type')} · "
                    f"层级 {r.get('scope_level')}"
                )
        lines.append("")

        reportable: list[Finding] = []
        skipped_no_source: list[Finding] = []
        for f in findings:
            evs = [e for e in (f.evidence or []) if isinstance(e, dict)]
            if any(_evidence_has_source(e) for e in evs):
                reportable.append(f)
            else:
                skipped_no_source.append(f)

        lines.extend(self._finding_sections(reportable, require_source=True))
        if skipped_no_source:
            lines.extend(
                [
                    "## 附录：未进正文的意见（缺出处）",
                    "",
                    f"- 共 {len(skipped_no_source)} 条因无法点回原文，未写入问题正文。",
                    "",
                ]
            )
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
                lines.append(f"#### [{f.category}] {f.matter or f.finding_key}")
                lines.append(f"- 摘要：{f.summary}")
                lines.append(f"- 部门：{', '.join(f.departments or [])}")
                conflict = f"；冲突分型：{f.conflict_type}" if f.conflict_type else ""
                lines.append(
                    f"- 策略通道：{', '.join(f.channels or []) or f.strategy}；"
                    f"把握：{f.confidence}；人审：{f.human_status}{conflict}"
                )
                if f.review_hint:
                    lines.append(f"- 复核建议：{f.review_hint}")
                if f.llm_suggestion:
                    lines.append(f"- 改写/难例说明（不定权）：{f.llm_suggestion}")
                if f.evidence:
                    lines.append("- 证据：")
                    for ev in f.evidence:
                        if not isinstance(ev, dict):
                            continue
                        if require_source and not _evidence_has_source(ev):
                            continue
                        if "knowledge_hits" in ev:
                            lines.append(f"  - 知识库补充（非裁判）：{ev['knowledge_hits']}")
                        else:
                            ch = ev.get("from_channel", "")
                            prefix = f"[{ch}] " if ch else ""
                            lines.append(
                                f"  - {prefix}{ev.get('department')} | {ev.get('role')} | "
                                f"{(ev.get('text') or '')[:60]} | {ev.get('source_display') or ev.get('source_ref')}"
                            )
                lines.append("")
        if not any_group:
            lines.append("本联审未检出。")
            lines.append("")
        return lines
