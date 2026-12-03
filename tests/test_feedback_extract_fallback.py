"""人审反馈提炼：缺事项时也应能落草稿，不抛「无法从反馈还原事项」。"""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def session_factory(tmp_path):
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from common.models import make_session_factory

    return make_session_factory(f"sqlite:///{(tmp_path / 'fb.db').as_posix()}")


def test_extract_without_matter_uses_fallback(session_factory):
    from common.models import FeedbackEvent, Finding, OrgScene
    from duty_engine.rule_extract import extract_rule_draft_from_feedback
    from org.service import OrgService

    with session_factory() as session:
        org = OrgService(session)
        scene = org.ensure_scene("fb", "反馈场景")
        root = org.create_node(scene.code, code="root", name="根", level_type="root")
        finding = Finding(
            audit_review_id=None,
            finding_key="f1",
            category="vague",
            matter="",
            summary="",
            org_node_ids=[root.id],
        )
        session.add(finding)
        session.flush()
        ev = FeedbackEvent(
            scene_id=scene.id,
            finding_id=finding.id,
            actor="reviewer",
            action="reject_finding",
            reason="",
            learnable=True,
            promotion_status="recorded",
            payload={},
        )
        session.add(ev)
        session.commit()

        sug = extract_rule_draft_from_feedback(session, feedback_id=ev.id, actor="reviewer")
        session.commit()
        assert sug is not None
        assert sug.status in {"pending", "failed_gate"}
        look = (sug.definition or {}).get("look_for") or []
        applies = (sug.definition or {}).get("applies_when") or []
        assert look or applies
