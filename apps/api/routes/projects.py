from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, status

from apps.api.deps import get_current_principal, get_request_id, resolve_workspace_id
from apps.api.schemas import (
    ApiEnvelope,
    CreateProjectRequest,
    ProjectOut,
    ResponseMeta,
    UpdateProjectRequest,
)
from backend.database.session import tenant_session
from backend.modules.projects.service import (
    create_project,
    get_project,
    list_projects,
    soft_delete_project,
    update_project,
)
from backend.modules.security.service import AuthPrincipal, authorize_workspace

router = APIRouter(prefix="/v1/projects", tags=["projects"])


@router.get("", response_model=ApiEnvelope[list[ProjectOut]])
async def get_projects_route(
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[list[ProjectOut]]:
    await authorize_workspace(principal, workspace_id, min_role="viewer", required_scope="read")
    async with tenant_session(workspace_id) as session:
        projects = await list_projects(session, workspace_id, principal=principal)
        items = [ProjectOut.model_validate(p) for p in projects]
    return ApiEnvelope(data=items, meta=ResponseMeta(request_id=request_id, total=len(items)))


@router.post("", response_model=ApiEnvelope[ProjectOut], status_code=status.HTTP_201_CREATED)
async def post_project_route(
    payload: CreateProjectRequest,
    principal: AuthPrincipal = Depends(get_current_principal),
    x_workspace_id: UUID | None = Header(default=None, alias="X-Workspace-Id"),
    query_workspace_id: UUID | None = Query(default=None, alias="workspace_id"),
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[ProjectOut]:
    ws_id = payload.workspace_id or query_workspace_id or x_workspace_id
    if ws_id is None:
        ws_id = await resolve_workspace_id(
            principal=principal,
            x_workspace_id=x_workspace_id,
            workspace_id=query_workspace_id,
        )
    await authorize_workspace(principal, ws_id, min_role="member", required_scope="write")
    async with tenant_session(ws_id) as session:
        project = await create_project(
            session,
            workspace_id=ws_id,
            principal=principal,
            name=payload.name,
            description=payload.description,
            settings=payload.settings,
        )
        out = ProjectOut.model_validate(project)
    return ApiEnvelope(data=out, meta=ResponseMeta(request_id=request_id))


@router.get("/{project_id}", response_model=ApiEnvelope[ProjectOut])
async def get_project_route(
    project_id: UUID,
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[ProjectOut]:
    await authorize_workspace(principal, workspace_id, min_role="viewer", required_scope="read")
    async with tenant_session(workspace_id) as session:
        project = await get_project(
            session,
            workspace_id=workspace_id,
            project_id=project_id,
            principal=principal,
        )
        out = ProjectOut.model_validate(project)
    return ApiEnvelope(data=out, meta=ResponseMeta(request_id=request_id))


@router.patch("/{project_id}", response_model=ApiEnvelope[ProjectOut])
async def patch_project_route(
    project_id: UUID,
    payload: UpdateProjectRequest,
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[ProjectOut]:
    await authorize_workspace(principal, workspace_id, min_role="member", required_scope="write")
    async with tenant_session(workspace_id) as session:
        project = await update_project(
            session,
            workspace_id=workspace_id,
            project_id=project_id,
            principal=principal,
            name=payload.name,
            description=payload.description,
            settings=payload.settings,
        )
        out = ProjectOut.model_validate(project)
    return ApiEnvelope(data=out, meta=ResponseMeta(request_id=request_id))


@router.delete("/{project_id}", response_model=ApiEnvelope[ProjectOut])
async def delete_project_route(
    project_id: UUID,
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[ProjectOut]:
    await authorize_workspace(principal, workspace_id, min_role="admin", required_scope="admin")
    async with tenant_session(workspace_id) as session:
        project = await soft_delete_project(
            session,
            workspace_id=workspace_id,
            project_id=project_id,
            principal=principal,
        )
        out = ProjectOut.model_validate(project)
    return ApiEnvelope(data=out, meta=ResponseMeta(request_id=request_id))
