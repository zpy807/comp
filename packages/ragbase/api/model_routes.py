"""模型管理 / 初始化探测 / 空间默认模型路由。"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query, Response
from fastapi.responses import JSONResponse

from ragbase.config.builtin_models import load_builtin_models_yaml
from ragbase.config.loader import get_app_config
from ragbase.models.dto import model_to_response
from ragbase.models.providers.builtins import get_provider, list_providers, provider_to_dict
from ragbase.models.runtime.factory import get_asr, get_chat, get_embedder, get_reranker, get_vlm
from ragbase.models.runtime import ollama_client
from ragbase.models.runtime.resolve import resolve_catalog
from ragbase.models.types import ModelInUseError
from ragbase.services import model_catalog as catalog_svc
from ragbase.services.model import (
    ModelService,
    get_default_settings,
    get_memory_config,
    set_memory_config,
)


def _ok(data: Any = None, **extra: Any) -> dict:
    body: dict[str, Any] = {"success": True}
    if data is not None:
        body["data"] = data
    body.update(extra)
    return body


def _redact_request_preview(preview: dict[str, Any]) -> dict[str, Any]:
    out = dict(preview)
    if "api_key" in out:
        out["api_key"] = "***" if out["api_key"] else ""
    headers = dict(out.get("headers") or {})
    if "Authorization" in headers:
        headers["Authorization"] = "Bearer ***"
    out["headers"] = headers
    return out


def mount_model_routes(app, session_factory, data_dir: Path | None = None) -> None:
    _ = data_dir
    router = APIRouter(prefix="/api/v1", tags=["ragbase-models"])

    def svc(session) -> ModelService:
        s = ModelService(session, session_factory=session_factory)
        s.EnsureSeedBuiltins()
        return s

    # ---------- providers / catalog / cloud ----------

    @router.get("/models/providers")
    def list_model_providers(model_type: str | None = Query(default=None)):
        with session_factory() as session:
            catalog_svc.ensure_effective_loaded(session)
            session.commit()
        rows = [provider_to_dict(p) for p in list_providers(model_type)]
        return _ok(rows)

    @router.get("/models/providers/{provider_id}")
    def get_model_provider(provider_id: str):
        with session_factory() as session:
            catalog_svc.ensure_effective_loaded(session)
            session.commit()
        p = get_provider(provider_id)
        if p is None:
            raise HTTPException(404, "provider not found")
        return _ok(provider_to_dict(p))

    @router.api_route("/models/catalog/resolve", methods=["GET", "POST"])
    def catalog_resolve(
        provider: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        model_type: str | None = None,
        body: dict | None = Body(default=None),
    ):
        with session_factory() as session:
            catalog_svc.ensure_effective_loaded(session)
            session.commit()
        b = body or {}
        return _ok(
            resolve_catalog(
                provider=str(b.get("provider") or provider or ""),
                model=str(b.get("model") or model or ""),
                base_url=str(b.get("base_url") or base_url or ""),
                model_type=str(b.get("model_type") or model_type or "KnowledgeQA"),
                spec=b.get("spec"),
                extra=b.get("extra_config") or b.get("extra"),
            )
        )

    @router.get("/models/ragbasecloud/status")
    def ragbasecloud_status():
        return _ok({"configured": False, "available": False, "message": "not configured"})

    # ---------- CRUD ----------

    @router.get("/models")
    def list_models(type: str | None = Query(default=None)):
        with session_factory() as session:
            ms = svc(session)
            rows = ms.ListModels(model_type=type)
            data = ms.ApplyDefaultsProjection(rows)
            session.commit()
            return _ok(data)

    @router.post("/models")
    def create_model(body: dict = Body(...)):
        with session_factory() as session:
            ms = svc(session)
            try:
                row = ms.CreateModel(body)
                session.commit()
                if (row.source or "") == "local" and (row.status or "") == "downloading":
                    ms.ScheduleLocalPull(row.id, row.name)
                return _ok(model_to_response(row))
            except ValueError as e:
                session.rollback()
                raise HTTPException(400, str(e)) from e

    @router.get("/models/{model_id}")
    def get_model(model_id: str):
        with session_factory() as session:
            ms = svc(session)
            try:
                row = ms.GetModelByID(model_id)
            except ValueError as e:
                raise HTTPException(404, str(e)) from e
            return _ok(model_to_response(row))

    @router.put("/models/{model_id}")
    def update_model(model_id: str, body: dict = Body(...)):
        with session_factory() as session:
            ms = svc(session)
            try:
                row = ms.UpdateModel(model_id, body)
                session.commit()
                return _ok(model_to_response(row))
            except ValueError as e:
                session.rollback()
                code = 404 if "not found" in str(e) else 400
                raise HTTPException(code, str(e)) from e

    @router.patch("/models/{model_id}")
    def patch_model(model_id: str, body: dict = Body(...)):
        with session_factory() as session:
            ms = svc(session)
            try:
                row = ms.PatchModel(model_id, body)
                session.commit()
                return _ok(model_to_response(row))
            except ValueError as e:
                session.rollback()
                raise HTTPException(400, str(e)) from e

    @router.delete("/models/{model_id}")
    def delete_model(model_id: str):
        with session_factory() as session:
            ms = svc(session)
            try:
                ms.DeleteModel(model_id)
                session.commit()
                return Response(status_code=204)
            except ModelInUseError as e:
                session.rollback()
                # 对齐前端 modelUsage.ts：error.code=2300 + details
                return JSONResponse(
                    status_code=400,
                    content={
                        "success": False,
                        "error": {
                            "code": 2300,
                            "message": str(e),
                            "details": e.usage.to_dict(),
                        },
                    },
                )
            except ValueError as e:
                session.rollback()
                raise HTTPException(400, str(e)) from e

    @router.post("/models/{model_id}/copy")
    def copy_model(model_id: str, body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            ms = svc(session)
            try:
                row = ms.CopyModel(model_id, str(body.get("display_name") or ""))
                session.commit()
                if (row.source or "") == "local" and (row.status or "") == "downloading":
                    ms.ScheduleLocalPull(row.id, row.name)
                return _ok(model_to_response(row))
            except ValueError as e:
                session.rollback()
                raise HTTPException(400, str(e)) from e

    @router.put("/models/{model_id}/credentials")
    def put_credentials(model_id: str, body: dict = Body(...)):
        with session_factory() as session:
            ms = svc(session)
            try:
                data = ms.UpdateModelCredentials(model_id, body)
                session.commit()
                return _ok(data)
            except ValueError as e:
                session.rollback()
                raise HTTPException(400, str(e)) from e

    @router.delete("/models/{model_id}/credentials/{field}")
    def delete_credential(model_id: str, field: str):
        with session_factory() as session:
            ms = svc(session)
            try:
                ms.ClearModelCredential(model_id, field)
                session.commit()
                return Response(status_code=204)
            except ValueError as e:
                session.rollback()
                raise HTTPException(400, str(e)) from e

    @router.post("/models/{model_id}/debug")
    def debug_model(model_id: str, body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            ms = svc(session)
            try:
                row = ms.GetModelByID(model_id)
            except ValueError as e:
                raise HTTPException(404, str(e)) from e
            t0 = time.perf_counter()
            preview: dict[str, Any] = {
                "model": row.name,
                "type": row.type,
                "base_url": (row.parameters or {}).get("base_url") or "",
                "api_key": bool((row.parameters or {}).get("api_key")),
            }
            raw: Any = None
            try:
                if row.type == "Embedding":
                    emb = get_embedder(row)
                    vecs = emb.embed(str(body.get("text") or "hello"))
                    raw = {"dimensions": len(vecs[0]) if vecs else 0, "count": len(vecs)}
                    preview["path"] = "/embeddings"
                elif row.type == "Rerank":
                    rr = get_reranker(row)
                    raw = rr.rerank(
                        str(body.get("query") or "q"),
                        list(body.get("documents") or ["a", "b"]),
                    )
                    preview["path"] = "/rerank"
                elif row.type == "ASR":
                    raw = get_asr(row).transcribe()
                    preview["path"] = "/audio/transcriptions"
                elif row.type == "VLLM":
                    raw = get_vlm(row).predict(str(body.get("prompt") or "describe"))
                    preview["path"] = "/chat/completions"
                else:
                    raw = get_chat(row).chat(
                        [{"role": "user", "content": str(body.get("prompt") or "ping")}]
                    )
                    preview["path"] = "/chat/completions"
                ok = True
                err = None
            except Exception as e:
                ok = False
                err = str(e)
                raw = None
            elapsed = int((time.perf_counter() - t0) * 1000)
            session.commit()
            return _ok(
                {
                    "ok": ok,
                    "elapsed_ms": elapsed,
                    "request": _redact_request_preview(preview),
                    "raw_response": raw,
                    "observations": [] if ok else [err],
                    "error": err,
                }
            )

    # ---------- tenant defaults ----------

    @router.get("/tenants/kv/default-settings")
    def get_defaults():
        with session_factory() as session:
            return _ok(get_default_settings(1, session=session))

    @router.put("/tenants/kv/default-settings")
    def put_defaults(body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            ms = svc(session)
            try:
                data = ms.PutTenantDefaults(body or {})
                session.commit()
                return _ok(data)
            except ValueError as e:
                session.rollback()
                raise HTTPException(400, str(e)) from e

    @router.get("/tenants/kv/memory-config")
    def get_memory_cfg():
        with session_factory() as session:
            return _ok(get_memory_config(1, session=session))

    @router.put("/tenants/kv/memory-config")
    def put_memory_cfg(body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            data = set_memory_config(1, body or {}, session=session)
            session.commit()
            return _ok(data)

    # ---------- system admin model catalog（裸 CatalogState，无 success 包装）----------

    @router.get("/system/admin/model-catalog")
    def admin_get_catalog():
        with session_factory() as session:
            state = catalog_svc.get_state(session)
            session.commit()
            return state

    @router.post("/system/admin/model-catalog/preview")
    def admin_preview_catalog(body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            try:
                state = catalog_svc.preview(session, body or {})
                session.commit()
                return state
            except catalog_svc.CatalogVersionConflict as e:
                session.rollback()
                return JSONResponse(status_code=409, content={"error": str(e)})
            except catalog_svc.CatalogInvalid as e:
                session.rollback()
                return JSONResponse(status_code=400, content={"error": f"invalid model catalog: {e}"})

    @router.put("/system/admin/model-catalog")
    def admin_publish_catalog(body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            try:
                state = catalog_svc.publish(session, body or {})
                session.commit()
                return state
            except catalog_svc.CatalogVersionConflict as e:
                session.rollback()
                return JSONResponse(status_code=409, content={"error": str(e)})
            except catalog_svc.CatalogInvalid as e:
                session.rollback()
                return JSONResponse(status_code=400, content={"error": f"invalid model catalog: {e}"})

    # ---------- initialization checks ----------

    def _run_check(body: dict, kind: str) -> dict:
        with session_factory() as session:
            ms = svc(session)
            try:
                tmp = ms.TemporaryModelFromTestRequest({**body, "type": body.get("type") or kind})
            except ValueError as e:
                raise HTTPException(400, str(e)) from e
            # 按探测类型覆盖 type
            type_map = {
                "KnowledgeQA": "KnowledgeQA",
                "Embedding": "Embedding",
                "Rerank": "Rerank",
                "ASR": "ASR",
                "VLLM": "VLLM",
            }
            if kind in type_map:
                tmp.type = type_map[kind]
            t0 = time.perf_counter()
            preview = {
                "model": tmp.name,
                "base_url": (tmp.parameters or {}).get("base_url") or "",
                "api_key": bool((tmp.parameters or {}).get("api_key")),
            }
            try:
                if kind == "Embedding":
                    vecs = get_embedder(tmp).embed("ragbase embedding test")
                    raw = {"dimensions": len(vecs[0]) if vecs else 0}
                elif kind == "Rerank":
                    raw = get_reranker(tmp).rerank("q", ["doc1", "doc2"])
                elif kind == "ASR":
                    raw = get_asr(tmp).transcribe()
                elif kind == "VLLM":
                    raw = get_vlm(tmp).predict("ping")
                else:
                    raw = get_chat(tmp).chat([{"role": "user", "content": "ping"}])
                ok = True
                err = None
            except Exception as e:
                ok = False
                err = str(e)
                raw = None
            elapsed = int((time.perf_counter() - t0) * 1000)
            # 前台设置页 checkRemoteModel 读 available/message；debug 面板读 ok。
            return _ok(
                {
                    "ok": ok,
                    "available": ok,
                    "message": None if ok else (err or "connection failed"),
                    "elapsed_ms": elapsed,
                    "request": _redact_request_preview(preview),
                    "raw_response": raw,
                    "error": err,
                    "dimension": (raw or {}).get("dimensions") if isinstance(raw, dict) else None,
                }
            )

    @router.post("/initialization/remote/check")
    def remote_check(body: dict = Body(default_factory=dict)):
        return _run_check(body, str(body.get("type") or "KnowledgeQA"))

    @router.post("/initialization/embedding/test")
    def embedding_test(body: dict = Body(default_factory=dict)):
        return _run_check({**body, "type": "Embedding"}, "Embedding")

    @router.post("/initialization/rerank/check")
    def rerank_check(body: dict = Body(default_factory=dict)):
        return _run_check({**body, "type": "Rerank"}, "Rerank")

    @router.post("/initialization/asr/check")
    def asr_check(body: dict = Body(default_factory=dict)):
        return _run_check({**body, "type": "ASR"}, "ASR")

    @router.post("/initialization/multimodal/test")
    def multimodal_test(body: dict = Body(default_factory=dict)):
        return _run_check({**body, "type": "VLLM"}, "VLLM")

    @router.get("/initialization/ollama/status")
    def ollama_status():
        _ = get_app_config()
        return _ok(ollama_client.probe_status())

    @router.get("/initialization/ollama/models")
    def ollama_models():
        try:
            models = ollama_client.list_installed_models()
            return _ok({"models": models})
        except Exception:
            return _ok({"models": []})

    @router.post("/initialization/ollama/models/check")
    def ollama_models_check(body: dict = Body(default_factory=dict)):
        names = body.get("models") or []
        if not isinstance(names, list):
            raise HTTPException(400, "models must be a list")
        try:
            return _ok({"models": ollama_client.check_models_installed([str(x) for x in names])})
        except Exception as e:
            # 不可达时全部 false
            return _ok({"models": {str(x): False for x in names}, "error": str(e)[:200]})

    @router.post("/initialization/ollama/models/download")
    def ollama_models_download(body: dict = Body(default_factory=dict)):
        name = str(body.get("modelName") or body.get("model_name") or "").strip()
        if not name:
            raise HTTPException(400, "modelName required")
        try:
            data = ollama_client.start_download(name)
            return _ok(data)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e

    @router.get("/initialization/ollama/download/progress/{task_id}")
    def ollama_download_progress(task_id: str):
        task = ollama_client.get_download_task(task_id)
        if task is None:
            raise HTTPException(404, "task not found")
        return _ok(task.to_dict())

    @router.get("/initialization/ollama/download/tasks")
    def ollama_download_tasks():
        return _ok(ollama_client.list_download_tasks())

    # ---------- 图谱抽取配置向导（对齐 initialization extract endpoints）----------
    def _resolve_chat_client(model_id: str):
        if not model_id:
            return None
        with session_factory() as session:
            from ragbase.store.db import RagbaseModel

            row = session.get(RagbaseModel, model_id)
            if row is None:
                return None
            try:
                return get_chat(row)
            except Exception:
                return None

    def _chat_content(resp: Any) -> str:
        if isinstance(resp, str):
            return resp
        if isinstance(resp, dict):
            choices = resp.get("choices") or []
            if choices:
                msg = choices[0].get("message") or {}
                return str(msg.get("content") or "")
            return str(resp.get("content") or "")
        return str(resp or "")

    @router.post("/initialization/extract/text-relation")
    def extract_text_relation(body: dict = Body(default_factory=dict)):
        text = str(body.get("text") or "")
        tags = list(body.get("tags") or [])
        model_id = str(body.get("model_id") or "")
        if not text.strip():
            raise HTTPException(400, "文本内容不能为空")
        if len(text) > 5000:
            raise HTTPException(400, "文本内容长度不能超过5000字符")
        if not tags:
            raise HTTPException(400, "至少需要选择一个关系标签")
        try:
            from ragbase.graph.extract import ExtractChunk

            chat = _resolve_chat_client(model_id)

            def _chat_fn(messages):
                if chat is None:
                    tag = tags[0] if tags else "Related"
                    return (
                        '[{"entity":"EntityA","entity_attributes":["demo"]},'
                        '{"entity":"EntityB","entity_attributes":["demo"]},'
                        f'{{"relation_source":"EntityA","relation":"{tag}",'
                        '"relation_target":"EntityB"}]'
                    )
                return _chat_content(chat.chat(messages))

            graph = ExtractChunk(text, chat_fn=_chat_fn, tags=tags)
            return _ok(
                {
                    "nodes": [
                        {"name": n.name, "attributes": list(n.attributes or [])}
                        for n in (graph.node or [])
                    ],
                    "relations": [
                        {"node1": r.node1, "node2": r.node2, "type": r.type}
                        for r in (graph.relation or [])
                    ],
                }
            )
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(500, f"文本关系提取失败: {exc}") from exc

    @router.post("/initialization/extract/fabri-text")
    def fabri_text(body: dict = Body(default_factory=dict)):
        tags = list(body.get("tags") or [])
        model_id = str(body.get("model_id") or "")
        from ragbase.graph.prompts import FABRI_TEXT_WITH_NO_TAG, FABRI_TEXT_WITH_TAG
        import json as _json

        if tags:
            prompt = FABRI_TEXT_WITH_TAG % _json.dumps(tags, ensure_ascii=False)
        else:
            prompt = FABRI_TEXT_WITH_NO_TAG
        chat = _resolve_chat_client(model_id)
        if chat is None:
            sample = (
                f"This is a sample text about {', '.join(tags) or 'general topics'} "
                "for knowledge graph extract configuration preview."
            )
            return _ok({"text": sample})
        try:
            result = _chat_content(chat.chat([{"role": "user", "content": prompt}]))
            return _ok({"text": result})
        except Exception as exc:
            raise HTTPException(500, f"failed to generate fabri text: {exc}") from exc

    @router.post("/initialization/extract/fabri-tag")
    def fabri_tag(body: dict = Body(default_factory=dict)):
        _ = body
        import random

        tag_options = [
            "Content",
            "Culture",
            "Person",
            "Event",
            "Time",
            "Location",
            "Work",
            "Author",
            "Relation",
            "Attribute",
        ]
        n = random.randint(1, max(1, len(tag_options) - 1))
        picked = random.sample(tag_options, n)
        return _ok({"tags": picked})

    # 运维：手动触发 YAML 加载（测试用）
    @router.post("/models/builtins/reload")
    def reload_builtins(body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            try:
                result = load_builtin_models_yaml(session, body.get("path"))
                session.commit()
                return _ok(result)
            except Exception as e:
                session.rollback()
                raise HTTPException(400, str(e)) from e

    app.include_router(router)
