import asyncio
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field

from apps.api.deps import get_current_principal, get_request_id, resolve_workspace_id
from apps.api.schemas import ApiEnvelope, ResponseMeta
from apps.workers.tasks import enqueue_document_ingestion
from backend.core.exceptions import NotFoundError, ValidationError
from backend.database.models import Document, DocumentVersion, Episode
from backend.database.session import tenant_session
from backend.modules.explorer.service import explore, history
from backend.modules.ingestion.service import create_document_from_bytes
from backend.modules.security.service import (
    AuthPrincipal,
    authorize_project_in_session,
    authorize_workspace,
    record_audit_log,
)
from backend.modules.snapshots.service import invalidate_snapshot
from backend.modules.tasks import service as tasks
from backend.providers.storage.service import get_storage_provider

router = APIRouter(prefix="/v1", tags=["explore", "tasks"])


class CreateTaskRequest(BaseModel):
    project_id: UUID
    title: str = Field(min_length=1, max_length=300)
    goal: str = Field(default="", max_length=16000)
    scope: str = Field(default="", max_length=16000)
    refs: dict[str, list[str]] = Field(default_factory=dict)
    steps: list[str] = Field(default_factory=list, max_length=200)


class UpdateTaskRequest(BaseModel):
    note: str | None = Field(default=None, max_length=16000)
    kind: str = "progress"
    step_updates: list[dict[str, Any]] = Field(default_factory=list, max_length=200)
    add_steps: list[str] = Field(default_factory=list, max_length=200)
    resolve_blockers: list[str] = Field(default_factory=list)
    status: str | None = None
    title: str | None = Field(default=None, max_length=300)
    goal: str | None = Field(default=None, max_length=16000)
    scope: str | None = Field(default=None, max_length=16000)
    refs: dict[str, list[str]] = Field(default_factory=dict)


class EditContentRequest(BaseModel):
    content: str = Field(min_length=1, max_length=2_000_000)


class EditSessionRequest(BaseModel):
    summary: str | None = Field(default=None, max_length=8000)
    unfinished_tasks: list[str] | None = None


def _envelope(data: Any, request_id: str) -> ApiEnvelope[Any]:
    return ApiEnvelope(data=data, meta=ResponseMeta(request_id=request_id))


@router.get("/explore", response_model=ApiEnvelope[Any])
async def explore_route(
    project_id: UUID,
    q: str = Query(default="", max_length=500),
    types: list[str] | None = Query(default=None),
    include_history: bool = False,
    sort: str = "relevance",
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
):
    await authorize_workspace(principal, workspace_id, required_scope="read")
    async with tenant_session(workspace_id) as session:
        data = await explore(
            session, workspace_id=workspace_id, project_id=project_id, principal=principal, query=q,
            types=types, include_history=include_history, sort=sort, limit=limit, offset=offset,
        )
    return _envelope(data, request_id)


@router.get("/explore/{kind}/{item_id}/history", response_model=ApiEnvelope[Any])
async def history_route(
    kind: str,
    item_id: UUID,
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
):
    await authorize_workspace(principal, workspace_id, required_scope="read")
    async with tenant_session(workspace_id) as session:
        data = await history(
            session, workspace_id=workspace_id, principal=principal, kind=kind, item_id=item_id
        )
    return _envelope(data, request_id)


@router.get("/documents/{document_id}/source", response_model=ApiEnvelope[Any])
async def document_source(
    document_id: UUID,
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
):
    await authorize_workspace(principal, workspace_id, required_scope="read")
    async with tenant_session(workspace_id) as session:
        doc = await session.get(Document, document_id)
        if doc is None or doc.deleted_at is not None:
            raise NotFoundError("Document not found")
        await authorize_project_in_session(
            session, principal, workspace_id, doc.project_id, required_scope="read"
        )
        if doc.filename.lower().endswith((".pdf", ".docx")):
            raise ValidationError("PDF and Word files cannot be edited as text; upload a new file")
        version = await session.get(DocumentVersion, doc.current_version_id)
        if version is None:
            raise ValidationError("This document is still being indexed")
        key = version.storage_key
    content = await asyncio.to_thread(get_storage_provider().get_bytes, key)
    return _envelope({"content": content.decode("utf-8", errors="replace")}, request_id)


