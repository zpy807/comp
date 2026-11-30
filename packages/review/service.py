from __future__ import annotations

from sqlalchemy.orm import Session

from common.models import AuditEvent, Finding


class ReviewService:
    def __init__(self, session: Session):
        self.session = session

    def list_findings(self, batch_id: int) -> list[Finding]:
        return list(self.session.query(Finding).filter_by(batch_id=batch_id).order_by(Finding.id).all())

    def decide(self, finding_id: int, status: str, note: str = "", actor: str = "reviewer") -> Finding:
        finding = self.session.get(Finding, finding_id)
        if finding is None:
            raise ValueError(f"finding not found: {finding_id}")
        finding.human_status = status
        finding.human_note = note
        self.session.add(
            AuditEvent(
                batch_id=finding.batch_id,
                actor=actor,
                action="human_decision",
                detail={"finding_id": finding_id, "status": status, "note": note},
            )
        )
        self.session.flush()
        return finding
