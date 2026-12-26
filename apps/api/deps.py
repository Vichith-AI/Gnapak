from collections.abc import AsyncIterator
from uuid import UUID

from fastapi import Depends, Header, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.exceptions import AuthenticationError, AuthorizationError, ValidationError
from backend.database.session import tenant_session
from backend.modules.security.service import (
    AuthPrincipal,
    authorize_workspace,
    check_rate_limit,
    resolve_bearer_credential,
)
from backend.modules.workspaces.service import list_user_workspaces


def get_request_id(request: Request) -> str:
    return getattr(request.state, "request_id", "unknown")


async def get_current_principal(
    authorization: str | None = Header(default=None),
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
) -> AuthPrincipal:
    token: str | None = None
    if x_api_key:
        token = x_api_key.strip()
    elif authorization:
        parts = authorization.split(" ", 1)
        if len(parts) == 2 and parts[0].lower() == "bearer":
            token = parts[1].strip()
    if not token:
        raise AuthenticationError("Missing authentication credentials")
    principal = await resolve_bearer_credential(token)
    await check_rate_limit(f"principal:{principal.actor_id}", principal.rate_limit_rpm)
    return principal


async def resolve_workspace_id(
    principal: AuthPrincipal = Depends(get_current_principal),
    x_workspace_id: UUID | None = Header(default=None, alias="X-Workspace-Id"),
    workspace_id: UUID | None = Query(default=None),
) -> UUID:
    """Resolve workspace ID from query, X-Workspace-Id header, API key binding, or single user workspace."""
    target_ws = workspace_id or x_workspace_id or principal.workspace_id
    if target_ws is not None:
        return target_ws

    workspaces = await list_user_workspaces(principal)
    if len(workspaces) == 1:
        return workspaces[0][0].id
    if len(workspaces) == 0:
        raise AuthorizationError("No accessible workspaces found for user")
    raise ValidationError(
        "Multiple workspaces available; specify workspace_id query parameter or X-Workspace-Id header"
    )


async def get_workspace_session(
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
) -> AsyncIterator[tuple[AsyncSession, UUID, AuthPrincipal]]:
    """Yield an RLS-bound database session for the authorized workspace."""
    await authorize_workspace(principal, workspace_id, min_role="viewer")
    async with tenant_session(workspace_id) as session:
        yield session, workspace_id, principal
