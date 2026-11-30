from fastapi.testclient import TestClient

from apps.api.main import app

c = TestClient(app)
h = {"Authorization": "Bearer admin"}
kb = c.post(
    "/api/kb",
    headers=h,
    json={"code": "ui-thick2", "name": "产品库", "kb_type": "document"},
).json()
kid = kb["id"]
up = c.post(
    f"/api/kb/{kid}/documents/upload",
    headers=h,
    files={"file": ("a.md", b"# Q\n\nanswer about duty", "text/markdown")},
).json()
did = up["id"]
proc = c.post(
    f"/api/kb/{kid}/documents/{did}/process?confirm=true", headers=h
).json()
ask = c.post(
    "/api/rag/ask", headers=h, json={"question": "duty", "kb_id": kid}
).json()
jobs = c.get(f"/api/ingest/jobs?kb_id={kid}", headers=h).json()
tools = c.get("/api/agent/tools", headers=h).json()
print(
    {
        "kb_id": kid,
        "process_mode": proc.get("mode"),
        "rag_mode": ask.get("mode"),
        "citations": len(ask.get("citations") or []),
        "jobs": len(jobs),
        "tools": len(tools.get("tools") or []),
    }
)
assert proc.get("mode") == "confirmed"
assert ask.get("citations")
assert tools.get("tools")
