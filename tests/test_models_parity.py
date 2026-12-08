"""模型管理与配置能力 parity 测试。"""

from __future__ import annotations

import time
from pathlib import Path
from unittest import mock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from ragbase.api.model_routes import mount_model_routes
from ragbase.api.page_flow_routes import mount_page_flow
from ragbase.api.soft_compat_routes import mount_soft_compat
from ragbase.api.v1_routes import mount_ragbase_v1
from ragbase.models.runtime.ollama_client import reset_download_tasks_for_tests
from ragbase.services.model import (
    reset_default_settings_for_tests,
    reset_memory_agents_for_tests,
    reset_memory_config_for_tests,
)
from ragbase.services.model_catalog import reset_catalog_cache_for_tests
from ragbase.store.db import make_ragbase_session_factory


def _app(tmp_path: Path) -> TestClient:
    reset_default_settings_for_tests()
    reset_memory_config_for_tests()
    reset_memory_agents_for_tests()
    reset_download_tasks_for_tests()
    reset_catalog_cache_for_tests()
    SessionLocal = make_ragbase_session_factory(f"sqlite:///{(tmp_path / 'models.db').as_posix()}")
    app = FastAPI()
    mount_soft_compat(app)
    mount_ragbase_v1(app, SessionLocal, tmp_path)
    mount_page_flow(app, SessionLocal, tmp_path)
    mount_model_routes(app, SessionLocal, tmp_path)
    return TestClient(app)


def _wait_status(client: TestClient, model_id: str, want: str, timeout: float = 3.0) -> dict:
    deadline = time.time() + timeout
    last = {}
    while time.time() < deadline:
        last = client.get(f"/api/v1/models/{model_id}").json()["data"]
        if last.get("status") == want:
            return last
        time.sleep(0.05)
    raise AssertionError(f"status not {want}: {last}")


def test_crud_create_knowledgeqa_remote_and_embedding_local(tmp_path: Path):
    c = _app(tmp_path)
    r1 = c.post(
        "/api/v1/models",
        json={
            "name": "gpt-test",
            "type": "KnowledgeQA",
            "source": "remote",
            "parameters": {
                "provider": "openai",
                "base_url": "https://api.openai.com/v1",
                "api_key": "sk-test-secret",
            },
        },
    )
    assert r1.status_code == 200, r1.text
    chat = r1.json()["data"]
    assert chat["type"] == "KnowledgeQA"
    assert "api_key" not in (chat.get("parameters") or {})
    assert chat["credentials"]["api_key"]["configured"] is True

    r2 = c.post(
        "/api/v1/models",
        json={
            "name": "local-emb-2",
            "type": "Embedding",
            "source": "local",
            "parameters": {"provider": "generic", "embedding_parameters": {"dimension": 64}},
        },
    )
    assert r2.status_code == 200, r2.text
    assert r2.json()["data"]["source"] == "local"


def test_list_filters_by_type(tmp_path: Path):
    c = _app(tmp_path)
    c.post(
        "/api/v1/models",
        json={
            "name": "x-chat",
            "type": "KnowledgeQA",
            "source": "remote",
            "parameters": {"provider": "openai", "base_url": "https://api.openai.com/v1"},
        },
    )
    rows = c.get("/api/v1/models", params={"type": "Embedding"}).json()["data"]
    assert rows
    assert all(x["type"] == "Embedding" for x in rows)
    # 软兼容不再硬编码，真实列表含种子
    all_rows = c.get("/api/v1/models").json()["data"]
    ids = {x["id"] for x in all_rows}
    assert "local-summary" in ids
    assert "local-embedding" in ids


def test_credentials_put_and_redact_on_get(tmp_path: Path):
    c = _app(tmp_path)
    mid = c.post(
        "/api/v1/models",
        json={
            "name": "cred-model",
            "type": "KnowledgeQA",
            "source": "remote",
            "parameters": {"provider": "openai", "base_url": "https://api.openai.com/v1"},
        },
    ).json()["data"]["id"]
    put = c.put(f"/api/v1/models/{mid}/credentials", json={"api_key": "sk-live"})
    assert put.status_code == 200
    assert put.json()["data"]["fields"]["api_key"]["configured"] is True
    got = c.get(f"/api/v1/models/{mid}").json()["data"]
    assert "api_key" not in (got.get("parameters") or {})
    assert got["credentials"]["api_key"]["configured"] is True
    # PUT 更新 body 带 api_key 应被忽略
    c.put(
        f"/api/v1/models/{mid}",
        json={"parameters": {"provider": "openai", "base_url": "https://api.openai.com/v1", "api_key": "should-ignore"}},
    )
    got2 = c.get(f"/api/v1/models/{mid}").json()["data"]
    assert got2["credentials"]["api_key"]["configured"] is True


