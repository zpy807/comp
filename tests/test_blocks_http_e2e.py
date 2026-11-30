"""块1–5 经 FastAPI HTTP 联调（网页同接口）。"""
from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "docs" / "samples" / "army-military-region" / "ground-truth" / "expected-findings.md"


def test_blocks_1_to_5_http():
    from apps.api.main import app

    c = TestClient(app)
    h = {"Authorization": "Bearer admin"}

    # 块1
    me = c.get("/api/auth/me", headers=h)
    assert me.status_code == 200 and me.json()["role"] == "admin"
    roles = c.get("/api/auth/roles", headers=h)
    assert "admin" in roles.json()
    key = c.post("/api/auth/api-keys", headers=h, json={"name": "e2e"})
    assert key.status_code == 200 and key.json()["token"]
    users = c.get("/api/auth/users", headers=h)
    assert users.status_code == 200 and len(users.json()) >= 4

    # 块2
    code = f"e2e-{key.json()['id']}"
    kb = c.post("/api/kb", headers=h, json={"code": code, "name": "联调库", "kb_type": "document"})
    assert kb.status_code == 200
    kb_id = kb.json()["id"]
    folder = c.post(f"/api/kb/{kb_id}/folders", headers=h, json={"name": "入库区"})
    assert folder.status_code == 200

    # 块3 上传 + 提出解析
    rh = {"Authorization": "Bearer reviewer"}
    up = c.post(
        f"/api/kb/{kb_id}/documents/upload",
        headers=rh,
        files={"file": ("expected-findings.md", SAMPLE.read_bytes(), "text/markdown")},
    )
    assert up.status_code == 200, up.text
    doc_id = up.json()["id"]
    prop = c.post(f"/api/kb/{kb_id}/documents/{doc_id}/process?confirm=false", headers=rh)
    assert prop.status_code == 200
    body = prop.json()
    assert body["mode"] == "pending_confirm" and body["action_id"]

    # 块5 审批确认
    ah = {"Authorization": "Bearer approver"}
    actions = c.get("/api/agent/actions?status=pending", headers=ah)
    assert actions.status_code == 200
    pending = actions.json()
    assert pending, "应有待确认解析动作"
    action_id = pending[0]["id"]
    conf = c.post(f"/api/agent/actions/{action_id}/confirm", headers=ah)
    assert conf.status_code == 200, conf.text

    # submitter 不能再确认（已确认）/ 无权限提出后确认
    sh = {"Authorization": "Bearer submitter"}
    # 再提一个动作后由 submitter 确认应 403
    up2 = c.post(
        f"/api/kb/{kb_id}/documents/upload",
        headers=rh,
        files={"file": ("extra.md", b"# extra\n\nhello", "text/markdown")},
    )
    doc2 = up2.json()["id"]
    prop2 = c.post(f"/api/kb/{kb_id}/documents/{doc2}/process?confirm=false", headers=rh)
    deny = c.post(f"/api/agent/actions/{prop2.json()['action_id']}/confirm", headers=sh)
    assert deny.status_code == 403

    # 块4 检索
    chunks = c.get(f"/api/kb/{kb_id}/chunks?document_id={doc_id}", headers=h)
    assert chunks.status_code == 200 and chunks.json()
    search = c.post(
        "/api/retrieve/search",
        headers=h,
        json={"query": "遗漏", "kb_id": kb_id, "limit": 5},
    )
    assert search.status_code == 200
    hits = search.json()["hits"]
    assert hits and (hits[0].get("citation") or {}).get("chunk_id") or hits[0].get("chunk_id")

    parsers = c.get("/api/ingest/parsers", headers=h)
    assert "md" in parsers.json()["supported"] or "markdown" in parsers.json()["supported"]
