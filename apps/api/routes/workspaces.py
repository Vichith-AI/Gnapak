from uuid import UUID

from fastapi import APIRouter, Depends, status

from apps.api.deps import get_current_principal, get_request_id
from apps.api.schemas import (
    AddMemberRequest,
    ApiEnvelope,
    ApiKeyCreatedOut,
    ApiKeyOut,
    CreateApiKeyRequest,
    CreateWorkspaceRequest,
    MemberOut,
    ResponseMeta,
    UpdateMemberRoleRequest,
    UpdateWorkspaceRequest,
    WorkspaceOut,
)
from backend.database.session import tenant_session
from backend.modules.security.service import (
    AuthPrincipal,
    authorize_workspace,
    create_workspace_api_key,
    list_workspace_api_keys,
    revoke_workspace_api_key,
)
from backend.modules.workspaces.service import (
    add_workspace_member,
    create_workspace,
    list_user_workspaces,
    list_workspace_members,
    update_workspace,
    update_workspace_member_role,
)

router = APIRouter(prefix="/v1/workspaces", tags=["workspaces"])


@router.get("", response_model=ApiEnvelope[list[WorkspaceOut]])
async def get_workspaces(
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[list[WorkspaceOut]]:
    rows = await list_user_workspaces(principal)
    items = [
        WorkspaceOut(
            id=ws.id,
            organization_id=ws.organization_id,
            name=ws.name,
            slug=ws.slug,
            settings=ws.settings,
            role=role,
            created_at=ws.created_at,
        )
        for ws, role in rows
    ]
    return ApiEnvelope(data=items, meta=ResponseMeta(request_id=request_id, total=len(items)))


@router.post("", response_model=ApiEnvelope[WorkspaceOut], status_code=status.HTTP_201_CREATED)
async def post_workspace(
    payload: CreateWorkspaceRequest,
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[WorkspaceOut]:
    ws, role = await create_workspace(
        principal,
        name=payload.name,
        settings=payload.settings,
    )
    return ApiEnvelope(
        data=WorkspaceOut(
            id=ws.id,
            organization_id=ws.organization_id,
            name=ws.name,
            slug=ws.slug,
            settings=ws.settings,
            role=role,
            created_at=ws.created_at,
        ),
        meta=ResponseMeta(request_id=request_id),
    )


@router.patch("/{workspace_id}", response_model=ApiEnvelope[WorkspaceOut])
async def patch_workspace(
    workspace_id: UUID,
    payload: UpdateWorkspaceRequest,
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[WorkspaceOut]:
    ws = await update_workspace(
        principal,
        workspace_id,
        name=payload.name,
        settings=payload.settings,
    )
    return ApiEnvelope(
        data=WorkspaceOut(
            id=ws.id,
            organization_id=ws.organization_id,
            name=ws.name,
            slug=ws.slug,
            settings=ws.settings,
            created_at=ws.created_at,
        ),
        meta=ResponseMeta(request_id=request_id),
    )


@router.get("/{workspace_id}/members", response_model=ApiEnvelope[list[MemberOut]])
async def get_members(
    workspace_id: UUID,
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[list[MemberOut]]:
    rows = await list_workspace_members(principal, workspace_id)
    items = [
        MemberOut(
            user_id=user.id,
            email=user.email,
            full_name=user.full_name,
            role=m.role,
            joined_at=m.created_at,
        )
        for m, user in rows
    ]
    return ApiEnvelope(data=items, meta=ResponseMeta(request_id=request_id, total=len(items)))


@router.post("/{workspace_id}/members", response_model=ApiEnvelope[MemberOut], status_code=status.HTTP_201_CREATED)
async def post_member(
    workspace_id: UUID,
    payload: AddMemberRequest,
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[MemberOut]:
    membership, user = await add_workspace_member(
        principal,
        workspace_id,
        email=payload.email,
        role=payload.role,
    )
    return ApiEnvelope(
        data=MemberOut(
            user_id=user.id,
            email=user.email,
            full_name=user.full_name,
            role=membership.role,
            joined_at=membership.created_at,
        ),
        meta=ResponseMeta(request_id=request_id),
    )


@router.patch("/{workspace_id}/members/{member_user_id}", response_model=ApiEnvelope[dict])
async def patch_member_role(
    workspace_id: UUID,
    member_user_id: UUID,
    payload: UpdateMemberRoleRequest,
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[dict]:
    membership = await update_workspace_member_role(
        principal,
        workspace_id,
        member_user_id,
        role=payload.role,
    )
    return ApiEnvelope(
        data={"user_id": str(membership.user_id), "role": membership.role},
        meta=ResponseMeta(request_id=request_id),
    )


@router.get("/{workspace_id}/api-keys", response_model=ApiEnvelope[list[ApiKeyOut]])
async def get_api_keys(
    workspace_id: UUID,
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[list[ApiKeyOut]]:
    await authorize_workspace(
        principal, workspace_id, min_role="admin", required_scope="admin", workspace_wide=True
    )
    async with tenant_session(workspace_id) as session:
        keys = await list_workspace_api_keys(session, workspace_id)
        items = [ApiKeyOut.model_validate(k) for k in keys]
    return ApiEnvelope(data=items, meta=ResponseMeta(request_id=request_id, total=len(items)))


@router.post("/{workspace_id}/api-keys", response_model=ApiEnvelope[ApiKeyCreatedOut], status_code=status.HTTP_201_CREATED)
async def post_api_key(
    workspace_id: UUID,
    payload: CreateApiKeyRequest,
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[ApiKeyCreatedOut]:
    await authorize_workspace(
        principal, workspace_id, min_role="admin", required_scope="admin", workspace_wide=True
    )
    async with tenant_session(workspace_id) as session:
        key, secret = await create_workspace_api_key(
            session,
            workspace_id=workspace_id,
            principal=principal,
            name=payload.name,
            scopes=payload.scopes,
            project_id=payload.project_id,
            rate_limit_rpm=payload.rate_limit_rpm,
            expires_at=payload.expires_at,
        )
        out = ApiKeyCreatedOut(
            id=key.id,
            workspace_id=key.workspace_id,
            project_id=key.project_id,
            name=key.name,
            key_prefix=key.key_prefix,
            scopes=key.scopes,
            rate_limit_rpm=key.rate_limit_rpm,
            last_used_at=key.last_used_at,
            expires_at=key.expires_at,
            revoked_at=key.revoked_at,
            created_at=key.created_at,
            secret_key=secret,
        )
    return ApiEnvelope(data=out, meta=ResponseMeta(request_id=request_id))


@router.delete("/{workspace_id}/api-keys/{key_id}", response_model=ApiEnvelope[ApiKeyOut])
async def delete_api_key(
    workspace_id: UUID,
    key_id: UUID,
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[ApiKeyOut]:
    await authorize_workspace(
        principal, workspace_id, min_role="admin", required_scope="admin", workspace_wide=True
    )
    async with tenant_session(workspace_id) as session:
        key = await revoke_workspace_api_key(
            session,
            workspace_id=workspace_id,
            key_id=key_id,
            principal=principal,
        )
        out = ApiKeyOut.model_validate(key)
    return ApiEnvelope(data=out, meta=ResponseMeta(request_id=request_id))
