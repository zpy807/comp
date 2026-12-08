"""知识图谱公共查询路由：POST /knowledge-bases/{id}/graph-search。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException

from ragbase.graph.search_service import GraphSearchError, GraphSearchService
from ragbase.graph.types import GraphSearchRequest
from ragbase.services.knowledge_base import KnowledgeBaseService


def _ok(data: Any) -> dict:
    return {"success": True, "data": data}


def mount_graph_routes(app, session_factory) -> None:
    router = APIRouter(prefix="/api/v1", tags=["ragbase-graph"])

    @router.post("/knowledge-bases/{kb_id}/graph-search")
    def graph_search(kb_id: str, body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            try:
                kb = KnowledgeBaseService(session).GetKnowledgeBase(kb_id)
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from exc
            req = GraphSearchRequest(
                query=str(body.get("query") or ""),
                max_nodes=int(body.get("max_nodes") or 0),
                max_relations=int(body.get("max_relations") or 0),
                max_source_chunks=int(body.get("max_source_chunks") or 0),
            )
            svc = GraphSearchService(session=session)
            try:
                result = svc.Search(kb, req)
            except GraphSearchError as exc:
                raise HTTPException(exc.status, exc.message) from exc
            return _ok(result.to_dict())

    app.include_router(router)
