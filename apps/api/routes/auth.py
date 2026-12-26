from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, Field

from apps.api.deps import get_current_principal, get_request_id
from apps.api.schemas import (
    ApiEnvelope,
    AuthResponse,
    LoginRequest,
    RegisterRequest,
    ResponseMeta,
    UserOut,
    WorkspaceOut,
)
from backend.core.config import get_settings
from backend.core.exceptions import AuthorizationError
from backend.modules.security.service import (
    AuthPrincipal,
    authenticate_user,
    change_password,
    check_rate_limit,
    register_user,
)
from backend.modules.workspaces.service import list_user_workspaces

router = APIRouter(prefix="/v1/auth", tags=["auth"])


async def _throttle(request: Request, email: str) -> None:
    """Limit credential guessing per source address and per (address, account)."""
    settings = get_settings()
    ip = request.client.host if request.client else "unknown"
    if settings.client_ip_header:
        ip = request.headers.get(settings.client_ip_header, ip)[:64]
    await check_rate_limit(f"auth:ip:{ip}", settings.auth_ip_rate_limit_rpm)
    await check_rate_limit(f"auth:acct:{ip}:{email.lower()}", settings.auth_account_rate_limit_rpm)


@router.post("/register", response_model=ApiEnvelope[AuthResponse], status_code=status.HTTP_201_CREATED)
async def register(
    payload: RegisterRequest,
    request: Request,
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[AuthResponse]:
    if not get_settings().allow_registration:
        raise AuthorizationError("Sign-up is closed; ask an administrator for an account")
    await _throttle(request, payload.email)
    user, ws, token = await register_user(
        email=payload.email,
        password=payload.password,
        full_name=payload.full_name,
        organization_name=payload.organization_name,
        workspace_name=payload.workspace_name,
    )
    ws_out = WorkspaceOut(
        id=ws.id,
        organization_id=ws.organization_id,
        name=ws.name,
        slug=ws.slug,
        settings=ws.settings,
        role="owner",
        created_at=ws.created_at,
    )
    return ApiEnvelope(
        data=AuthResponse(
            access_token=token,
            user=UserOut.model_validate(user),
            default_workspace=ws_out,
        ),
        meta=ResponseMeta(request_id=request_id),
    )


@router.post("/login", response_model=ApiEnvelope[AuthResponse])
async def login(
    payload: LoginRequest,
    request: Request,
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[AuthResponse]:
    await _throttle(request, payload.email)
    user, token = await authenticate_user(email=payload.email, password=payload.password)
    principal = AuthPrincipal(
        kind="user",
        user_id=user.id,
        email=user.email,
        full_name=user.full_name,
    )
    workspaces = await list_user_workspaces(principal)
    default_ws = None
    if workspaces:
        ws, role = workspaces[0]
        default_ws = WorkspaceOut(
            id=ws.id,
            organization_id=ws.organization_id,
            name=ws.name,
            slug=ws.slug,
            settings=ws.settings,
            role=role,
            created_at=ws.created_at,
        )
    return ApiEnvelope(
        data=AuthResponse(
            access_token=token,
            user=UserOut.model_validate(user),
            default_workspace=default_ws,
        ),
        meta=ResponseMeta(request_id=request_id),
    )


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=10, max_length=128)


@router.post("/password", response_model=ApiEnvelope[dict])
async def change_password_route(
    payload: ChangePasswordRequest,
    request: Request,
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[dict]:
    if principal.kind != "user":
        raise AuthorizationError("API keys cannot change a password")
    await _throttle(request, principal.email or "")
    token = await change_password(
        principal.user_id, current=payload.current_password, new=payload.new_password
    )
    return ApiEnvelope(data={"access_token": token}, meta=ResponseMeta(request_id=request_id))


@router.get("/me", response_model=ApiEnvelope[dict])
async def me(
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[dict]:
    return ApiEnvelope(
        data={
            "kind": principal.kind,
            "user_id": str(principal.user_id) if principal.user_id else None,
            "email": principal.email,
            "full_name": principal.full_name,
            "workspace_id": str(principal.workspace_id) if principal.workspace_id else None,
            "project_id": str(principal.project_id) if principal.project_id else None,
            "scopes": principal.scopes,
        },
        meta=ResponseMeta(request_id=request_id),
    )
