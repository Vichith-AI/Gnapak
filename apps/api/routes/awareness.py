"""Preflight and catch-up for the console and SDKs."""

from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from apps.api.deps import get_current_principal, get_request_id, resolve_workspace_id
from apps.api.schemas import ApiEnvelope, ResponseMeta
from backend.database.session import tenant_session
from backend.modules.awareness import service as awareness
from backend.modules.security.service import AuthPrincipal, authorize_workspace

router = APIRouter(prefix="/v1/projects", tags=["awareness"])


class PreflightRequest(BaseModel):
    plan: str = Field(min_length=8, max_length=4000)
    files: list[str] = Field(default_factory=list, max_length=50)


@router.post("/{project_id}/preflight")
async def preflight(
    project_id: UUID,
    payload: PreflightRequest,
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[dict]:
    await authorize_workspace(principal, workspace_id, min_role="viewer", required_scope="read")
    async with tenant_session(workspace_id) as session:
        data = await awareness.check_before(
            session, workspace_id=workspace_id, project_id=project_id, principal=principal,
            plan=payload.plan, files=payload.files, request_id=request_id,
        )
    return ApiEnvelope(data=data, meta=ResponseMeta(request_id=request_id))


@router.get("/{project_id}/changes")
async def changes(
    project_id: UUID,
    since: str | None = None,
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[dict]:
    await authorize_workspace(principal, workspace_id, min_role="viewer", required_scope="read")
    async with tenant_session(workspace_id) as session:
        data = await awareness.whats_new(
            session, workspace_id=workspace_id, project_id=project_id, principal=principal,
            since=since, max_tokens=12000,
        )
    return ApiEnvelope(data=data, meta=ResponseMeta(request_id=request_id))
