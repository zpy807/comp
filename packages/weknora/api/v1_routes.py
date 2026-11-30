"""HTTP 路由对齐 WeKnora /api/v1/knowledge-bases|knowledge|chunks|tenant-api-keys。"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, File, Header, HTTPException, UploadFile
from pydantic import BaseModel, Field

from common.adapters import LocalFileStore
from weknora.services.agent import AgentService
from weknora.services.api_key import TenantAPIKeyService
from weknora.services.chunk import ChunkService
from weknora.services.knowledge import KnowledgeService
from weknora.services.knowledge_base import KnowledgeBaseService
from weknora.services.retriever import HybridSearchService
from weknora.types.models import SearchParams

router = APIRouter(prefix="/api/v1", tags=["weknora-v1"])


class CreateKBIn(BaseModel):
    name: str
    type: str = "document"
    description: str = ""


class UpdateKBIn(BaseModel):
    name: str | None = None
    description: str | None = None


class HybridSearchIn(BaseModel):
    query_text: str = ""
    vector_threshold: float = 0.0
    keyword_threshold: float = 0.0
    match_count: int = 5
    disable_keywords_match: bool = False
    disable_vector_match: bool = False
    knowledge_ids: list[str] = Field(default_factory=list)
    knowledge_base_ids: list[str] = Field(default_factory=list)


class UpdateChunkIn(BaseModel):
    content: str
    is_enabled: bool | None = None


class RevertChunkIn(BaseModel):
    revision: int


class CreateAPIKeyIn(BaseModel):
    name: str
    full_access: bool = False
    knowledge_base_ids: list[str] = Field(default_factory=list)
    capabilities: list[str] | None = None


class ProposeIn(BaseModel):
    action_type: str
    payload: dict[str, Any]


class ManualKnowledgeIn(BaseModel):
    title: str
    content: str


class KnowledgeSearchIn(BaseModel):
    query_text: str
    knowledge_base_id: str
    match_count: int = 5
    knowledge_ids: list[str] = Field(default_factory=list)


class KnowledgeQAIn(BaseModel):
    query_text: str
    knowledge_base_id: str
    match_count: int = 5
    session_id: str | None = None


class ToolRunIn(BaseModel):
    tool: str
    args: dict[str, Any] = Field(default_factory=dict)


def _ok(data: Any, **extra: Any) -> dict:
    body = {"success": True, "data": data}
    body.update(extra)
    return body


def mount_weknora_v1(app, session_factory, data_dir: Path) -> None:
    files_root = data_dir / "weknora_files"

    def services(session):
        store = LocalFileStore(files_root)
        kb = KnowledgeBaseService(session)
        kn = KnowledgeService(session, store)
        chunk = ChunkService(session)
        search = HybridSearchService(session)
        keys = TenantAPIKeyService(session)
        agent = AgentService(session, kn)
        return kb, kn, chunk, search, keys, agent

    def actor_from_headers(
        authorization: str | None, x_api_key: str | None, session
    ) -> tuple[str, Any | None]:
        keys = TenantAPIKeyService(session)
        if x_api_key:
            k = keys.Authenticate(x_api_key)
            if k is None:
                raise HTTPException(401, "invalid api key")
            return f"apikey:{k.id}", k
        if authorization and authorization.lower().startswith("bearer "):
            return authorization.split(" ", 1)[1].strip() or "admin", None
        return "admin", None

    def _parser_engines_payload():
        from weknora.docreader.parser import registry

        # 前端 ParserEngineInfo 用 Go 风格字段名（Name/FileTypes/Available）。
        rows = []
        for eng in registry.list_engines():
            rows.append(
                {
                    "Name": eng.get("name"),
                    "Description": eng.get("description") or "",
                    "FileTypes": eng.get("file_types") or [],
                    "Available": eng.get("available", True),
                    "UnavailableReason": eng.get("unavailable_reason") or "",
                    # 兼容小写字段
                    "name": eng.get("name"),
                    "file_types": eng.get("file_types") or [],
                    "available": eng.get("available", True),
                }
            )
        return {
            "success": True,
            "data": rows,
            "connected": True,
            "docreader_transport": "local",
        }

    @router.get("/parser/engines")
    def list_engines():
        return _parser_engines_payload()

    @router.get("/system/parser-engines")
    def list_system_parser_engines():
        return _parser_engines_payload()

    @router.post("/knowledge-bases")
    def create_kb(
        body: CreateKBIn,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            actor, _ = actor_from_headers(authorization, x_api_key, session)
            kb, *_ = services(session)
            row = kb.CreateKnowledgeBase(
                body.name, kb_type=body.type, description=body.description, creator_id=actor
            )
            session.commit()
            return _ok(row.to_dict())

    @router.get("/knowledge-bases")
    def list_kbs():
        with session_factory() as session:
            kb, *_ = services(session)
            return _ok([x.to_dict() for x in kb.ListKnowledgeBases()])

    @router.get("/knowledge-bases/{kb_id}")
    def get_kb(kb_id: str):
        with session_factory() as session:
            kb, *_ = services(session)
            try:
                return _ok(kb.GetKnowledgeBase(kb_id).to_dict())
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from exc

    @router.put("/knowledge-bases/{kb_id}")
    def update_kb(kb_id: str, body: UpdateKBIn):
        with session_factory() as session:
            kb, *_ = services(session)
            try:
                row = kb.UpdateKnowledgeBase(kb_id, name=body.name, description=body.description)
                session.commit()
                return _ok(row.to_dict())
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from exc

    @router.delete("/knowledge-bases/{kb_id}")
    def delete_kb(kb_id: str):
        with session_factory() as session:
            kb, *_ = services(session)
            try:
                kb.DeleteKnowledgeBase(kb_id)
                session.commit()
                return _ok({"id": kb_id})
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from exc

    @router.post("/knowledge-bases/{kb_id}/hybrid-search")
    def hybrid_search(kb_id: str, body: HybridSearchIn):
        with session_factory() as session:
            *_, search, _, _ = services(session)
            # unpack correctly
            kb_svc, kn, chunk, search, keys, agent = services(session)
            if not body.query_text.strip():
                raise HTTPException(400, "query_text is required")
            params = SearchParams(
                query_text=body.query_text,
                vector_threshold=body.vector_threshold,
                keyword_threshold=body.keyword_threshold,
                match_count=body.match_count,
                disable_keywords_match=body.disable_keywords_match,
                disable_vector_match=body.disable_vector_match,
                knowledge_ids=body.knowledge_ids,
                knowledge_base_ids=body.knowledge_base_ids,
            )
            results = search.HybridSearch(kb_id, params)
            return _ok([r.to_dict() for r in results])

    @router.post("/knowledge-bases/{kb_id}/knowledge/file")
    async def upload_file(
        kb_id: str,
        file: UploadFile = File(...),
        folder_path: str = "",
        parser_engine: str = "",
        process: bool = True,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        data = await file.read()
        with session_factory() as session:
            actor, _ = actor_from_headers(authorization, x_api_key, session)
            _, kn, *_ = services(session)
            try:
                row = kn.CreateKnowledgeFromFile(
                    kb_id,
                    file.filename or "upload.bin",
                    data,
                    folder_path=folder_path,
                    creator_id=actor,
                    parser_engine=parser_engine,
                )
                if process:
                    row = kn.ProcessKnowledge(row.id, parser_engine=parser_engine)
                session.commit()
                return _ok(row.to_dict())
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from exc
            except Exception as exc:  # noqa: BLE001
                raise HTTPException(400, str(exc)) from exc

    @router.post("/knowledge-bases/{kb_id}/knowledge/manual")
    def create_manual(kb_id: str, body: ManualKnowledgeIn):
        with session_factory() as session:
            _, kn, *_ = services(session)
            try:
                row = kn.CreateManualKnowledge(kb_id, body.title, body.content)
                session.commit()
                return _ok(row.to_dict())
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from exc

    @router.get("/knowledge-bases/{kb_id}/knowledge")
    def list_knowledge(
        kb_id: str,
        folder_path: str | None = None,
        page: int = 1,
        page_size: int = 35,
    ):
        with session_factory() as session:
            _, kn, *_ = services(session)
            rows = [r.to_dict() for r in kn.ListKnowledge(kb_id, folder_path=folder_path)]
            total = len(rows)
            start = max(0, (page - 1) * page_size)
            end = start + page_size
            return {"success": True, "data": rows[start:end], "total": total}

    @router.get("/knowledge-bases/{kb_id}/knowledge/folders")
    def list_folders(kb_id: str):
        with session_factory() as session:
            _, kn, *_ = services(session)
            return _ok(kn.ListKnowledgeFolders(kb_id))

    @router.get("/knowledge/{knowledge_id}")
    def get_knowledge(knowledge_id: str):
        with session_factory() as session:
            _, kn, *_ = services(session)
            try:
                return _ok(kn.GetKnowledge(knowledge_id).to_dict())
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from exc

    @router.post("/knowledge/{knowledge_id}/reparse")
    def reparse(knowledge_id: str, parser_engine: str = ""):
        with session_factory() as session:
            _, kn, *_ = services(session)
            try:
                row = kn.ReparseKnowledge(knowledge_id, parser_engine=parser_engine)
                session.commit()
                return _ok(row.to_dict())
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from exc

    @router.delete("/knowledge/{knowledge_id}")
    def delete_knowledge(knowledge_id: str):
        with session_factory() as session:
            _, kn, *_ = services(session)
            try:
                kn.DeleteKnowledge(knowledge_id)
                session.commit()
                return _ok({"id": knowledge_id})
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from exc

    @router.get("/chunks/{knowledge_id}")
    def list_chunks(knowledge_id: str, page: int = 1, page_size: int = 25):
        with session_factory() as session:
            kb_svc, kn, chunk, search, keys, agent = services(session)
            rows = [c.to_dict() for c in chunk.ListKnowledgeChunks(knowledge_id)]
            total = len(rows)
            start = max(0, (page - 1) * page_size)
            return {"success": True, "data": rows[start : start + page_size], "total": total}

    @router.get("/chunks/by-id/{chunk_id}")
    def get_chunk(chunk_id: str):
        with session_factory() as session:
            kb_svc, kn, chunk, search, keys, agent = services(session)
            try:
                return _ok(chunk.GetChunkByIDOnly(chunk_id).to_dict())
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from exc

    @router.put("/chunks/{knowledge_id}/{chunk_id}")
    def update_chunk(
        knowledge_id: str,
        chunk_id: str,
        body: UpdateChunkIn,
        authorization: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            actor, _ = actor_from_headers(authorization, None, session)
            kb_svc, kn, chunk, search, keys, agent = services(session)
            try:
                row = chunk.UpdateChunk(chunk_id, body.content, editor_id=actor)
                session.commit()
                return _ok(row.to_dict())
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from exc

    @router.get("/chunks/{knowledge_id}/{chunk_id}/revisions")
    def list_revisions(knowledge_id: str, chunk_id: str):
        with session_factory() as session:
            kb_svc, kn, chunk, search, keys, agent = services(session)
            return _ok([r.to_dict() for r in chunk.ListChunkRevisions(chunk_id)])

    @router.post("/chunks/{knowledge_id}/{chunk_id}/revert")
    def revert_chunk(knowledge_id: str, chunk_id: str, body: RevertChunkIn):
        with session_factory() as session:
            kb_svc, kn, chunk, search, keys, agent = services(session)
            try:
                row = chunk.RevertChunk(chunk_id, body.revision)
                session.commit()
                return _ok(row.to_dict())
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from exc

    @router.post("/tenant-api-keys")
    def create_key(body: CreateAPIKeyIn):
        with session_factory() as session:
            *_, keys, _ = services(session)
            kb_svc, kn, chunk, search, keys, agent = services(session)
            row = keys.Create(
                body.name,
                full_access=body.full_access,
                knowledge_base_ids=body.knowledge_base_ids,
                capabilities=body.capabilities,
            )
            session.commit()
            return _ok(row.to_dict(reveal=True))

    @router.get("/tenant-api-keys")
    def list_keys():
        with session_factory() as session:
            kb_svc, kn, chunk, search, keys, agent = services(session)
            return _ok([k.to_dict(reveal=False) for k in keys.List()])

    @router.post("/tenant-api-keys/{key_id}/revoke")
    def revoke_key(key_id: int):
        with session_factory() as session:
            kb_svc, kn, chunk, search, keys, agent = services(session)
            try:
                row = keys.Revoke(key_id)
                session.commit()
                return _ok(row.to_dict(reveal=False))
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from exc

    def _agent_tools_payload(session):
        *_, agent = services(session)
        # 对齐前端 AgentToolCatalog：tools/default_tools/switch_managed_tools
        tools = []
        for t in agent.ListTools():
            tools.append(
                {
                    "name": t["name"],
                    "label": t.get("desc") or t["name"],
                    "description": t.get("desc") or "",
                    "group": t.get("group") or "rag",
                    "danger": t.get("kind") == "write",
                    "requirement": {},
                }
            )
        defaults = list(agent.DefaultAllowedTools())
        return {
            "tools": tools,
            "default_tools": defaults,
            "default_allowed_tools": defaults,
            "switch_managed_tools": [],
        }

    @router.get("/agents/tools")
    def agents_tools():
        """对齐 WeKnora GET /agents/tools。"""
        with session_factory() as session:
            return _ok(_agent_tools_payload(session))

    @router.get("/agent/tools")
    def agent_tools_alias():
        with session_factory() as session:
            return _ok(_agent_tools_payload(session))

    @router.post("/knowledge-search")
    def knowledge_search(body: KnowledgeSearchIn):
        """对齐 WeKnora POST /knowledge-search。"""
        with session_factory() as session:
            *_, agent = services(session)
            try:
                hits = agent.RunReadOnly(
                    "search_knowledge",
                    knowledge_base_id=body.knowledge_base_id,
                    query_text=body.query_text,
                    match_count=body.match_count,
                    knowledge_ids=body.knowledge_ids,
                )
                return _ok(hits)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc

    @router.post("/knowledge-chat")
    def knowledge_chat(body: KnowledgeQAIn):
        """对齐 WeKnora knowledge-chat 最小闭环：chunk_search → merge → 摘录回答。"""
        with session_factory() as session:
            *_, agent = services(session)
            result = agent.KnowledgeQA(
                body.query_text,
                body.knowledge_base_id,
                match_count=body.match_count,
            )
            result["session_id"] = body.session_id
            return _ok(result)

    @router.post("/knowledge-chat/{session_id}")
    def knowledge_chat_session(session_id: str, body: KnowledgeQAIn):
        with session_factory() as session:
            *_, agent = services(session)
            result = agent.KnowledgeQA(
                body.query_text,
                body.knowledge_base_id,
                match_count=body.match_count,
            )
            result["session_id"] = session_id
            return _ok(result)

    @router.post("/agents/tools/run")
    def run_agent_tool(body: ToolRunIn):
        with session_factory() as session:
            *_, agent = services(session)
            try:
                out = agent.RunReadOnly(body.tool, **body.args)
                return _ok({"tool": body.tool, "result": out})
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc

    @router.post("/agent/actions")
    def agent_propose(
        body: ProposeIn,
        authorization: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            actor, _ = actor_from_headers(authorization, None, session)
            *_, agent = services(session)
            row = agent.Propose(body.action_type, body.payload, actor)
            session.commit()
            return _ok(row)

    @router.get("/agent/actions")
    def agent_list(status: str | None = "pending"):
        with session_factory() as session:
            *_, agent = services(session)
            return _ok(agent.ListActions(status=status))

    @router.post("/agent/actions/{action_id}/confirm")
    def agent_confirm(action_id: str, authorization: Annotated[str | None, Header()] = None):
        with session_factory() as session:
            actor, _ = actor_from_headers(authorization, None, session)
            *_, agent = services(session)
            try:
                row = agent.Confirm(action_id, actor)
                session.commit()
                return _ok(row)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc

    @router.post("/agent/actions/{action_id}/reject")
    def agent_reject(action_id: str, note: str = ""):
        with session_factory() as session:
            *_, agent = services(session)
            try:
                row = agent.Reject(action_id, "admin", note)
                session.commit()
                return _ok(row)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc

    app.include_router(router)