def test_providers_list_contains_generic_and_openai(tmp_path: Path):
    c = _app(tmp_path)
    rows = c.get("/api/v1/models/providers").json()["data"]
    ids = {x["id"] for x in rows}
    assert "generic" in ids
    assert "openai" in ids
    assert len(ids) == 31
    chat_only = c.get("/api/v1/models/providers", params={"model_type": "KnowledgeQA"}).json()["data"]
    assert all("KnowledgeQA" in x["model_types"] for x in chat_only)


def test_compat_json_invalid_key_rejected(tmp_path: Path):
    c = _app(tmp_path)
    r = c.post(
        "/api/v1/models",
        json={
            "name": "bad-compat",
            "type": "KnowledgeQA",
            "source": "remote",
            "parameters": {
                "provider": "generic",
                "base_url": "http://127.0.0.1:8080/v1",
                "spec": {"api": "openai-completions", "compat": {"not_a_real_key": True}},
            },
        },
    )
    assert r.status_code == 400
    assert "unknown keys" in r.text.lower() or "compat" in r.text.lower()


def test_delete_blocked_when_kb_references_embedding(tmp_path: Path):
    c = _app(tmp_path)
    mid = c.post(
        "/api/v1/models",
        json={
            "name": "emb-used",
            "type": "Embedding",
            "source": "remote",
            "parameters": {"provider": "generic", "base_url": "http://127.0.0.1:9/v1"},
        },
    ).json()["data"]["id"]
    kb = c.post(
        "/api/v1/knowledge-bases",
        json={"name": "kb1", "type": "document"},
    ).json()["data"]
    # 绑到自定义 embedding
    upd = c.put(f"/api/v1/knowledge-bases/{kb['id']}", json={"embedding_model_id": mid})
    assert upd.status_code == 200, upd.text
    deleted = c.delete(f"/api/v1/models/{mid}")
    body = deleted.json()
    assert deleted.status_code == 400
    assert body.get("success") is False
    assert body["error"]["code"] == 2300
    assert body["error"]["details"]["knowledge_base_total"] >= 1


def test_initialization_embedding_local_succeeds(tmp_path: Path):
    c = _app(tmp_path)
    # 先触发种子
    c.get("/api/v1/models")
    r = c.post(
        "/api/v1/initialization/embedding/test",
        json={"modelName": "local-embedding", "modelId": "local-embedding", "source": "local"},
    )
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["ok"] is True
    assert data["raw_response"]["dimensions"] == 64


def test_builtin_yaml_load_upsert(tmp_path: Path):
    c = _app(tmp_path)
    yaml_path = tmp_path / "builtin_models.yaml"
    yaml_path.write_text(
        """
builtin_models:
  - id: yaml-chat-1
    name: yaml-chat
    type: KnowledgeQA
    source: remote
    is_default: true
    parameters:
      provider: openai
      base_url: https://api.openai.com/v1
      api_key: sk-from-yaml
""",
        encoding="utf-8",
    )
    r = c.post("/api/v1/models/builtins/reload", json={"path": str(yaml_path)})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["upserted"] == 1
    got = c.get("/api/v1/models/yaml-chat-1").json()["data"]
    assert got["is_builtin"] is True
    assert got["managed_by"] == "yaml"
    assert "api_key" not in (got.get("parameters") or {})
    assert got["credentials"]["api_key"]["configured"] is True

    # 漂移软删
    yaml_path.write_text("builtin_models: []\n", encoding="utf-8")
    r2 = c.post("/api/v1/models/builtins/reload", json={"path": str(yaml_path)})
    assert r2.json()["data"]["soft_deleted"] >= 1


def test_tenant_defaults_get_put(tmp_path: Path):
    c = _app(tmp_path)
    c.get("/api/v1/models")
    g = c.get("/api/v1/tenants/kv/default-settings")
    assert g.status_code == 200
    assert "chat_model_id" in g.json()["data"]
    put = c.put(
        "/api/v1/tenants/kv/default-settings",
        json={"chat_model_id": "local-summary", "embedding_model_id": "local-embedding"},
    )
    assert put.status_code == 200, put.text
    assert put.json()["data"]["chat_model_id"] == "local-summary"
    listed = c.get("/api/v1/models").json()["data"]
    summary = next(x for x in listed if x["id"] == "local-summary")
    assert summary.get("default_for")


def test_catalog_resolve_returns_protocol_fields(tmp_path: Path):
    c = _app(tmp_path)
    r = c.post(
        "/api/v1/models/catalog/resolve",
        json={"provider": "openai", "model": "gpt-4o-mini", "model_type": "KnowledgeQA"},
    )
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["api"]
    assert data["cataloged"] is True
    assert data["capabilities"]["protocol"] or data["capabilities"]["api"]
    assert data.get("base_url")


