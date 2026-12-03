"""P7：规则建议闸门与人工确认。"""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def session_factory(tmp_path):
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from common.models import make_session_factory

    return make_session_factory(f"sqlite:///{(tmp_path / 'sug.db').as_posix()}")


def test_suggestion_without_source_fails_gate(session_factory):
    from duty_engine.rule_propose import create_suggestion
    from org.service import OrgService

    with session_factory() as session:
        scene = OrgService(session).ensure_scene("s", "S")
        sug = create_suggestion(
            session,
            scene_id=scene.id,
            source="manual",
            check_type="coverage",
            proposed_scope_level="*",
            definition={"coverage_matters": ["消防演练"]},
            source_refs=[],
        )
        assert sug.status == "failed_gate"
        session.commit()


def test_reject_does_not_enable_rule_accept_does(session_factory):
    from common.models import ReviewRule
    from duty_engine.rule_propose import decide_suggestion, propose_coverage_from_texts
    from org.service import OrgService

    with session_factory() as session:
        scene = OrgService(session).ensure_scene("s", "S")
        rows = propose_coverage_from_texts(
            session,
            scene_id=scene.id,
            matters=["营区消防设施维护与演练组织"],
            source_refs=[{"ref": "kb:doc1", "excerpt": "应组织消防演练"}],
        )
        sug = rows[0]
        assert sug.status == "pending"

        decide_suggestion(session, sug.id, action="reject", actor="admin", note="范围不对")
        assert session.query(ReviewRule).filter_by(scene_id=scene.id, enabled=True).count() == 0

        rows2 = propose_coverage_from_texts(
            session,
            scene_id=scene.id,
            matters=["战备物资储备检查"],
            source_refs=[{"ref": "kb:doc2"}],
        )
        sug2 = rows2[0]
        decide_suggestion(session, sug2.id, action="accept", actor="admin")
        enabled = session.query(ReviewRule).filter_by(scene_id=scene.id, enabled=True).all()
        assert len(enabled) == 1
        assert "战备物资储备检查" in (enabled[0].definition or {}).get("coverage_matters", [])
        session.commit()


def test_propose_api_and_decide(tmp_path, monkeypatch):
    import importlib
    import sys

    db = tmp_path / "api_sug.db"
    monkeypatch.setenv("DUTY_DB_URL", f"sqlite:///{db.as_posix()}")
    monkeypatch.setenv("DUTY_LLM_ENABLED", "0")
    sys.path.insert(0, str(ROOT / "packages"))
    sys.path.insert(0, str(ROOT))
    for mod in ("apps.api.main", "apps.api.duty_routes"):
        if mod in sys.modules:
            del sys.modules[mod]
    import apps.api.main as main_mod

    importlib.reload(main_mod)
    from fastapi.testclient import TestClient  # noqa: F401 — typo guard
    from fastapi.testclient import TestClient

    client = TestClient(main_mod.app)
    headers = {"Authorization": "Bearer admin"}
    client.post(
        "/api/scenes",
        json={"code": "sug1", "name": "建议场景", "framework_mounted": False},
        headers=headers,
    )
    bad = client.post(
        "/api/scenes/sug1/rule-suggestions:propose",
        json={"matters": ["消防"], "source_refs": []},
        headers=headers,
    )
    assert bad.status_code == 200
    assert bad.json()["suggestions"][0]["status"] == "failed_gate"

    ok = client.post(
        "/api/scenes/sug1/rule-suggestions:propose",
        json={
            "matters": ["消防演练组织"],
            "source_refs": [{"ref": "kb:1"}],
            "scope_level": "*",
        },
        headers=headers,
    )
    assert ok.status_code == 200, ok.text
    sid = ok.json()["suggestions"][0]["id"]
    assert ok.json()["suggestions"][0]["status"] == "pending"

    rej = client.post(
        f"/api/rule-suggestions/{sid}/decide",
        json={"action": "reject", "note": "先不用"},
        headers=headers,
    )
    assert rej.status_code == 200
    assert rej.json()["status"] == "rejected"

    rules = client.get("/api/scenes/sug1/rules", headers=headers).json()
    assert not any(r.get("enabled") for r in rules)
