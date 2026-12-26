from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from apps.api.deps import get_current_principal, get_request_id, resolve_workspace_id
from apps.api.schemas import ApiEnvelope, ResponseMeta
from backend.database.session import tenant_session
from backend.modules.briefing.service import project_brief
from backend.modules.library.service import list_records, read_record, review_queue
from backend.modules.memory.service import review_many
from backend.modules.security.service import AuthPrincipal, authorize_workspace

router = APIRouter(prefix="/v1", tags=["library"])


class ReviewRequest(BaseModel):
    ids: list[UUID] = Field(min_length=1, max_length=200)
    operation: str = Field(pattern="^(approve|reject)$")
    reason: str = Field(default="", max_length=2000)


@router.get("/projects/{project_id}/brief", response_model=ApiEnvelope[dict[str, Any]])
async def brief_route(
    project_id: UUID,
    max_tokens: int = Query(default=3000, ge=600, le=16000),
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
):
    """The same page a new agent reads first."""
    await authorize_workspace(principal, workspace_id, required_scope="read")
    async with tenant_session(workspace_id) as session:
        data = await project_brief(
            session, workspace_id=workspace_id, project_id=project_id, principal=principal, max_tokens=max_tokens
        )
    return ApiEnvelope(data=data, meta=ResponseMeta(request_id=request_id))


@router.get("/records", response_model=ApiEnvelope[dict[str, Any]])
async def records_route(
    project_id: UUID,
    q: str = Query(default="", max_length=500),
    kind: str | None = None,
    status: str = "live",
    sort: str = "newest",
    limit: int = Query(default=30, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
):
    await authorize_workspace(principal, workspace_id, required_scope="read")
    async with tenant_session(workspace_id) as session:
        data = await list_records(
            session, workspace_id=workspace_id, project_id=project_id, principal=principal, query=q, kind=kind,
            status=status, sort=sort, limit=limit, offset=offset,
        )
    return ApiEnvelope(data=data, meta=ResponseMeta(request_id=request_id, total=data["total"]))


@router.get("/records/{ref}", response_model=ApiEnvelope[dict[str, Any]])
async def record_route(
    ref: str,
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
):
    await authorize_workspace(principal, workspace_id, required_scope="read")
    async with tenant_session(workspace_id) as session:
        data = await read_record(session, workspace_id=workspace_id, principal=principal, ref=ref)
    return ApiEnvelope(data=data, meta=ResponseMeta(request_id=request_id))


@router.get("/review", response_model=ApiEnvelope[dict[str, Any]])
async def review_queue_route(
    project_id: UUID,
    kind: str | None = None,
    author: str | None = Query(default=None, max_length=120),
    flagged: bool | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
):
    await authorize_workspace(principal, workspace_id, required_scope="read")
    async with tenant_session(workspace_id) as session:
        data = await review_queue(
            session, workspace_id=workspace_id, project_id=project_id, principal=principal, kind=kind,
            author=author, flagged=flagged, limit=limit, offset=offset,
        )
    return ApiEnvelope(data=data, meta=ResponseMeta(request_id=request_id, total=data["total"]))


@router.post("/review", response_model=ApiEnvelope[dict[str, Any]])
async def review_route(
    payload: ReviewRequest,
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
):
    """Approve or reject up to 200 records at once. People and admin keys only."""
    await authorize_workspace(principal, workspace_id, min_role="member", required_scope="write")
    async with tenant_session(workspace_id) as session:
        data = await review_many(
            session, workspace_id=workspace_id, principal=principal, ids=payload.ids,
            operation=payload.operation, reason=payload.reason,
        )
    return ApiEnvelope(data=data, meta=ResponseMeta(request_id=request_id))