@router.put("/documents/{document_id}/content", response_model=ApiEnvelope[Any], status_code=202)
async def edit_document(
    document_id: UUID,
    payload: EditContentRequest,
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
):
    """Save an edited text document as a new version; old statements are retired on indexing."""
    await authorize_workspace(principal, workspace_id, min_role="member", required_scope="write")
    async with tenant_session(workspace_id) as session:
        doc = await session.get(Document, document_id)
        if doc is None or doc.deleted_at is not None:
            raise NotFoundError("Document not found")
        if doc.filename.lower().endswith((".pdf", ".docx")):
            raise ValidationError("PDF and Word files cannot be edited as text; upload a new file")
        _, version, job, unchanged = await create_document_from_bytes(
            session, workspace_id=workspace_id, project_id=doc.project_id, principal=principal,
            filename=doc.filename, content=payload.content.encode(), mime_type=doc.mime_type,
            document_id=doc.id,
        )
        out = {"document_id": str(doc.id), "version": version.version_number, "unchanged": unchanged}
    if not unchanged:
        enqueue_document_ingestion(workspace_id, version.id, job.id)
    return _envelope(out, request_id)


@router.patch("/memory/sessions/{episode_id}", response_model=ApiEnvelope[Any])
async def edit_session(
    episode_id: UUID,
    payload: EditSessionRequest,
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
):
    await authorize_workspace(principal, workspace_id, min_role="member", required_scope="write")
    async with tenant_session(workspace_id) as session:
        episode = await session.get(Episode, episode_id)
        if episode is None:
            raise NotFoundError("Session not found")
        await authorize_project_in_session(
            session, principal, workspace_id, episode.project_id, required_scope="write"
        )
        if payload.summary is not None:
            episode.summary = payload.summary
        if payload.unfinished_tasks is not None:
            episode.unfinished_tasks = payload.unfinished_tasks
        await record_audit_log(
            session, principal=principal, action="memory.edit_session", resource_type="episode",
            resource_id=str(episode.id), workspace_id=workspace_id, project_id=episode.project_id,
        )
        await invalidate_snapshot(session, episode.project_id)
    return _envelope({"id": str(episode_id)}, request_id)


@router.get("/tasks", response_model=ApiEnvelope[Any])
async def list_tasks_route(
    project_id: UUID,
    status_filter: str | None = Query(default=None, alias="status"),
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
):
    await authorize_workspace(principal, workspace_id, required_scope="read")
    async with tenant_session(workspace_id) as session:
        data = await tasks.list_tasks(
            session, workspace_id=workspace_id, project_id=project_id, principal=principal,
            status=status_filter,
        )
    return _envelope(data, request_id)


@router.post("/tasks", response_model=ApiEnvelope[Any], status_code=status.HTTP_201_CREATED)
async def create_task_route(
    payload: CreateTaskRequest,
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
):
    await authorize_workspace(principal, workspace_id, min_role="member", required_scope="write")
    async with tenant_session(workspace_id) as session:
        data = await tasks.create_task(
            session, workspace_id=workspace_id, principal=principal, **payload.model_dump()
        )
    return _envelope(data, request_id)


@router.get("/tasks/{task_id}", response_model=ApiEnvelope[Any])
async def resume_task_route(
    task_id: UUID,
    max_tokens: int = Query(default=3000, ge=500, le=32000),
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
):
    await authorize_workspace(principal, workspace_id, required_scope="read")
    async with tenant_session(workspace_id) as session:
        data = await tasks.resume_task(
            session, workspace_id=workspace_id, principal=principal, task_id=task_id,
            max_tokens=max_tokens,
        )
    return _envelope(data, request_id)


@router.patch("/tasks/{task_id}", response_model=ApiEnvelope[Any])
async def update_task_route(
    task_id: UUID,
    payload: UpdateTaskRequest,
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
):
    await authorize_workspace(principal, workspace_id, min_role="member", required_scope="write")
    async with tenant_session(workspace_id) as session:
        data = await tasks.update_task(
            session, workspace_id=workspace_id, principal=principal, task_id=task_id,
            **payload.model_dump(),
        )
    return _envelope(data, request_id)
