from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy.orm import Session

from common.models import (
    AuditBatch,
    AuditEvent,
    AuditReview,
    DutyItem,
    FeedbackEvent,
    Finding,
    Material,
    MaterialVersion,
)
from ingest.diff import diff_item_snapshots


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class ReviewService:
    def __init__(self, session: Session):
        self.session = session

    def list_findings(self, batch_id: int, category: str | None = None) -> list[Finding]:
        q = self.session.query(Finding).filter_by(batch_id=batch_id)
        if category:
            q = q.filter_by(category=category)
        return list(q.order_by(Finding.id).all())

    def list_pending_items(self, batch_id: int) -> list[DutyItem]:
        return list(
            self.session.query(DutyItem)
            .filter_by(batch_id=batch_id, needs_confirm=True)
            .order_by(DutyItem.id)
            .all()
        )

    def update_duty_item(self, item_id: int, patch: dict, actor: str = "reviewer") -> DutyItem:
        item = self.session.get(DutyItem, item_id)
        if item is None:
            raise ValueError("duty item not found")
        allowed = {
            "seq",
            "department_name",
            "office_name",
            "matter_title",
            "duty_text",
            "role",
            "basis",
            "remark",
            "needs_confirm",
        }
        before = {k: getattr(item, k) for k in allowed}
        for k, v in patch.items():
            if k in allowed and v is not None:
                setattr(item, k, v)
        # 关键齐关键字段后可出队
        if item.department_name and item.matter_title and item.duty_text:
            if patch.get("needs_confirm") is None and item.needs_confirm:
                # 人改完默认仍需显式 confirm；除非传入 needs_confirm=False
                pass
        self.session.add(
            AuditEvent(
                batch_id=item.batch_id,
                actor=actor,
                action="duty_item_edit",
                detail={"item_id": item_id, "before": before, "patch": patch},
            )
        )
        self.session.flush()
        return item

    def confirm_duty_item(self, item_id: int, actor: str = "reviewer") -> DutyItem:
        item = self.session.get(DutyItem, item_id)
        if item is None:
            raise ValueError("duty item not found")
        if not item.department_name or not item.matter_title or not item.duty_text:
            raise ValueError("部门、事项、职责正文不能为空，无法确认")
        item.needs_confirm = False
        self.session.add(
            AuditEvent(
                batch_id=item.batch_id,
                actor=actor,
                action="duty_item_confirm",
                detail={"item_id": item_id},
            )
        )
        self.session.flush()
        return item

    def decide(
        self,
        finding_id: int,
        status: str,
        note: str = "",
        actor: str = "reviewer",
        expected_version: int | None = None,
    ) -> Finding:
        finding = self.session.get(Finding, finding_id)
        if finding is None:
            raise ValueError(f"finding not found: {finding_id}")
        if expected_version is not None and int(finding.decision_version or 0) != int(expected_version):
            raise ValueError("人审版本冲突，请刷新后重试")
        allowed = {"accepted", "rejected", "revised", "pending", "exception"}
        if status not in allowed:
            raise ValueError(f"invalid status: {status}")
        if status == "revised" and not (note or "").strip():
            raise ValueError("改判必须填写理由")

        before = {
            "human_status": finding.human_status,
            "human_note": finding.human_note,
            "severity": finding.severity,
        }
        finding.human_status = status
        finding.human_note = note
        finding.decision_version = int(finding.decision_version or 0) + 1
        # 人审定稿后关单：采纳 / 不采纳 / 改写结论 / 确认例外 都不再挂「须人审」
        if status in {"accepted", "rejected", "revised", "exception"}:
            finding.severity = "green"
            finding.needs_human = False
        elif status == "pending":
            finding.needs_human = True

        if finding.batch_id:
            batch = self.session.get(AuditBatch, finding.batch_id)
            if batch and batch.status in {"reviewed_machine", "returned"}:
                batch.status = "in_review"
        if finding.audit_review_id:
            review = self.session.get(AuditReview, finding.audit_review_id)
            if review and review.status in {"reviewed_machine", "returned"}:
                review.status = "in_review"

        action_map = {
            "accepted": "accept_finding",
            "rejected": "reject_finding",
            "revised": "relabel",
            "exception": "mark_exception",
            "pending": "accept_finding",
        }
        learnable = True
        if status == "revised" and not (note or "").strip():
            learnable = False
        if status == "pending":
            learnable = False

        scene_id = None
        if finding.audit_review_id:
            rev = self.session.get(AuditReview, finding.audit_review_id)
            scene_id = rev.scene_id if rev else None
        elif finding.batch_id:
            batch = self.session.get(AuditBatch, finding.batch_id)
            scene_id = batch.scene_id if batch else None

        feedback_ev = None
        if scene_id is not None:
            feedback_ev = FeedbackEvent(
                scene_id=scene_id,
                audit_review_id=finding.audit_review_id,
                finding_id=finding.id,
                actor=actor,
                action=action_map.get(status, "accept_finding"),
                reason=note or "",
                payload={
                    "before": before,
                    "status": status,
                    "matter": (finding.matter or finding.summary or "")[:200],
                    "category": finding.category or "",
                },
                learnable=learnable,
                promotion_status="recorded",
            )
            self.session.add(feedback_ev)

        self.session.add(
            AuditEvent(
                batch_id=finding.batch_id,
                audit_review_id=finding.audit_review_id,
                actor=actor,
                action="human_decision",
                detail={
                    "finding_id": finding_id,
                    "status": status,
                    "note": note,
                    "severity": finding.severity,
                    "decision_version": finding.decision_version,
                },
            )
        )
        self.session.flush()

        # 驳回/改判/例外：自动提炼待审规则草稿，不再依赖「人审经验」手工入口
        if (
            feedback_ev is not None
            and learnable
            and status in {"rejected", "revised", "exception"}
        ):
            try:
                from duty_engine.rule_extract import extract_rule_draft_from_feedback

                sug = extract_rule_draft_from_feedback(
                    self.session, feedback_id=feedback_ev.id, actor=actor
                )
                if sug is not None and sug.status == "pending":
                    feedback_ev.promotion_status = "suggested"
                    feedback_ev.rule_suggestion_id = sug.id
            except Exception:
                # 人审本身已成功；提炼失败不回滚判定
                pass

        self.session.flush()
        return finding

    def assign_batch(self, batch_id: int, assignee: str, actor: str = "admin") -> AuditBatch:
        batch = self.session.get(AuditBatch, batch_id)
        if batch is None:
            raise ValueError("batch not found")
        batch.assignee = assignee
        if batch.status in {"reviewed_machine", "draft", "ingested"}:
            batch.status = "in_review"
        self.session.add(
            AuditEvent(
                batch_id=batch_id,
                actor=actor,
                action="batch_assign",
                detail={"assignee": assignee},
            )
        )
        self.session.flush()
        return batch

    def return_batch(self, batch_id: int, note: str, actor: str = "reviewer") -> AuditBatch:
        batch = self.session.get(AuditBatch, batch_id)
        if batch is None:
            raise ValueError("batch not found")
        batch.status = "returned"
        batch.return_note = note
        self.session.add(
            AuditEvent(
                batch_id=batch_id,
                actor=actor,
                action="batch_return",
                detail={"note": note},
            )
        )
        self.session.flush()
        return batch

    def finalize_batch(self, batch_id: int, actor: str = "approver") -> AuditBatch:
        batch = self.session.get(AuditBatch, batch_id)
        if batch is None:
            raise ValueError("batch not found")
        # 红档未处理不得定稿
        open_red = (
            self.session.query(Finding)
            .filter_by(batch_id=batch_id, severity="red", human_status="pending")
            .count()
        )
        if open_red > 0:
            raise ValueError(f"仍有 {open_red} 条红档待人审，不能定稿")
        batch.status = "finalized"
        self.session.add(
            AuditEvent(
                batch_id=batch_id,
                actor=actor,
                action="batch_finalize",
                detail={
                    "rule_pack_version": batch.rule_pack_version,
                    "framework_version": batch.framework_version or "未挂载",
                    "framework_mounted": batch.framework_mounted,
                },
            )
        )
        self.session.flush()
        return batch

    def return_review(self, review_id: int, note: str, actor: str = "reviewer") -> AuditReview:
        review = self.session.get(AuditReview, review_id)
        if review is None:
            raise ValueError("review not found")
        review.status = "returned"
        review.return_note = note
        self.session.add(
            FeedbackEvent(
                scene_id=review.scene_id,
                audit_review_id=review.id,
                actor=actor,
                action="return_material",
                reason=note,
                learnable=bool((note or "").strip()),
                promotion_status="recorded",
            )
        )
        self.session.add(
            AuditEvent(
                audit_review_id=review_id,
                actor=actor,
                action="review_return",
                detail={"note": note},
            )
        )
        self.session.flush()
        return review

    def finalize_review(self, review_id: int, actor: str = "approver") -> AuditReview:
        """生成报告门禁：每条问题都必须已人审（采纳 / 不采纳 / 改写采纳 / 例外）。"""
        review = self.session.get(AuditReview, review_id)
        if review is None:
            raise ValueError("review not found")
        if review.status == "finalized":
            raise ValueError("报告已生成并定稿")
        total = (
            self.session.query(Finding).filter_by(audit_review_id=review_id).count()
        )
        if total == 0:
            raise ValueError("当前审核没有问题条目，无需生成报告")
        pending = (
            self.session.query(Finding)
            .filter_by(audit_review_id=review_id, human_status="pending")
            .count()
        )
        if pending > 0:
            raise ValueError(f"仍有 {pending} 条问题未人审（采纳/不采纳），不能生成报告")
        review.status = "finalizing"
        self.session.flush()
        return review

    def mark_review_finalized(
        self, review_id: int, *, manifest_sha256: str, actor: str = "approver"
    ) -> AuditReview:
        review = self.session.get(AuditReview, review_id)
        if review is None:
            raise ValueError("review not found")
        review.status = "finalized"
        review.report_manifest_sha256 = manifest_sha256
        review.finalized_at = _utcnow()
        self.session.add(
            AuditEvent(
                audit_review_id=review_id,
                actor=actor,
                action="review_finalize",
                detail={"manifest_sha256": manifest_sha256, "rules_used": review.rules_used},
            )
        )
        self.session.flush()
        return review

    def material_diff(self, material_id: int, from_version: int, to_version: int) -> dict:
        older = (
            self.session.query(MaterialVersion)
            .filter_by(material_id=material_id, version=from_version)
            .one_or_none()
        )
        newer = (
            self.session.query(MaterialVersion)
            .filter_by(material_id=material_id, version=to_version)
            .one_or_none()
        )
        if older is None or newer is None:
            raise ValueError("version not found")
        return {
            "material_id": material_id,
            "from_version": from_version,
            "to_version": to_version,
            "diff": diff_item_snapshots(older.item_snapshot or [], newer.item_snapshot or []),
        }

    def list_material_versions(self, material_id: int) -> list[MaterialVersion]:
        return list(
            self.session.query(MaterialVersion)
            .filter_by(material_id=material_id)
            .order_by(MaterialVersion.version)
            .all()
        )

    def list_materials(self, batch_id: int) -> list[Material]:
        return list(self.session.query(Material).filter_by(batch_id=batch_id).order_by(Material.id).all())

    def change_impact(self, batch_id: int, matter: str) -> dict:
        """变更影响：同事项相关部门、历史结论、知识补证位。"""
        items = (
            self.session.query(DutyItem)
            .filter(DutyItem.batch_id == batch_id, DutyItem.matter_title.contains(matter))
            .all()
        )
        findings = (
            self.session.query(Finding)
            .filter(Finding.batch_id == batch_id, Finding.matter.contains(matter))
            .all()
        )
        depts = sorted({i.department_name for i in items})
        return {
            "matter": matter,
            "departments": depts,
            "item_count": len(items),
            "related_findings": [
                {
                    "id": f.id,
                    "category": f.category,
                    "severity": f.severity,
                    "human_status": f.human_status,
                    "summary": f.summary,
                }
                for f in findings
            ],
            "hint": "改此事项时，请同步通知以上部门并复核关联问题。",
        }
