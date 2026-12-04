"""把 .env 里的 DeepSeek / SiliconFlow 密钥写入本机模型配置。

用法（API 已启动）：
  python scripts/configure_remote_models.py
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_env(path: Path) -> None:
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


def _req(method: str, url: str, body: dict | None = None) -> dict:
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "Authorization": "Bearer admin",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            raw = resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"{method} {url} -> {exc.code}: {detail}") from exc
    return json.loads(raw) if raw else {}


def _upsert_model(base: str, payload: dict) -> str:
    mid = payload["id"]
    listed = _req("GET", f"{base}/api/v1/models").get("data") or []
    existing = next((m for m in listed if m.get("id") == mid), None)
    if existing is None:
        created = _req("POST", f"{base}/api/v1/models", payload)
        row = created.get("data") or {}
        print(f"created {row.get('type')} {mid}")
        return mid
    # 更新展示信息（不含密钥）
    patch = {
        "name": payload["name"],
        "display_name": payload.get("display_name") or payload["name"],
        "parameters": {
            k: v
            for k, v in (payload.get("parameters") or {}).items()
            if k != "api_key"
        },
        "is_default": bool(payload.get("is_default")),
    }
    _req("PUT", f"{base}/api/v1/models/{mid}", patch)
    api_key = (payload.get("parameters") or {}).get("api_key") or ""
    if api_key:
        _req("PUT", f"{base}/api/v1/models/{mid}/credentials", {"api_key": api_key})
    print(f"updated {payload.get('type')} {mid}")
    return mid


def main() -> int:
    _load_env(ROOT / ".env")
    deepseek = (os.getenv("DEEPSEEK_API_KEY") or "").strip()
    silicon = (os.getenv("SILICONFLOW_API_KEY") or "").strip()
    base = (os.getenv("COMP_API_BASE") or "http://127.0.0.1:8000").rstrip("/")
    if not deepseek:
        print("缺少 DEEPSEEK_API_KEY（写在 .env）", file=sys.stderr)
        return 1
    if not silicon:
        print("缺少 SILICONFLOW_API_KEY（写在 .env）", file=sys.stderr)
        return 1

    chat_id = _upsert_model(
        base,
        {
            "id": "deepseek-chat",
            "name": "deepseek-chat",
            "display_name": "DeepSeek Chat",
            "type": "KnowledgeQA",
            "source": "remote",
            "is_default": True,
            "parameters": {
                "provider": "deepseek",
                "base_url": "https://api.deepseek.com/v1",
                "api_key": deepseek,
            },
        },
    )
    emb_id = _upsert_model(
        base,
        {
            "id": "siliconflow-bge-m3",
            "name": "BAAI/bge-m3",
            "display_name": "SiliconFlow BGE-M3",
            "type": "Embedding",
            "source": "remote",
            "is_default": True,
            "parameters": {
                "provider": "siliconflow",
                "base_url": "https://api.siliconflow.cn/v1",
                "api_key": silicon,
                "embedding_parameters": {"dimension": 1024},
            },
        },
    )
    rerank_id = _upsert_model(
        base,
        {
            "id": "siliconflow-bge-reranker-v2-m3",
            "name": "BAAI/bge-reranker-v2-m3",
            "display_name": "SiliconFlow BGE Reranker",
            "type": "Rerank",
            "source": "remote",
            "is_default": True,
            "parameters": {
                "provider": "siliconflow",
                "base_url": "https://api.siliconflow.cn/v1",
                "api_key": silicon,
            },
        },
    )

    defaults = _req(
        "PUT",
        f"{base}/api/v1/tenants/kv/default-settings",
        {
            "chat_model_id": chat_id,
            "utility_model_id": chat_id,
            "embedding_model_id": emb_id,
            "rerank_model_id": rerank_id,
        },
    )
    print("default-settings:", json.dumps(defaults.get("data") or defaults, ensure_ascii=False))

    mem = _req(
        "PUT",
        f"{base}/api/v1/tenants/kv/memory-config",
        {"enabled": True, "embedding_model_id": emb_id},
    )
    print("memory-config:", json.dumps(mem.get("data") or mem, ensure_ascii=False))
    print("ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