def test_generated_catalog_loaded_for_all_providers():
    from ragbase.models.providers.builtins import list_providers
    from ragbase.models.providers.catalog_loader import load_generated_catalog

    catalog = load_generated_catalog()
    assert catalog and "openai" in catalog and "aliyun" in catalog
    providers = list_providers()
    assert len(providers) == 31
    openai = next(p for p in providers if p.id == "openai")
    assert len(openai.models) > 0


def test_local_create_download_success(tmp_path: Path):
    c = _app(tmp_path)
    with mock.patch("ragbase.models.runtime.ollama_client.pull_model") as pull:
        pull.return_value = None
        r = c.post(
            "/api/v1/models",
            json={
                "name": "nomic-embed-text",
                "type": "Embedding",
                "source": "local",
                "parameters": {"provider": "generic", "embedding_parameters": {"dimension": 768}},
            },
        )
        assert r.status_code == 200, r.text
        assert r.json()["data"]["status"] == "downloading"
        mid = r.json()["data"]["id"]
        got = _wait_status(c, mid, "active")
        assert got["status"] == "active"
        pull.assert_called()


def test_local_create_download_failed(tmp_path: Path):
    c = _app(tmp_path)
    with mock.patch("ragbase.models.runtime.ollama_client.pull_model") as pull:
        pull.side_effect = RuntimeError("ollama unreachable")
        r = c.post(
            "/api/v1/models",
            json={
                "name": "missing-local",
                "type": "KnowledgeQA",
                "source": "local",
                "parameters": {"provider": "generic"},
            },
        )
        assert r.status_code == 200
        mid = r.json()["data"]["id"]
        got = _wait_status(c, mid, "download_failed")
        assert got["status"] == "download_failed"


def test_ollama_download_task_progress(tmp_path: Path):
    c = _app(tmp_path)

    def fake_pull(name, on_progress=None):
        if on_progress:
            on_progress(40.0, "downloading")
            on_progress(100.0, "success")

    with mock.patch("ragbase.models.runtime.ollama_client.pull_model", side_effect=fake_pull):
        with mock.patch(
            "ragbase.models.runtime.ollama_client.check_models_installed",
            return_value={"demo:latest": False},
        ):
            started = c.post(
                "/api/v1/initialization/ollama/models/download",
                json={"modelName": "demo:latest"},
            )
            assert started.status_code == 200, started.text
            task_id = started.json()["data"]["taskId"]
            deadline = time.time() + 3
            last = {}
            while time.time() < deadline:
                last = c.get(f"/api/v1/initialization/ollama/download/progress/{task_id}").json()["data"]
                if last.get("status") == "completed":
                    break
                time.sleep(0.05)
            assert last["status"] == "completed"
            assert last["progress"] == 100.0
            tasks = c.get("/api/v1/initialization/ollama/download/tasks").json()["data"]
            assert any(t["id"] == task_id for t in tasks)


def test_model_catalog_preview_publish_and_conflict(tmp_path: Path):
    c = _app(tmp_path)
    state = c.get("/api/v1/system/admin/model-catalog").json()
    assert "baseline" in state and "version" in state
    assert state["version"] == 0
    overlay = {
        "providers": {
            "openai": {
                "models": [{"id": "gpt-4o-mini", "type": "KnowledgeQA", "context_window": 123456}],
            }
        }
    }
    preview = c.post(
        "/api/v1/system/admin/model-catalog/preview",
        json={"version": state["version"], "baseline": state["baseline"], "overlay": overlay},
    )
    assert preview.status_code == 200, preview.text
    assert "history" not in preview.json() or preview.json().get("history") is None
    eff = preview.json()["effective"]
    openai = next(p for p in eff if p["id"] == "openai")
    model = next(m for m in openai["models"] if m.get("id") == "gpt-4o-mini")
    assert model["context_window"] == 123456

    published = c.put(
        "/api/v1/system/admin/model-catalog",
        json={"version": state["version"], "baseline": state["baseline"], "overlay": overlay},
    )
    assert published.status_code == 200, published.text
    assert published.json()["version"] == 1

    conflict = c.put(
        "/api/v1/system/admin/model-catalog",
        json={"version": 0, "baseline": state["baseline"], "overlay": overlay},
    )
    assert conflict.status_code == 409


