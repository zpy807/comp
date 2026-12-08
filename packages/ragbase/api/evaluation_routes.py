"""评估 HTTP：POST/GET /api/v1/evaluation。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query

from ragbase.evaluation.service import EvaluationService


def _ok(data: Any) -> dict:
    return {"success": True, "data": data}


def mount_evaluation_routes(app, session_factory, *, data_dir=None) -> None:
    router = APIRouter(prefix="/api/v1", tags=["ragbase-evaluation"])
    # 进程内单例服务，任务存在内存里
    svc = EvaluationService(session_factory, data_dir=data_dir)

    @router.post("/evaluation")
    def create_evaluation(body: dict = Body(default_factory=dict)):
        body = body or {}
        try:
            detail = svc.Evaluation(
                dataset_id=str(body.get("dataset_id") or ""),
                knowledge_base_id=str(body.get("knowledge_base_id") or ""),
                chat_id=str(body.get("chat_id") or ""),
                rerank_id=str(body.get("rerank_id") or ""),
                tenant_id=int(body.get("tenant_id") or 1),
            )
            return _ok(detail.to_dict())
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except Exception as exc:
            raise HTTPException(500, str(exc)) from exc

    @router.get("/evaluation")
    def get_evaluation_result(task_id: str = Query(...)):
        if not task_id:
            raise HTTPException(400, "task_id is required")
        try:
            detail = svc.EvaluationResult(task_id)
            return _ok(detail.to_dict())
        except KeyError:
            raise HTTPException(404, "task not found") from None
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from exc

    app.include_router(router)
    # 挂到 app.state，测试里方便拿服务实例改钩子
    app.state.evaluation_service = svc
