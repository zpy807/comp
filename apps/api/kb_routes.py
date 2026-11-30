from __future__ import annotations

from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, File, Header, HTTPException, UploadFile
from pydantic import BaseModel, Field

from agent_core.service import AgentCore
from auth.service import ROLE_PERMS, AuthService
from common.adapters import LocalFileStore
from common.platform_models import User
from knowledge.service import KnowledgeService
from pipeline.service import ParsePipeline
from rag.service import RagService
from retrieve.service import RetrieveService

router = APIRouter(tags=["knowledge-platform"])


class LoginIn(BaseModel):
    username: str


class ApiKeyIn(BaseModel):
    name: str = "default"
    scopes: list[str] | None = None


class KbIn(BaseModel):
    code: str
    name: str
    scene_id: int | None = None
    description: str = ""
    kb_type: str = "document"


class FolderIn(BaseModel):
    name: str
    parent_id: int | None = None


class ImportIn(BaseModel):
    path: str
    title: str | None = None
    folder_id: int | None = None
    tags: list[str] = Field(default_factory=list)


class SearchIn(BaseModel):
    query: str
    kb_id: int | None = None
    scene_code: str | None = None
    limit: int = 5


class ProposeIn(BaseModel):
    action_type: str
    payload: dict


class RejectIn(BaseModel):
    note: str = ""


class ChunkEditIn(BaseModel):
    content: str
    note: str = ""


class MoveDocIn(BaseModel):
    folder_id: int | None = None


class BatchIn(BaseModel):
    document_ids: list[int]


class BindIn(BaseModel):
    user_id: int
    role: str = "viewer"


class ChatIn(BaseModel):
    question: str
    kb_id: int | None = None
    session_id: int | None = None
    limit: int = 5


class AgentChatIn(BaseModel):
    message: str
    kb_id: int | None = None
    session_id: int | None = None


def _services(session, data_dir: Path):
    files = LocalFileStore(data_dir / "files")
    auth = AuthService(session)
    kb = KnowledgeService(session, files)
    agent = AgentCore(session, kb)
    retrieve = RetrieveService(session)
    pipeline = ParsePipeline(session, files)
    rag = RagService(session)
    return auth, kb, agent, retrieve, pipeline, rag


def _current_user(
    session,
    authorization: str | None,
    x_api_key: str | None,
) -> tuple[User, list[str] | None]:
    auth = AuthService(session)
    auth.seed_defaults()
    if x_api_key:
        user, scopes = auth.get_by_token(x_api_key)
        if user is None:
            raise HTTPException(401, "invalid api key")
        return user, scopes
    if authorization and authorization.lower().startswith("bearer "):
        username = authorization.split(" ", 1)[1].strip()
        try:
            return auth.login(username), None
        except ValueError as exc:
            raise HTTPException(401, str(exc)) from exc
    return auth.login("admin"), None


def _run_job_background(session_factory, data_dir: Path, job_id: int, actor: str) -> None:
    with session_factory() as session:
        pipeline = ParsePipeline(session, LocalFileStore(data_dir / "files"))
        pipeline.run_job(job_id, actor=actor)
        session.commit()