def test_resolve_sees_catalog_overlay(tmp_path: Path):
    c = _app(tmp_path)
    state = c.get("/api/v1/system/admin/model-catalog").json()
    overlay = {
        "providers": {
            "openai": {
                "models": [{"id": "gpt-4o-mini", "type": "KnowledgeQA", "context_window": 999001}],
            }
        }
    }
    put = c.put(
        "/api/v1/system/admin/model-catalog",
        json={"version": state["version"], "baseline": state["baseline"], "overlay": overlay},
    )
    assert put.status_code == 200, put.text
    reset_catalog_cache_for_tests()
    r = c.post(
        "/api/v1/models/catalog/resolve",
        json={"provider": "openai", "model": "gpt-4o-mini", "model_type": "KnowledgeQA"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["data"]["capabilities"]["context_window"] == 999001


def test_delete_blocked_by_kb_json_agent_and_memory(tmp_path: Path):
    c = _app(tmp_path)
    # 三个独立模型分别被 KB JSON / Agent / Memory 占用
    mid_q = c.post(
        "/api/v1/models",
        json={
            "name": "q-model",
            "type": "KnowledgeQA",
            "source": "remote",
            "parameters": {"provider": "openai", "base_url": "https://api.openai.com/v1"},
        },
    ).json()["data"]["id"]
    mid_chat = c.post(
        "/api/v1/models",
        json={
            "name": "agent-chat",
            "type": "KnowledgeQA",
            "source": "remote",
            "parameters": {"provider": "openai", "base_url": "https://api.openai.com/v1"},
        },
    ).json()["data"]["id"]
    mid_emb = c.post(
        "/api/v1/models",
        json={
            "name": "mem-emb",
            "type": "Embedding",
            "source": "remote",
            "parameters": {"provider": "generic", "base_url": "http://127.0.0.1:9/v1"},
        },
    ).json()["data"]["id"]

    kb = c.post("/api/v1/knowledge-bases", json={"name": "kb-json", "type": "document"}).json()["data"]
    upd = c.put(
        f"/api/v1/knowledge-bases/{kb['id']}",
        json={"question_generation_config": {"enabled": True, "model_id": mid_q}},
    )
    assert upd.status_code == 200, upd.text

    agent = c.post(
        "/api/v1/agents",
        json={"name": "a1", "config": {"model_id": mid_chat, "agent_mode": "quick-answer"}},
    )
    assert agent.status_code == 200, agent.text

    mem = c.put("/api/v1/tenants/kv/memory-config", json={"embedding_model_id": mid_emb})
    assert mem.status_code == 200, mem.text

    d1 = c.delete(f"/api/v1/models/{mid_q}").json()
    assert d1["error"]["code"] == 2300
    assert any("question_model" in (x.get("bindings") or []) for x in d1["error"]["details"]["knowledge_bases"])

    d2 = c.delete(f"/api/v1/models/{mid_chat}").json()
    assert d2["error"]["code"] == 2300
    assert d2["error"]["details"]["agent_total"] >= 1

    d3 = c.delete(f"/api/v1/models/{mid_emb}").json()
    assert d3["error"]["code"] == 2300
    assert "embedding_model" in d3["error"]["details"]["long_term_memory"]["bindings"]


def test_delete_succeeds_when_unused(tmp_path: Path):
    c = _app(tmp_path)
    mid = c.post(
        "/api/v1/models",
        json={
            "name": "unused-remote",
            "type": "KnowledgeQA",
            "source": "remote",
            "parameters": {"provider": "openai", "base_url": "https://api.openai.com/v1"},
        },
    ).json()["data"]["id"]
    deleted = c.delete(f"/api/v1/models/{mid}")
    assert deleted.status_code == 204
    assert c.get(f"/api/v1/models/{mid}").status_code == 404


def test_ollama_status_unavailable_when_unreachable(tmp_path: Path):
    c = _app(tmp_path)
    with mock.patch(
        "ragbase.models.runtime.ollama_client._http_get_json",
        side_effect=OSError("refused"),
    ):
        r = c.get("/api/v1/initialization/ollama/status")
        assert r.status_code == 200
        assert r.json()["data"]["available"] is False


def test_tenant_kv_persists_defaults_and_memory(tmp_path: Path):
    """空间默认 / 长期记忆配置写入 ragbase_tenant_kv，清空进程缓存后仍能读回。"""
    from ragbase.services.model import (
        reset_default_settings_for_tests,
        reset_memory_config_for_tests,
    )

    c = _app(tmp_path)
    c.get("/api/v1/models")
    put_d = c.put(
        "/api/v1/tenants/kv/default-settings",
        json={"chat_model_id": "local-summary", "embedding_model_id": "local-embedding"},
    )
    assert put_d.status_code == 200, put_d.text
    put_m = c.put(
        "/api/v1/tenants/kv/memory-config",
        json={"enabled": True, "embedding_model_id": "local-embedding"},
    )
    assert put_m.status_code == 200, put_m.text

    reset_default_settings_for_tests()
    reset_memory_config_for_tests()

    got_d = c.get("/api/v1/tenants/kv/default-settings").json()["data"]
    assert got_d["chat_model_id"] == "local-summary"
    assert got_d["embedding_model_id"] == "local-embedding"
    got_m = c.get("/api/v1/tenants/kv/memory-config").json()["data"]
    assert got_m["enabled"] is True
    assert got_m["embedding_model_id"] == "local-embedding"