def mount_kb_routes(app, session_factory, data_dir: Path) -> None:
    @router.post("/api/auth/login")
    def login(body: LoginIn):
        with session_factory() as session:
            user = AuthService(session).login(body.username)
            session.commit()
            return {
                "id": user.id,
                "username": user.username,
                "display_name": user.display_name,
                "role": user.role,
            }

    @router.get("/api/auth/me")
    def me(
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            user, scopes = _current_user(session, authorization, x_api_key)
            auth = AuthService(session)
            eff = sorted(auth.effective_scopes(user, scopes))
            return {
                "id": user.id,
                "username": user.username,
                "display_name": user.display_name,
                "role": user.role,
                "scopes": eff,
            }

    @router.get("/api/auth/users")
    def users(
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            user, scopes = _current_user(session, authorization, x_api_key)
            auth, *_ = _services(session, data_dir)
            try:
                auth.require(user, "auth:admin", scopes)
            except PermissionError as exc:
                raise HTTPException(403, str(exc)) from exc
            return [
                {
                    "id": u.id,
                    "username": u.username,
                    "display_name": u.display_name,
                    "role": u.role,
                    "perms": sorted(ROLE_PERMS.get(u.role, set())),
                }
                for u in auth.list_users()
            ]

    @router.get("/api/auth/roles")
    def roles():
        return {k: sorted(v) for k, v in ROLE_PERMS.items()}

    @router.post("/api/auth/api-keys")
    def create_key(
        body: ApiKeyIn,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            user, scopes = _current_user(session, authorization, x_api_key)
            auth, *_ = _services(session, data_dir)
            try:
                auth.require(user, "auth:admin", scopes)
            except PermissionError:
                # 允许本人创建自己的 key
                pass
            key = auth.create_api_key(user.id, body.name, body.scopes)
            session.commit()
            return {
                "id": key.id,
                "name": key.name,
                "token": key.token,
                "scopes": key.scopes,
            }

    @router.get("/api/auth/api-keys")
    def list_keys(
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            user, scopes = _current_user(session, authorization, x_api_key)
            auth, *_ = _services(session, data_dir)
            keys = auth.list_api_keys(
                None if user.role == "admin" else user.id
            )
            return [
                {
                    "id": k.id,
                    "name": k.name,
                    "token_preview": (k.token[:8] + "…") if k.token else "",
                    "scopes": k.scopes,
                    "active": k.active,
                    "user_id": k.user_id,
                }
                for k in keys
            ]

    @router.post("/api/auth/api-keys/{key_id}/revoke")
    def revoke_key(
        key_id: int,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            user, _ = _current_user(session, authorization, x_api_key)
            auth, *_ = _services(session, data_dir)
            key = auth.revoke_api_key(key_id, user.username)
            session.commit()
            return {"id": key.id, "active": key.active}

    @router.get("/api/auth/bindings")
    def list_bindings(
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            user, scopes = _current_user(session, authorization, x_api_key)
            auth, *_ = _services(session, data_dir)
            try:
                auth.require(user, "auth:admin", scopes)
            except PermissionError as exc:
                raise HTTPException(403, str(exc)) from exc
            return [
                {
                    "id": b.id,
                    "user_id": b.user_id,
                    "resource_type": b.resource_type,
                    "resource_id": b.resource_id,
                    "role": b.role,
                }
                for b in auth.list_bindings()
            ]

    @router.post("/api/kb/{kb_id}/bindings")
    def bind_kb(
        kb_id: int,
        body: BindIn,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            user, scopes = _current_user(session, authorization, x_api_key)
            auth, *_ = _services(session, data_dir)
            try:
                auth.require(user, "kb:admin", scopes)
            except PermissionError as exc:
                raise HTTPException(403, str(exc)) from exc
            b = auth.bind_resource(body.user_id, "knowledge_base", str(kb_id), body.role)
            session.commit()
            return {"id": b.id, "kb_id": kb_id, "user_id": b.user_id, "role": b.role}

    @router.get("/api/audit/events")
    def audit_events(
        limit: int = 40,
        actor: str | None = None,
        action: str | None = None,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            user, scopes = _current_user(session, authorization, x_api_key)
            auth, *_ = _services(session, data_dir)
            try:
                auth.require(user, "audit:read", scopes)
            except PermissionError as exc:
                raise HTTPException(403, str(exc)) from exc
            events = auth.list_audit(limit, actor=actor, action=action)
            return [
                {
                    "id": e.id,
                    "actor": e.actor,
                    "action": e.action,
                    "detail": e.detail,
                    "created_at": str(e.created_at),
                }
                for e in events
            ]

    @router.get("/api/kb")
    def list_kb(
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            user, scopes = _current_user(session, authorization, x_api_key)
            auth, kb, *_ = _services(session, data_dir)
            try:
                auth.require(user, "kb:read", scopes)
            except PermissionError as exc:
                raise HTTPException(403, str(exc)) from exc
            visible = auth.list_visible_kb_ids(user)
            rows = kb.list_kbs()
            if visible is not None:
                rows = [x for x in rows if x.id in visible]
            out = []
            for x in rows:
                summary = kb.document_summary(x.id)
                out.append(
                    {
                        "id": x.id,
                        "code": x.code,
                        "name": x.name,
                        "kb_type": x.kb_type,
                        "scene_id": x.scene_id,
                        "description": x.description,
                        "doc_summary": summary,
                    }
                )
            return out

    @router.post("/api/kb")
    def create_kb(
        body: KbIn,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            user, scopes = _current_user(session, authorization, x_api_key)
            auth, kb, *_ = _services(session, data_dir)
            try:
                auth.require(user, "kb:admin", scopes)
            except PermissionError as exc:
                raise HTTPException(403, str(exc)) from exc
            row = kb.create_kb(
                body.code,
                body.name,
                scene_id=body.scene_id,
                description=body.description,
                kb_type=body.kb_type,
                created_by=user.username,
            )
            auth.bind_resource(user.id, "knowledge_base", str(row.id), "owner")
            session.commit()
            return {"id": row.id, "code": row.code, "name": row.name, "kb_type": row.kb_type}

    @router.get("/api/kb/{kb_id}")
    def get_kb(kb_id: int):
        with session_factory() as session:
            _, kb, *_ = _services(session, data_dir)
            x = kb.get_kb(kb_id)
            return {
                "id": x.id,
                "code": x.code,
                "name": x.name,
                "kb_type": x.kb_type,
                "description": x.description,
                "scene_id": x.scene_id,
                "doc_summary": kb.document_summary(kb_id),
            }

    @router.post("/api/kb/{kb_id}/folders")
    def add_folder(kb_id: int, body: FolderIn):
        with session_factory() as session:
            _, kb, *_ = _services(session, data_dir)
            folder = kb.add_folder(kb_id, body.name, body.parent_id)
            session.commit()
            return {"id": folder.id, "name": folder.name, "path": folder.path, "parent_id": folder.parent_id}

    @router.get("/api/kb/{kb_id}/folders")
    def list_folders(kb_id: int):
        with session_factory() as session:
            _, kb, *_ = _services(session, data_dir)
            return [
                {"id": f.id, "name": f.name, "path": f.path, "parent_id": f.parent_id}
                for f in kb.list_folders(kb_id)
            ]

    @router.get("/api/kb/{kb_id}/documents")
    def list_docs(
        kb_id: int,
        folder_id: int | None = None,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            user, scopes = _current_user(session, authorization, x_api_key)
            auth, kb, *_ = _services(session, data_dir)
            try:
                auth.require(user, "kb:read", scopes)
            except PermissionError as exc:
                raise HTTPException(403, str(exc)) from exc
            docs = kb.list_documents(kb_id)
            if folder_id is not None:
                docs = [d for d in docs if d.folder_id == folder_id]
            return [
                {
                    "id": d.id,
                    "title": d.title,
                    "filename": d.filename,
                    "status": d.status,
                    "mime": d.mime,
                    "folder_id": d.folder_id,
                    "error_message": d.error_message,
                    "retry_count": d.retry_count,
                    "tags": d.tags,
                    "created_at": str(d.created_at),
                }
                for d in docs
            ]

    @router.get("/api/kb/documents/{doc_id}")
    def get_doc(doc_id: int):
        with session_factory() as session:
            _, kb, *_ = _services(session, data_dir)
            d = kb.get_document(doc_id)
            job = kb.latest_job(doc_id)
            return {
                "id": d.id,
                "kb_id": d.kb_id,
                "title": d.title,
                "filename": d.filename,
                "status": d.status,
                "mime": d.mime,
                "folder_id": d.folder_id,
                "error_message": d.error_message,
                "retry_count": d.retry_count,
                "tags": d.tags,
                "job": None
                if job is None
                else {
                    "id": job.id,
                    "status": job.status,
                    "stage": getattr(job, "stage", ""),
                    "progress": job.progress,
                    "message": job.message,
                },
            }

    @router.post("/api/kb/{kb_id}/documents")
    def import_doc(
        kb_id: int,
        body: ImportIn,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        path = Path(body.path)
        if not path.exists():
            raise HTTPException(404, f"file not found: {body.path}")
        with session_factory() as session:
            user, scopes = _current_user(session, authorization, x_api_key)
            auth, kb, *_ = _services(session, data_dir)
            try:
                auth.require(user, "kb:upload", scopes)
            except PermissionError as exc:
                raise HTTPException(403, str(exc)) from exc
            doc = kb.import_document(
                kb_id,
                path,
                title=body.title,
                folder_id=body.folder_id,
                tags=body.tags,
                actor=user.username,
            )
            session.commit()
            return {"id": doc.id, "status": doc.status, "filename": doc.filename}

    @router.post("/api/kb/{kb_id}/documents/upload")
    async def upload_doc(
        kb_id: int,
        file: UploadFile = File(...),
        folder_id: int | None = None,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        data = await file.read()
        with session_factory() as session:
            user, scopes = _current_user(session, authorization, x_api_key)
            auth, kb, *_ = _services(session, data_dir)
            try:
                auth.require(user, "kb:upload", scopes)
            except PermissionError as exc:
                raise HTTPException(403, str(exc)) from exc
            doc = kb.import_bytes(
                kb_id,
                file.filename or "upload.bin",
                data,
                folder_id=folder_id,
                actor=user.username,
            )
            session.commit()
            return {"id": doc.id, "status": doc.status, "filename": doc.filename}

    @router.post("/api/kb/documents/{doc_id}/move")
    def move_doc(
        doc_id: int,
        body: MoveDocIn,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            user, scopes = _current_user(session, authorization, x_api_key)
            auth, kb, *_ = _services(session, data_dir)
            try:
                auth.require(user, "kb:write", scopes)
            except PermissionError as exc:
                raise HTTPException(403, str(exc)) from exc
            doc = kb.move_document(doc_id, body.folder_id, user.username)
            session.commit()
            return {"id": doc.id, "folder_id": doc.folder_id}

    @router.post("/api/kb/{kb_id}/documents/batch-reprocess")
    def batch_reprocess(
        kb_id: int,
        body: BatchIn,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            user, scopes = _current_user(session, authorization, x_api_key)
            auth, kb, *_ = _services(session, data_dir)
            try:
                auth.require(user, "agent:confirm", scopes)
            except PermissionError as exc:
                raise HTTPException(403, str(exc)) from exc
            jobs = kb.batch_reprocess(body.document_ids, actor=user.username)
            session.commit()
            return [{"job_id": j.id, "document_id": j.document_id, "status": j.status} for j in jobs]

    @router.post("/api/kb/{kb_id}/documents/{doc_id}/process")
    def process_doc(
        kb_id: int,
        doc_id: int,
        background_tasks: BackgroundTasks,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
        confirm: bool = False,
        async_run: bool = False,
    ):
        with session_factory() as session:
            user, scopes = _current_user(session, authorization, x_api_key)
            auth, kb, agent, _, pipeline, _ = _services(session, data_dir)
            try:
                auth.require(user, "agent:propose", scopes)
            except PermissionError as exc:
                raise HTTPException(403, str(exc)) from exc
            if confirm:
                try:
                    auth.require(user, "agent:confirm", scopes)
                except PermissionError as exc:
                    raise HTTPException(403, str(exc)) from exc
                if async_run:
                    job = pipeline.enqueue(doc_id, actor=user.username)
                    session.commit()
                    background_tasks.add_task(
                        _run_job_background, session_factory, data_dir, job.id, user.username
                    )
                    return {
                        "mode": "async",
                        "job_id": job.id,
                        "status": job.status,
                        "hint": "GET /api/ingest/jobs/{id}",
                    }
                action = agent.propose_action(
                    "parse_index", {"document_id": doc_id}, proposed_by=user.username
                )
                action = agent.confirm_action(action.id, confirmed_by=user.username)
                session.commit()
                return {"mode": "confirmed", "action_id": action.id, "result": action.result}
            action = agent.propose_action(
                "parse_index", {"document_id": doc_id}, proposed_by=user.username
            )
            session.commit()
            return {
                "mode": "pending_confirm",
                "action_id": action.id,
                "hint": "POST /api/agent/actions/{id}/confirm",
            }

    @router.get("/api/ingest/jobs")
    def list_jobs(kb_id: int | None = None, limit: int = 40):
        with session_factory() as session:
            *_, pipeline, _ = _services(session, data_dir)
            # unpack carefully
            auth, kb, agent, retrieve, pipeline, rag = _services(session, data_dir)
            return [
                {
                    "id": j.id,
                    "kb_id": j.kb_id,
                    "document_id": j.document_id,
                    "status": j.status,
                    "stage": getattr(j, "stage", ""),
                    "progress": j.progress,
                    "message": j.message,
                    "created_at": str(j.created_at),
                    "finished_at": str(j.finished_at) if j.finished_at else None,
                }
                for j in pipeline.list_jobs(kb_id=kb_id, limit=limit)
            ]

    @router.get("/api/ingest/jobs/{job_id}")
    def get_job(job_id: int):
        with session_factory() as session:
            auth, kb, agent, retrieve, pipeline, rag = _services(session, data_dir)
            j = pipeline.get_job(job_id)
            return {
                "id": j.id,
                "kb_id": j.kb_id,
                "document_id": j.document_id,
                "status": j.status,
                "stage": getattr(j, "stage", ""),
                "progress": j.progress,
                "message": j.message,
            }

    @router.post("/api/ingest/jobs/{job_id}/run")
    def run_job(
        job_id: int,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            user, scopes = _current_user(session, authorization, x_api_key)
            auth, kb, agent, retrieve, pipeline, rag = _services(session, data_dir)
            try:
                auth.require(user, "agent:confirm", scopes)
            except PermissionError as exc:
                raise HTTPException(403, str(exc)) from exc
            j = pipeline.run_job(job_id, actor=user.username)
            session.commit()
            return {"id": j.id, "status": j.status, "stage": j.stage, "progress": j.progress, "message": j.message}

    @router.get("/api/kb/{kb_id}/chunks")
    def list_chunks(kb_id: int, document_id: int | None = None):
        with session_factory() as session:
            _, kb, *_ = _services(session, data_dir)
            chunks = kb.list_chunks(kb_id, document_id)
            return [
                {
                    "id": c.id,
                    "document_id": c.document_id,
                    "ordinal": c.ordinal,
                    "version": c.version,
                    "content": c.content[:240],
                    "offsets": [c.start_offset, c.end_offset],
                }
                for c in chunks
            ]

    @router.get("/api/kb/chunks/{chunk_id}")
    def get_chunk(chunk_id: int):
        with session_factory() as session:
            _, kb, *_ = _services(session, data_dir)
            c = kb.get_chunk(chunk_id)
            versions = kb.list_chunk_versions(chunk_id)
            return {
                "id": c.id,
                "document_id": c.document_id,
                "kb_id": c.kb_id,
                "version": c.version,
                "content": c.content,
                "offsets": [c.start_offset, c.end_offset],
                "versions": [
                    {
                        "version": v.version,
                        "editor": v.editor,
                        "note": v.note,
                        "created_at": str(v.created_at),
                    }
                    for v in versions
                ],
            }

    @router.get("/api/kb/chunks/{chunk_id}/diff")
    def chunk_diff(chunk_id: int, from_version: int, to_version: int):
        with session_factory() as session:
            _, kb, *_ = _services(session, data_dir)
            return {"diff": kb.chunk_diff(chunk_id, from_version, to_version)}

    @router.post("/api/kb/chunks/{chunk_id}/edit")
    def propose_chunk_edit(
        chunk_id: int,
        body: ChunkEditIn,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
        confirm: bool = False,
    ):
        with session_factory() as session:
            user, scopes = _current_user(session, authorization, x_api_key)
            auth, kb, agent, *_ = _services(session, data_dir)
            try:
                auth.require(user, "agent:propose", scopes)
            except PermissionError as exc:
                raise HTTPException(403, str(exc)) from exc
            payload = {"chunk_id": chunk_id, "new_content": body.content, "note": body.note}
            action = agent.propose_action("propose_chunk_edit", payload, user.username)
            if confirm:
                try:
                    auth.require(user, "agent:confirm", scopes)
                except PermissionError as exc:
                    raise HTTPException(403, str(exc)) from exc
                action = agent.confirm_action(action.id, user.username)
            session.commit()
            return {"action_id": action.id, "status": action.status, "result": action.result}

    @router.post("/api/kb/chunks/{chunk_id}/rollback")
    def rollback_chunk(
        chunk_id: int,
        to_version: int,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
        confirm: bool = False,
    ):
        with session_factory() as session:
            user, scopes = _current_user(session, authorization, x_api_key)
            auth, _, agent, *_ = _services(session, data_dir)
            try:
                auth.require(user, "agent:propose", scopes)
            except PermissionError as exc:
                raise HTTPException(403, str(exc)) from exc
            action = agent.propose_action(
                "chunk_rollback",
                {"chunk_id": chunk_id, "to_version": to_version},
                user.username,
            )
            if confirm:
                try:
                    auth.require(user, "agent:confirm", scopes)
                except PermissionError as exc:
                    raise HTTPException(403, str(exc)) from exc
                action = agent.confirm_action(action.id, user.username)
            session.commit()
            return {"action_id": action.id, "status": action.status, "result": action.result}

    @router.post("/api/retrieve/search")
    def search(
        body: SearchIn,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            user, scopes = _current_user(session, authorization, x_api_key)
            auth, _, _, retrieve, *_ = _services(session, data_dir)
            try:
                auth.require(user, "kb:read", scopes)
            except PermissionError as exc:
                raise HTTPException(403, str(exc)) from exc
            return {
                "hits": retrieve.search(
                    body.query, kb_id=body.kb_id, scene_code=body.scene_code, limit=body.limit
                )
            }

    @router.post("/api/rag/ask")
    def rag_ask(
        body: ChatIn,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            user, scopes = _current_user(session, authorization, x_api_key)
            auth, _, _, _, _, rag = _services(session, data_dir)
            try:
                auth.require(user, "kb:read", scopes)
            except PermissionError as exc:
                raise HTTPException(403, str(exc)) from exc
            result = rag.answer(
                body.question,
                kb_id=body.kb_id,
                limit=body.limit,
                session_id=body.session_id,
                actor=user.username,
            )
            session.commit()
            return result

    @router.get("/api/rag/sessions")
    def rag_sessions():
        with session_factory() as session:
            *_, rag = _services(session, data_dir)
            return [
                {
                    "id": s.id,
                    "kb_id": s.kb_id,
                    "title": s.title,
                    "mode": s.mode,
                    "created_by": s.created_by,
                    "created_at": str(s.created_at),
                }
                for s in rag.list_sessions()
            ]

    @router.get("/api/rag/sessions/{session_id}/messages")
    def rag_messages(session_id: int):
        with session_factory() as session:
            *_, rag = _services(session, data_dir)
            return [
                {
                    "id": m.id,
                    "role": m.role,
                    "content": m.content,
                    "citations": m.citations,
                    "tool_calls": m.tool_calls,
                    "created_at": str(m.created_at),
                }
                for m in rag.list_messages(session_id)
            ]

    @router.post("/api/agent/chat")
    def agent_chat(
        body: AgentChatIn,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            user, scopes = _current_user(session, authorization, x_api_key)
            auth, _, agent, *_ = _services(session, data_dir)
            try:
                auth.require(user, "agent:propose", scopes)
            except PermissionError as exc:
                raise HTTPException(403, str(exc)) from exc
            result = agent.chat_turn(
                body.message,
                kb_id=body.kb_id,
                session_id=body.session_id,
                actor=user.username,
            )
            session.commit()
            return result

    @router.post("/api/agent/actions")
    def propose(
        body: ProposeIn,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            user, scopes = _current_user(session, authorization, x_api_key)
            auth, _, agent, *_ = _services(session, data_dir)
            try:
                auth.require(user, "agent:propose", scopes)
            except PermissionError as exc:
                raise HTTPException(403, str(exc)) from exc
            action = agent.propose_action(body.action_type, body.payload, user.username)
            session.commit()
            return {"id": action.id, "status": action.status}

    @router.post("/api/agent/actions/{action_id}/confirm")
    def confirm(
        action_id: int,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            user, scopes = _current_user(session, authorization, x_api_key)
            auth, _, agent, *_ = _services(session, data_dir)
            try:
                auth.require(user, "agent:confirm", scopes)
            except PermissionError as exc:
                raise HTTPException(403, str(exc)) from exc
            action = agent.confirm_action(action_id, user.username)
            session.commit()
            return {"id": action.id, "status": action.status, "result": action.result}

    @router.get("/api/agent/tools")
    def tools():
        with session_factory() as session:
            _, _, agent, *_ = _services(session, data_dir)
            return {"tools": agent.list_tools()}

    @router.get("/api/agent/actions")
    def list_actions(
        status: str | None = "pending",
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            user, scopes = _current_user(session, authorization, x_api_key)
            auth, _, agent, *_ = _services(session, data_dir)
            try:
                auth.require(user, "agent:propose", scopes)
            except PermissionError as exc:
                raise HTTPException(403, str(exc)) from exc
            return [
                {
                    "id": a.id,
                    "action_type": a.action_type,
                    "payload": a.payload,
                    "status": a.status,
                    "proposed_by": a.proposed_by,
                    "confirmed_by": a.confirmed_by,
                    "result": a.result,
                    "created_at": str(a.created_at),
                }
                for a in agent.list_actions(status=status)
            ]

    @router.post("/api/agent/actions/{action_id}/reject")
    def reject(
        action_id: int,
        note: str = "",
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            user, scopes = _current_user(session, authorization, x_api_key)
            auth, _, agent, *_ = _services(session, data_dir)
            try:
                auth.require(user, "agent:confirm", scopes)
            except PermissionError as exc:
                raise HTTPException(403, str(exc)) from exc
            action = agent.reject_action(action_id, user.username, note)
            session.commit()
            return {"id": action.id, "status": action.status}

    @router.get("/api/ingest/parsers")
    def list_parsers():
        from ingest.registry import ParserEngineRegistry

        reg = ParserEngineRegistry()
        return {"supported": reg.supported()}

    @router.get("/api/workspaces")
    def workspaces():
        with session_factory() as session:
            from common.models import OrgScene

            AuthService(session).seed_defaults()
            scenes = session.query(OrgScene).order_by(OrgScene.id).all()
            return [
                {
                    "id": s.id,
                    "code": s.code,
                    "name": s.name,
                    "framework_mounted": s.framework_mounted,
                }
                for s in scenes
            ]

    app.include_router(router)
